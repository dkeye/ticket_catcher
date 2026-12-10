"""https://bilet.katok.fanzilla.app — skating rink sessions (GraphQL API)."""

from datetime import datetime, timedelta, timezone

import requests

TITLE = 'Каток (fanzilla)'
NEEDS_DATE = True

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


def _utc(dt: datetime) -> str:
    return dt.astimezone(timezone.utc).isoformat(timespec='milliseconds').replace('+00:00', 'Z')


def check(date: str | None, movie: str = '') -> dict[str, str]:
    day_start = datetime.fromisoformat(date).replace(tzinfo=VENUE_TZ)
    day_end = day_start + timedelta(days=1) - timedelta(milliseconds=1)
    payload = {
        'operationName': 'getAvailableEventList',
        'variables': {
            'filter': {
                'statuses': ['ACTIVE', 'CREATED'],
                'types': ['REGULAR'],
                'eventTime': {'start': _utc(day_start), 'end': _utc(day_end)},
            },
            'pagination': {'limit': 50, 'page': 0},
        },
        'query': QUERY,
    }
    r = requests.post(API_URL, headers=HEADERS, json=payload, timeout=15)
    r.raise_for_status()
    result = r.json()['data']['eventLocalised']['getAvailableList']
    return {e['id']: f"{e['startTime']} → {e['endTime']}" for e in result['list']}
