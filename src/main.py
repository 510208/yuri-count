import asyncio
import logging

import discord
from discord.ext import commands

import config
import database

# =========================
# Logging 設定
# =========================

logging.basicConfig(
    level=logging.INFO,
    format=("%(asctime)s | %(levelname)-8s | %(name)s | %(message)s"),
    datefmt="%Y-%m-%d %H:%M:%S",
)

# 降低第三方套件的日誌雜訊。
logging.getLogger("discord").setLevel(logging.INFO)
logging.getLogger("asyncio").setLevel(logging.INFO)

logger = logging.getLogger(__name__)


# =========================
# Discord 設定
# =========================

intents = discord.Intents.default()
intents.message_content = True
intents.members = True

bot = commands.Bot(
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

        record, status = await database.checkin(str(message.author.id))

        if status == "already":
            _ = await message.reply(
                "你今天已經簽到過了！明天再來吧。",
                mention_author=False,
            )
            return

        if record is not None:
            _ = await message.reply(
                f"🎉 {message.author.mention} 簽到成功！\n"
                + f"📊 累計簽到：{record.count} 次\n"
                + f"🔥 目前 Combo：{record.current_combo} 天\n"
                + f"🏆 最高 Combo：{record.max_combo} 天",
                mention_author=False,
            )

    await bot.process_commands(message)


# =========================
# Commands
# =========================


@bot.command(name="簽到統計")
async def checkin_stats(
    ctx: commands.Context[commands.Bot],
    member: discord.Member | None = None,
) -> None:
    if ctx.guild is None:
        return

    if ctx.channel.id != config.CHECKIN_CHANNEL_ID:
        return

    if member is not None:
        target = member
    elif isinstance(ctx.author, discord.Member):
        target = ctx.author
    else:
        return

    logger.debug(
        "查詢簽到統計：target_id=%s, requester_id=%s",
        target.id,
        ctx.author.id,
    )

    record = await database.get_user(str(target.id))

    if record is None:
        _ = await ctx.reply("這位成員還沒有簽到紀錄。")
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
        value=f"{record.current_combo} 天",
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

    _ = await ctx.reply(embed=embed)


# =========================
# Application
# =========================


async def start_bot() -> None:
    logger.info("正在初始化資料庫...")
    await database.init_db()

    logger.info("正在連線至 Discord...")

    try:
        async with bot:
            # pyrefly: ignore[bad-argument-type]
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
