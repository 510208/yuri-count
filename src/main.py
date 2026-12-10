import asyncio
import contextlib
import logging
from datetime import date

import discord
from discord import app_commands
from discord.ext import commands

import config
import database

# =========================
# Logging 設定
# =========================

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s | %(levelname)-8s | %(name)s | %(message)s",
    datefmt="%Y-%m-%d %H:%M:%S",
)

logging.getLogger("discord").setLevel(logging.INFO)
logging.getLogger("asyncio").setLevel(logging.INFO)

logger = logging.getLogger(__name__)


# =========================
# Discord 設定
# =========================

intents = discord.Intents.default()
intents.message_content = True
intents.members = True


class CheckinBot(commands.Bot):
    async def setup_hook(self) -> None:
        """初始化 Bot，並同步 Slash Commands。"""
        await super().setup_hook()

        synced = await self.tree.sync()
        logger.info("已同步 %d 個 Slash Commands。", len(synced))


bot = CheckinBot(
    command_prefix="!",
    intents=intents,
)


# =========================
# Bot Events
# =========================


@bot.event
async def on_ready() -> None:
    logger.info("Bot 已啟動：%s", bot.user)
    logger.info("簽到頻道 ID：%s", config.CHECKIN_CHANNEL_ID)


@bot.event
async def on_message(message: discord.Message) -> None:
    if message.author.bot:
        return

    if (
        message.channel.id == config.CHECKIN_CHANNEL_ID
        and message.content == config.CHECKIN_MESSAGE
    ):
        logger.debug(
            "收到簽到訊息：user_id=%s",
            message.author.id,
        )

        _, status = await database.checkin(str(message.author.id))

        if status == "already":
            _ = await message.add_reaction("❌")
            return

        _ = await message.add_reaction("✅")

    await bot.process_commands(message)


def is_delete_emoji(emoji: discord.PartialEmoji) -> bool:
    """判斷是否為刪除表情（忽略 U+FE0F 變體選擇符，Discord 有時會省略它）。"""

    return str(emoji).replace("\ufe0f", "") == config.DELETE_EMOJI.replace("\ufe0f", "")


@bot.event
async def on_raw_reaction_add(payload: discord.RawReactionActionEvent) -> None:
    """下指令的人按刪除表情時，刪掉 Bot 的公開回覆。

    用 raw 事件，Bot 重開後對舊訊息按也有效。
    """

    if bot.user is None or payload.user_id == bot.user.id:
        return

    if payload.channel_id != config.CHECKIN_CHANNEL_ID:
        return

    if not is_delete_emoji(payload.emoji):
        return

    if payload.message_author_id is not None and payload.message_author_id != bot.user.id:
        return

    channel = bot.get_partial_messageable(payload.channel_id)

    try:
        message = await channel.fetch_message(payload.message_id)
    except discord.HTTPException:
        logger.warning("找不到要刪除的訊息：message_id=%s", payload.message_id)
        return

    metadata = message.interaction_metadata

    # 只處理 Bot 回覆 Slash Command 的訊息
    if message.author.id != bot.user.id or metadata is None:
        return

    if metadata.user.id != payload.user_id:
        # 不是下指令的人：把他的表情拿掉（Bot 沒有「管理訊息」權限就算了）
        with contextlib.suppress(discord.HTTPException):
            await message.remove_reaction(payload.emoji, discord.Object(id=payload.user_id))
        return

    with contextlib.suppress(discord.NotFound):
        await message.delete()

    logger.debug(
        "已刪除公開回覆：message_id=%s, user_id=%s",
        payload.message_id,
        payload.user_id,
    )


# =========================
# Slash Commands
# =========================


async def send_public_embed(
    interaction: discord.Interaction,
    embed: discord.Embed,
) -> None:
    """公開送出 Embed，並加上刪除表情，讓下指令的人可以自己刪掉。"""

    await interaction.response.send_message(embed=embed)

    message = await interaction.original_response()

    try:
        await message.add_reaction(config.DELETE_EMOJI)
    except discord.HTTPException:
        logger.warning("無法加上刪除表情：message_id=%s", message.id)


@bot.tree.command(
    name="簽到統計",
    description="查詢自己或其他成員的簽到統計。",
)
@app_commands.describe(
    member="想查詢的成員，留空則查詢自己。",
)
@app_commands.guild_only()
async def checkin_stats(
    interaction: discord.Interaction,
    member: discord.Member | None = None,
) -> None:
    if interaction.channel_id != config.CHECKIN_CHANNEL_ID:
        await interaction.response.send_message(
            "此指令只能在簽到頻道使用。",
            ephemeral=True,
        )
        return

    target = member or interaction.user

    logger.debug(
        "查詢簽到統計：target_id=%s, requester_id=%s",
        target.id,
        interaction.user.id,
    )

    record = await database.get_user(str(target.id))

    if record is None:
        await interaction.response.send_message(
            "這位成員還沒有簽到紀錄。",
            ephemeral=True,
        )
        return

    embed = discord.Embed(
        title="📊 簽到統計",
        color=discord.Color.green(),
    )

    embed.set_author(
        name=target.display_name,
        icon_url=target.display_avatar.url,
    )

    embed.add_field(
        name="累計簽到",
        value=f"{record.count} 次",
        inline=True,
    )

    embed.add_field(
        name="目前 Combo",
        value=f"{database.get_active_combo(record)} 天",
        inline=True,
    )

    embed.add_field(
        name="最高 Combo",
        value=f"{record.max_combo} 天",
        inline=True,
    )

    embed.add_field(
        name="最後簽到時間",
        value=record.last_day.strftime("%Y-%m-%d %H:%M:%S"),
        inline=False,
    )

    await send_public_embed(interaction, embed)


