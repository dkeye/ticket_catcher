"""https://kinopark.am — cinema in Yerevan.

The schedule is not served by a public JSON endpoint: the Next.js home page
embeds it server-side as `{"schedules":[{"Date":"DD-MM-YYYY","Movie":[...]}]}`.
A date shows up there once sessions for it go on sale. One page = all dates.
"""
import json
from datetime import datetime

import requests

from sites import Session

TITLE = 'Kinopark (Ереван)'
NEEDS_DATE = True

PAGE_URL = 'https://kinopark.am/en'
HEADERS = {'User-Agent': 'Mozilla/5.0 (X11; Linux x86_64; rv:146.0) Gecko/20100101 Firefox/146.0'}
MARKER = '{"schedules":'


def fetch(dates: list[str]) -> list[Session]:
    r = requests.get(PAGE_URL, headers=HEADERS, timeout=20)
    r.raise_for_status()
    html = r.text.replace('\\"', '"')

    start = html.find(MARKER)
    if start == -1:
        raise ValueError('schedules block not found on page: site layout changed?')
    schedules, _ = json.JSONDecoder().raw_decode(html[start:])

    sessions = []
    for day in schedules['schedules']:
        iso = datetime.strptime(day['Date'], '%d-%m-%Y').date().isoformat()
        if iso not in dates:
            continue
        for s in day['Movie']:
            name = s['MovieName'].get('en') or s['MovieName'].get('am', '?')
            attrs = ', '.join(s.get('SessionAttributeNames') or [])
            text = (f"{s['Time']} {name} ({attrs}), {s['ScreenName']}, "
                    f"{s['TicketPrice']} AMD, мест: {s['SeatsAvailable']}")
            all_names = ' '.join(v for v in s['MovieName'].values() if v)  # en + am, for the movie filter
            sessions.append(Session(key=str(s['SessionId']), date=iso, title=all_names, text=text))
    return sessions
