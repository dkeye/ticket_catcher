from os import getenv

from dotenv import find_dotenv, load_dotenv

load_dotenv(find_dotenv(usecwd=True))

TOKEN = getenv('TELEGRAM_TOKEN', '')
# Telegram user ids allowed to use the bot (private chats only)
ALLOWED_USERS = [int(u) for u in getenv('ALLOWED_USERS', '').split(',') if u.strip()]
# Default seconds between checks, for sites without their own CHECK_INTERVAL
CHECK_INTERVAL = int(getenv('CHECK_INTERVAL', '600'))

if not TOKEN or not ALLOWED_USERS:
    raise SystemExit('TELEGRAM_TOKEN and ALLOWED_USERS must be set (see .env.example)')
