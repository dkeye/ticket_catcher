"""https://moscowcinema.com (redirects to kinomoscow.am) — Moscow cinema in Yerevan.

The home page holds the whole schedule: date tabs
`<li data-id="schedule-N">… 16.12 …</li>` (dates without a year) and one
`<div id="schedule-N">` table per tab. The site shows about a week ahead.
The /ru prefix makes the site answer in Russian.
"""
import html
import re
from datetime import date

import requests

from sites import Session

TITLE = 'Москва (Ереван)'
NEEDS_DATE = True
CHECK_INTERVAL = 600  # seconds

PAGE_URL = 'https://kinomoscow.am/ru'
HEADERS = {'User-Agent': 'Mozilla/5.0 (X11; Linux x86_64; rv:146.0) Gecko/20100101 Firefox/146.0'}


def _text(fragment: str) -> str:
    return ' '.join(html.unescape(re.sub(r'<[^>]+>', ' ', fragment)).split())


def _with_year(day: int, month: int) -> date:
    """dd.mm from the page -> full date, assuming the schedule is around today."""
    today = date.today()
    d = date(today.year, month, day)
    if (d - today).days < -180:  # e.g. 02.01 seen in late December
        d = d.replace(year=today.year + 1)
    elif (d - today).days > 180:
        d = d.replace(year=today.year - 1)
    return d


def fetch(dates: list[str]) -> list[Session]:
    r = requests.get(PAGE_URL, headers=HEADERS, timeout=(10, 40))  # site is slow at times
    r.raise_for_status()
    page = re.sub(r'<svg.*?</svg>|<script.*?</script>|<style.*?</style>', '', r.text, flags=re.S)

    tabs = {}
    for tab_id, body in re.findall(r'<li[^>]*data-id="(schedule-\d+)"[^>]*>(.*?)</li>', page, flags=re.S):
        m = re.search(r'\b(\d{2})\.(\d{2})\b', _text(body))
        if m:
            tabs[tab_id] = _with_year(int(m.group(1)), int(m.group(2))).isoformat()
    if not tabs:
        raise ValueError('schedule date tabs not found: site layout changed?')

    sessions = []
    for tab_id, day in tabs.items():
        if day not in dates:
            continue
        start = page.find(f'<div id="{tab_id}"')
        if start == -1:
            continue
        end = page.find('<div id="schedule-', start + 1)
        block = page[start:end if end != -1 else len(page)]
        for row in re.findall(r'<tr>.*?</tr>', block, flags=re.S):
            if 'ScheduleTable__time' not in row:
                continue
            link = re.search(r'href="[^"]*/halls/(\d+)"', row)
            movie = re.search(r'<a href="[^"]*/(?:ongoing|upcoming)/([a-z0-9-]+)"[^>]*>(.*?)</a>', row, flags=re.S)
            if not link or not movie:
                continue

            def cell(cls: str) -> str:
                m = re.search(rf'class="ScheduleTable__{cls}[^"]*"[^>]*>(.*?)</td>', row, flags=re.S)
                return _text(m.group(1)) if m else ''

            name = _text(movie.group(2))
            sessions.append(Session(
                key=link.group(1),
                date=day,
                title=f"{name} {movie.group(1).replace('-', ' ')}",
                movie=name,
                time=cell('time').split(' ')[0],
                details=' · '.join(x for x in [cell('hall'), cell('lang'), cell('price')] if x),
                url=f'https://kinomoscow.am/ru/halls/{link.group(1)}',
            ))
    return sessions
