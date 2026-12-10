import os

from dotenv import load_dotenv

load_dotenv()

TOKEN = os.getenv("BOT_TOKEN")

CHECKIN_CHANNEL_ID = 1575531688170356848
CHECKIN_MESSAGE = "宮城仙台結婚"

RESET_HOUR = 1
TIMEZONE = "Asia/Taipei"

DATABASE_PATH = "data/checkin.db"

# 公開回覆底下的刪除表情，只有下指令的人按了才會刪除
DELETE_EMOJI = "🗑️"

# 排行榜顯示的名次數量
LEADERBOARD_SIZE = 10
