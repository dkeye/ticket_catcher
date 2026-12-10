from os import getenv

from dotenv import find_dotenv, load_dotenv

load_dotenv(find_dotenv(usecwd=True))


def id_list(name: str) -> list[int]:
    return [int(u) for u in getenv(name, '').split(',') if u.strip()]


TOKEN = getenv('TELEGRAM_TOKEN', '')
# Telegram user ids of the bot admins: always allowed, get /admin and site failure alerts
ADMIN_IDS = id_list('ADMIN_IDS')
# Users allowed on first start; after that the list lives in bot.db and is managed via /admin
ALLOWED_USERS = id_list('ALLOWED_USERS')
# Default seconds between checks, for sites without their own CHECK_INTERVAL
CHECK_INTERVAL = int(getenv('CHECK_INTERVAL', '600'))
# How many access requests from strangers per day reach the admins
ACCESS_REQUESTS_PER_DAY = int(getenv('ACCESS_REQUESTS_PER_DAY', '5'))

if not TOKEN or not ADMIN_IDS:
    raise SystemExit('TELEGRAM_TOKEN and ADMIN_IDS must be set (see .env.example)')
