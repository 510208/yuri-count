import logging
import os
from dataclasses import dataclass
from datetime import date, datetime, timedelta
from typing import Literal
from zoneinfo import ZoneInfo

import aiosqlite

import config

logger = logging.getLogger(__name__)


@dataclass(frozen=True, slots=True)
class CheckinRecord:
    user_id: str
    last_day: datetime
    count: int
    current_combo: int
    max_combo: int


CheckinStatus = Literal["success", "already"]


# ---------------------------------------------------------------------------
# Data parsing
# ---------------------------------------------------------------------------


def parse_checkin_record(row: aiosqlite.Row) -> CheckinRecord:
    """將 SQLite Row 轉換為 CheckinRecord，並驗證欄位型別。"""

    user_id: object = row["user_id"]
    last_day: object = row["last_day"]
    count: object = row["count"]
    current_combo: object = row["current_combo"]
    max_combo: object = row["max_combo"]

    if not isinstance(user_id, str):
        raise TypeError("Invalid user_id")

    if not isinstance(last_day, str):
        raise TypeError("Invalid last_day")

    if not isinstance(count, int):
        raise TypeError("Invalid count")

    if not isinstance(current_combo, int):
        raise TypeError("Invalid current_combo")

    if not isinstance(max_combo, int):
        raise TypeError("Invalid max_combo")

    parsed_date = datetime.fromisoformat(last_day)

    if parsed_date.tzinfo is None:
        parsed_date = parsed_date.replace(tzinfo=ZoneInfo(config.TIMEZONE))

    return CheckinRecord(
        user_id=user_id,
        last_day=parsed_date,
        count=count,
        current_combo=current_combo,
        max_combo=max_combo,
    )


# ---------------------------------------------------------------------------
# Database utilities
# ---------------------------------------------------------------------------


async def execute(
    db: aiosqlite.Connection,
    sql: str,
    parameters: tuple[object, ...] = (),
) -> None:
    """執行不需要回傳結果的 SQL，並自動關閉 Cursor。"""

    async with db.execute(sql, parameters):
        pass


async def fetch_user(
    db: aiosqlite.Connection,
    user_id: str,
) -> CheckinRecord | None:
    """從指定資料庫連線取得使用者資料。"""

    async with db.execute(
        """
        SELECT user_id, last_day, count, current_combo, max_combo
        FROM checkins
        WHERE user_id = ?
        """,
        (user_id,),
    ) as cursor:
        row: aiosqlite.Row | None = await cursor.fetchone()

    if row is None:
        return None

    return parse_checkin_record(row)


def get_today() -> date:
    """取得依照每日重置時間計算的簽到日期。"""

    now = datetime.now(ZoneInfo(config.TIMEZONE))
    return (now - timedelta(hours=config.RESET_HOUR)).date()


def calculate_checkin(
    record: CheckinRecord | None,
    today: date,
) -> tuple[int, int, int]:
    """計算累計簽到次數、目前連續天數及最高連續天數。"""

    if record is None:
        return 1, 1, 1

    last_date = (
        record.last_day.astimezone(ZoneInfo(config.TIMEZONE))
        - timedelta(hours=config.RESET_HOUR)
    ).date()

    if last_date == today - timedelta(days=1):
        current_combo = record.current_combo + 1
    else:
        current_combo = 1

    count = record.count + 1
    max_combo = max(record.max_combo, current_combo)

    return count, current_combo, max_combo


def get_active_combo(
    record: CheckinRecord,
    today: date | None = None,
) -> int:
    """取得目前仍有效的連續天數。

    資料庫裡的 current_combo 只在簽到時更新，
    昨天和今天都沒簽到的話，Combo 其實已經中斷，視為 0。
    """

    if today is None:
        today = get_today()

    if get_checkin_day(record.last_day) >= today - timedelta(days=1):
        return record.current_combo

    return 0


def get_checkin_day(moment: datetime) -> date:
    """取得某個時間點所屬的簽到日期（依照每日重置時間）。"""

    return (
        moment.astimezone(ZoneInfo(config.TIMEZONE))
        - timedelta(hours=config.RESET_HOUR)
    ).date()


# ---------------------------------------------------------------------------
# Database initialization
# ---------------------------------------------------------------------------


