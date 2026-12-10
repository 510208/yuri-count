import asyncio
import logging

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


# =========================
# Slash Commands
# =========================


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

    await interaction.response.send_message(
        embed=embed,
        ephemeral=True,
    )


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
