"""https://bilet.katok.fanzilla.app — skating rink sessions (GraphQL API).

One request covers the whole range from the nearest to the farthest watched date.
"""
from datetime import datetime, timedelta, timezone

import requests

from sites import Session

TITLE = 'Каток (fanzilla)'
NEEDS_DATE = True
CHECK_INTERVAL = 60  # seconds: slots sell out fast

API_URL = 'https://api.katok.fanzilla.app/graphql'
BUY_URL = 'https://bilet.katok.fanzilla.app/'
VENUE_TZ = timezone(timedelta(hours=3))  # Moscow
PAGE_SIZE = 50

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


def _utc(dt: datetime) -> str:
    return dt.astimezone(timezone.utc).isoformat(timespec='milliseconds').replace('+00:00', 'Z')


def _local(value: str) -> datetime | None:
    try:
        return datetime.fromisoformat(value).astimezone(VENUE_TZ)
    except ValueError:
        return None


def fetch(dates: list[str]) -> list[Session]:
    if not dates:
        return []
    range_start = datetime.fromisoformat(min(dates)).replace(tzinfo=VENUE_TZ)
    range_end = datetime.fromisoformat(max(dates)).replace(tzinfo=VENUE_TZ) + timedelta(days=1, milliseconds=-1)

    events = []
    page = 0
    while True:
        payload = {
            'operationName': 'getAvailableEventList',
            'variables': {
                'filter': {
                    'statuses': ['ACTIVE', 'CREATED'],
                    'types': ['REGULAR'],
                    'eventTime': {'start': _utc(range_start), 'end': _utc(range_end)},
                },
                'pagination': {'limit': PAGE_SIZE, 'page': page},
            },
            'query': QUERY,
        }
        r = requests.post(API_URL, headers=HEADERS, json=payload, timeout=15)
        r.raise_for_status()
        result = r.json()['data']['eventLocalised']['getAvailableList']
        events += result['list']
        if len(result['list']) < PAGE_SIZE or len(events) >= result['total']:
            break
        page += 1

    sessions = []
    for e in events:
        start = _local(e['startTime'])
        end = _local(e['endTime'])
        if start is None:  # unknown time format: can't tell the day, show it anyway
            sessions.append(Session(key=e['id'], date=None, title='', movie='Каток',
                                    time=f"{e['startTime']} → {e['endTime']}", url=BUY_URL))
            continue
        day = start.date().isoformat()
        if day not in dates:
            continue
        text = f"{start:%H:%M}–{end:%H:%M}" if end else f"{start:%H:%M}"
        sessions.append(Session(key=e['id'], date=day, title='', movie='Каток', time=text, url=BUY_URL))
    return sessions
