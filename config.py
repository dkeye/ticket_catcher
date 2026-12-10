from os import getenv

from dotenv import find_dotenv, load_dotenv

load_dotenv(find_dotenv(usecwd=True))

TOKEN = getenv('TELEGRAM_TOKEN', '')
# Chats allowed to control the bot; all of them get notifications
CHAT_IDS = [c.strip() for c in getenv('CHAT_IDS', '').split(',') if c.strip()]
CHECK_INTERVAL = int(getenv('CHECK_INTERVAL', '60'))

if not TOKEN or not CHAT_IDS:
    raise SystemExit('TELEGRAM_TOKEN and CHAT_IDS must be set (see .env.example)')
