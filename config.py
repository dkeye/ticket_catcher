from os import getenv

from dotenv import find_dotenv, load_dotenv

load_dotenv(find_dotenv(usecwd=True))

TOKEN = getenv('TELEGRAM_TOKEN', '')
CHAT_IDS = [c.strip() for c in getenv('CHAT_IDS', '').split(',') if c.strip()]
CHECK_INTERVAL = int(getenv('CHECK_INTERVAL', '15'))

# Day to watch, YYYY-MM-DD (local time of the venue)
DATE = getenv('DATE', '')

if not TOKEN or not CHAT_IDS or not DATE:
    raise SystemExit('TELEGRAM_TOKEN, CHAT_IDS and DATE must be set (see .env.example)')
