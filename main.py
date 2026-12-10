import time
from datetime import datetime, timedelta, timezone

import requests

from config import CHAT_IDS, CHECK_INTERVAL, DATE, TOKEN

API_URL = 'https://api.katok.fanzilla.app/graphql'
VENUE_TZ = timezone(timedelta(hours=3))  # Moscow

HEADERS = {
    'User-Agent': 'Mozilla/5.0 (X11; Linux x86_64; rv:146.0) Gecko/20100101 Firefox/146.0',
    'Accept': '*/*',
    'Referer': 'https://bilet.katok.fanzilla.app/',
    'Origin': 'https://bilet.katok.fanzilla.app',
    'Content-Type': 'application/json',
}

QUERY = '''
query getAvailableEventList($filter: EventsFilter, $pagination: Pagination) {
  eventLocalised {
    getAvailableList(filter: $filter, pagination: $pagination) {
      total
      list { id startTime endTime }
    }
  }
}
'''


def send_telegram(text: str) -> None:
    url = f'https://api.telegram.org/bot{TOKEN}/sendMessage'
    for chat_id in CHAT_IDS:
        try:
            r = requests.post(url, json={'chat_id': chat_id, 'text': text}, timeout=10)
            r.raise_for_status()
        except requests.RequestException as e:
            print(f'telegram error for {chat_id}: {e}')


def check_tickets() -> dict[str, str]:
    """Return {event_id: human readable line} for available events on DATE."""
    day_start = datetime.fromisoformat(DATE).replace(tzinfo=VENUE_TZ)
    day_end = day_start + timedelta(days=1) - timedelta(milliseconds=1)
    payload = {
        'operationName': 'getAvailableEventList',
        'variables': {
            'filter': {
                'statuses': ['ACTIVE', 'CREATED'],
                'types': ['REGULAR'],
                'eventTime': {
                    'start': day_start.astimezone(timezone.utc).isoformat(timespec='milliseconds').replace('+00:00', 'Z'),
                    'end': day_end.astimezone(timezone.utc).isoformat(timespec='milliseconds').replace('+00:00', 'Z'),
                },
            },
            'pagination': {'limit': 50, 'page': 0},
        },
        'query': QUERY,
    }
    r = requests.post(API_URL, headers=HEADERS, json=payload, timeout=15)
    r.raise_for_status()
    result = r.json()['data']['eventLocalised']['getAvailableList']
    return {e['id']: f"{e['startTime']} → {e['endTime']}" for e in result['list']}


def main() -> None:
    notified: set[str] = set()
    failing = False

    while True:
        try:
            found = check_tickets()
            print(f'[check] found={len(found)}')
            if failing:
                send_telegram('✅ Сайт снова отвечает')
                failing = False

            new = {k: v for k, v in found.items() if k not in notified}
            if new:
                lines = [f'🎟 Билеты появились! ({len(found)})'] + [f'- {v}' for v in found.values()]
                send_telegram('\n'.join(lines))
            # Forget events that disappeared, so they are reported again if they come back
            notified = set(found)

        except Exception as e:
            print('ERROR:', e)
            if not failing:
                send_telegram(f'⚠️ Ошибка проверки: {e}')
                failing = True

        time.sleep(CHECK_INTERVAL)


if __name__ == '__main__':
    send_telegram(f'▶ Начало работы: слежу за {DATE}')
    try:
        main()
    finally:
        send_telegram('⏹ Бот выключен')
