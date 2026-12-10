"""https://kinopark.am — cinema in Yerevan.

The schedule is not served by a public JSON endpoint: the Next.js home page
embeds it server-side as `{"schedules":[{"Date":"DD-MM-YYYY","Movie":[...]}]}`.
A date shows up there once sessions for it go on sale.
"""

import json
from datetime import date as date_cls

import requests

TITLE = 'Kinopark (Ереван)'
NEEDS_DATE = True

PAGE_URL = 'https://kinopark.am/en'
HEADERS = {'User-Agent': 'Mozilla/5.0 (X11; Linux x86_64; rv:146.0) Gecko/20100101 Firefox/146.0'}
MARKER = '{"schedules":'


def check(date: str | None, movie: str = '') -> dict[str, str]:
    r = requests.get(PAGE_URL, headers=HEADERS, timeout=20)
    r.raise_for_status()
    html = r.text.replace('\\"', '"')

    start = html.find(MARKER)
    if start == -1:
        raise ValueError('schedules block not found on page: site layout changed?')
    schedules, _ = json.JSONDecoder().raw_decode(html[start:])

    wanted = date_cls.fromisoformat(date).strftime('%d-%m-%Y')
    found = {}
    for day in schedules['schedules']:
        if day['Date'] != wanted:
            continue
        for s in day['Movie']:
            name = s['MovieName'].get('en') or s['MovieName'].get('am', '?')
            if movie and movie.lower() not in name.lower():
                continue
            attrs = ', '.join(s.get('SessionAttributeNames') or [])
            found[s['SessionId']] = (
                f"{s['Time']} {name} ({attrs}), {s['ScreenName']}, "
                f"{s['TicketPrice']} AMD, мест: {s['SeatsAvailable']}"
            )
    return found