async def init_db() -> None:
    """初始化 SQLite 資料庫。"""

    logger.info("正在初始化資料庫：%s", config.DATABASE_PATH)

    try:
        os.makedirs(
            os.path.dirname(config.DATABASE_PATH) or ".",
            exist_ok=True,
        )

        async with aiosqlite.connect(config.DATABASE_PATH) as db:
            await execute(db, "PRAGMA journal_mode=WAL")
            await execute(db, "PRAGMA busy_timeout=5000")

            await execute(
                db,
                """
                CREATE TABLE IF NOT EXISTS checkins (
                    user_id TEXT PRIMARY KEY,
                    last_day DATETIME NOT NULL,
                    count INTEGER NOT NULL DEFAULT 0,
                    current_combo INTEGER NOT NULL DEFAULT 0,
                    max_combo INTEGER NOT NULL DEFAULT 0
                )
                """,
            )

            await db.commit()

    except Exception:
        logger.exception("資料庫初始化失敗")
        raise

    logger.info("資料庫初始化完成")


# ---------------------------------------------------------------------------
# Query operations
# ---------------------------------------------------------------------------


async def get_user(user_id: str) -> CheckinRecord | None:
    """取得指定使用者的簽到資料。"""

    logger.debug("查詢使用者簽到資料：user_id=%s", user_id)

    async with aiosqlite.connect(config.DATABASE_PATH) as db:
        db.row_factory = aiosqlite.Row
        record = await fetch_user(db, user_id)

    if record is None:
        logger.debug("找不到使用者簽到資料：user_id=%s", user_id)
    else:
        logger.debug("成功取得使用者簽到資料：user_id=%s", user_id)

    return record


async def get_all_users() -> list[CheckinRecord]:
    """取得所有使用者的簽到資料，依累計次數排序。"""

    async with aiosqlite.connect(config.DATABASE_PATH) as db:
        db.row_factory = aiosqlite.Row

        async with db.execute(
            """
            SELECT user_id, last_day, count, current_combo, max_combo
            FROM checkins
            ORDER BY count DESC
            """
        ) as cursor:
            rows: list[aiosqlite.Row] = list(await cursor.fetchall())

    records = [parse_checkin_record(row) for row in rows]

    logger.debug("已取得所有簽到資料，共 %d 筆", len(records))

    return records


# ---------------------------------------------------------------------------
# Check-in operations
# ---------------------------------------------------------------------------


async def checkin(
    user_id: str,
) -> tuple[CheckinRecord | None, CheckinStatus]:
    """處理使用者簽到。"""

    logger.debug("開始處理簽到：user_id=%s", user_id)
    timezone = ZoneInfo(config.TIMEZONE)
    now = datetime.now(timezone)
    today = get_today()

    async with aiosqlite.connect(
        config.DATABASE_PATH,
        timeout=5,
    ) as db:
        db.row_factory = aiosqlite.Row

        await execute(db, "PRAGMA busy_timeout=5000")

        # 避免多個簽到請求同時修改資料。
        await execute(db, "BEGIN IMMEDIATE")

        try:
            record = await fetch_user(db, user_id)

            if record is not None:
                last_date = (
                    record.last_day.astimezone(timezone)
                    - timedelta(hours=config.RESET_HOUR)
                ).date()

                if last_date == today:
                    await db.rollback()

                    logger.info("使用者重複簽到：user_id=%s", user_id)

                    return None, "already"

            count, current_combo, max_combo = calculate_checkin(
                record,
                today,
            )

            await execute(
                db,
                """
                INSERT INTO checkins (
                    user_id,
                    last_day,
                    count,
                    current_combo,
                    max_combo
                )
                VALUES (?, ?, ?, ?, ?)

                ON CONFLICT(user_id)
                DO UPDATE SET
                    last_day = excluded.last_day,
                    count = excluded.count,
                    current_combo = excluded.current_combo,
                    max_combo = excluded.max_combo
                """,
                (
                    user_id,
                    now.isoformat(timespec="seconds"),
                    count,
                    current_combo,
                    max_combo,
                ),
            )

            await db.commit()

            logger.info(
                "簽到成功：user_id=%s, count=%d, current_combo=%d, max_combo=%d",
                user_id,
                count,
                current_combo,
                max_combo,
            )

            return CheckinRecord(
                user_id=user_id,
                last_day=now,
                count=count,
                current_combo=current_combo,
                max_combo=max_combo,
            ), "success"

        except Exception:
            logger.exception("簽到處理失敗：user_id=%s", user_id)
            await db.rollback()
            raise
