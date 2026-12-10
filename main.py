import time

import requests

from config import CHAT_IDS, CHECK_INTERVAL, DATE, MOVIE, SITE, TOKEN
from sites import get_checker

check = get_checker(SITE)


def send_telegram(text: str) -> None:
    url = f'https://api.telegram.org/bot{TOKEN}/sendMessage'
    for chat_id in CHAT_IDS:
        try:
            r = requests.post(url, json={'chat_id': chat_id, 'text': text}, timeout=10)
            r.raise_for_status()
        except requests.RequestException as e:
            print(f'telegram error for {chat_id}: {e}')


def main() -> None:
    notified: set[str] = set()
    failing = False

    while True:
        try:
            found = check(DATE, MOVIE)
            print(f'[check] {SITE} {DATE} found={len(found)}')
            if failing:
                send_telegram('✅ Сайт снова отвечает')
                failing = False

            new = {k: v for k, v in found.items() if k not in notified}
            if new:
                lines = [f'🎟 {SITE}: билеты на {DATE} появились! ({len(found)})']
                lines += [f'- {v}' for v in found.values()]
                send_telegram('\n'.join(lines))
            # Forget items that disappeared, so they are reported again if they come back
            notified = set(found)

        except Exception as e:
            print('ERROR:', e)
            if not failing:
                send_telegram(f'⚠️ {SITE}: ошибка проверки: {e}')
                failing = True

        time.sleep(CHECK_INTERVAL)


if __name__ == '__main__':
    target = f'{SITE}, {DATE}' + (f', «{MOVIE}»' if MOVIE else '')
    send_telegram(f'▶ Начало работы: {target}')
    try:
        main()
    finally:
        send_telegram('⏹ Бот выключен')
