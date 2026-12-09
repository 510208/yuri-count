import os

from dotenv import load_dotenv

load_dotenv()

TOKEN = os.getenv("BOT_TOKEN")

CHECKIN_CHANNEL_ID = 1107600482077245503
CHECKIN_MESSAGE = "宮城仙台結婚"

RESET_HOUR = 5
TIMEZONE = "Asia/Taipei"

DATABASE_PATH = "data/checkin.db"