LEADERBOARD_TYPES: dict[str, tuple[str, str]] = {
    "count": ("累計簽到", "次"),
    "current_combo": ("目前 Combo", "天"),
    "max_combo": ("最高 Combo", "天"),
}

RANK_MEDALS = ("🥇", "🥈", "🥉")


def get_leaderboard_value(
    record: database.CheckinRecord,
    sort: str,
    today: date,
) -> int:
    """依照排行依據取出要比較的數值。"""

    if sort == "current_combo":
        return database.get_active_combo(record, today)

    if sort == "max_combo":
        return record.max_combo

    return record.count


def format_rank(rank: int) -> str:
    """前三名用獎牌，其他用數字。"""

    if rank <= len(RANK_MEDALS):
        return RANK_MEDALS[rank - 1]

    return f"`{rank}.`"


def format_member_name(guild: discord.Guild | None, user_id: str) -> str:
    """顯示成員名稱；已經離開伺服器的成員改用 mention 顯示（Embed 裡不會 ping）。"""

    member = guild.get_member(int(user_id)) if guild else None

    if member is None:
        return f"<@{user_id}>"

    return discord.utils.escape_markdown(member.display_name)


@bot.tree.command(
    name="簽到排行",
    description="查看簽到排行榜與全伺服器簽到統計。",
)
@app_commands.describe(
    sort="排行依據，留空則依累計簽到排行。",
)
@app_commands.choices(
    sort=[
        app_commands.Choice(name=name, value=key)
        for key, (name, _) in LEADERBOARD_TYPES.items()
    ],
)
@app_commands.guild_only()
async def checkin_leaderboard(
    interaction: discord.Interaction,
    sort: app_commands.Choice[str] | None = None,
) -> None:
    if interaction.channel_id != config.CHECKIN_CHANNEL_ID:
        await interaction.response.send_message(
            "此指令只能在簽到頻道使用。",
            ephemeral=True,
        )
        return

    sort_key = sort.value if sort is not None else "count"
    sort_name, unit = LEADERBOARD_TYPES[sort_key]
    today = database.get_today()

    logger.debug(
        "查詢簽到排行：sort=%s, requester_id=%s",
        sort_key,
        interaction.user.id,
    )

    records = await database.get_all_users()

    if not records:
        await interaction.response.send_message(
            "目前還沒有人簽到。",
            ephemeral=True,
        )
        return

    # get_all_users() 已依累計次數排序，同分時維持這個順序
    ranked = sorted(
        (
            (get_leaderboard_value(record, sort_key, today), record)
            for record in records
        ),
        key=lambda item: item[0],
        reverse=True,
    )

    requester_id = str(interaction.user.id)
    requester_rank: tuple[int, int] | None = None
    lines: list[str] = []
    rank = 0
    previous_value: int | None = None

    for position, (value, record) in enumerate(ranked, start=1):
        # Combo 已中斷（0 天）的人不上榜
        if value <= 0:
            break

        # 同分同名次：1, 1, 3
        if value != previous_value:
            rank = position
            previous_value = value

        if position <= config.LEADERBOARD_SIZE:
            name = format_member_name(interaction.guild, record.user_id)
            lines.append(f"{format_rank(rank)} {name} — {value} {unit}")

        if record.user_id == requester_id:
            requester_rank = (rank, value)

    embed = discord.Embed(
        title=f"🏆 簽到排行榜｜{sort_name}",
        description="\n".join(lines) or "目前沒有人上榜。",
        color=discord.Color.gold(),
    )

    embed.add_field(
        name="全服累計簽到",
        value=f"{sum(record.count for record in records)} 次",
        inline=True,
    )

    embed.add_field(
        name="參與人數",
        value=f"{len(records)} 人",
        inline=True,
    )

    today_count = sum(
        1 for record in records if database.get_checkin_day(record.last_day) == today
    )

    embed.add_field(
        name="今日已簽到",
        value=f"{today_count} 人",
        inline=True,
    )

    if requester_rank is None:
        footer = f"{interaction.user.display_name} 還沒上榜"
    else:
        footer = (
            f"{interaction.user.display_name} 的排名："
            f"第 {requester_rank[0]} 名（{requester_rank[1]} {unit}）"
        )

    embed.set_footer(text=footer)

    await send_public_embed(interaction, embed)


# =========================
# Application
# =========================


async def start_bot() -> None:
    logger.info("正在初始化資料庫...")
    await database.init_db()

    if not config.TOKEN:
        logger.error("TOKEN 未設定")
        return

    logger.info("正在連線至 Discord...")

    try:
        async with bot:
            await bot.start(config.TOKEN)
    finally:
        logger.info("Bot 已關閉。")


def main() -> None:
    try:
        asyncio.run(start_bot())
    except KeyboardInterrupt:
        logger.info("收到中斷訊號，正在結束程式。")


if __name__ == "__main__":
    main()
