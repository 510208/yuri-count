import os

from dotenv import load_dotenv

load_dotenv()

TOKEN = os.getenv("BOT_TOKEN")

CHECKIN_CHANNEL_ID = 1575531688170356848
CHECKIN_MESSAGE = "簽到"

RESET_HOUR = 5
TIMEZONE = "Asia/Taipei"

DATABASE_PATH = "data/checkin.db"
