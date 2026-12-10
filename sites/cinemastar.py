"""https://cinemastar.am — Cinema Star network in Yerevan (Dalma, Rio, Megamall).

The home page schedule is a Laravel Livewire component (`home.screenings`):
the HTML only holds today's sessions of one cinema. Switching cinema/date is a
POST to /ru/livewire/update with the component snapshot. Livewire accepts several
copies of the component in one request, so all cinema × date pairs are fetched
with one GET (snapshot, CSRF token, session cookie) and one POST.
The /ru prefix makes the site answer in Russian.
"""
import html
import json
import re

import requests

from sites import Session

TITLE = 'Cinema Star (Ереван)'
NEEDS_DATE = True
CHECK_INTERVAL = 600  # seconds

BASE_URL = 'https://cinemastar.am/ru'
HEADERS = {'User-Agent': 'Mozilla/5.0 (X11; Linux x86_64; rv:146.0) Gecko/20100101 Firefox/146.0'}
ARMENIAN = re.compile(r'[԰-֏]+\s*')


def _text(fragment: str) -> str:
    return ' '.join(html.unescape(re.sub(r'<[^>]+>', ' ', fragment)).split())


def _parse_rows(component_html: str, cinema_name: str, day: str) -> list[Session]:
    sessions = []
    for row in re.findall(r'<tr.*?</tr>', component_html, flags=re.S):
        row = re.sub(r'<svg.*?</svg>', '', row, flags=re.S)
        name = re.search(r'<h2[^>]*>(.*?)</h2>', row, flags=re.S)
        pay = re.search(r'href="(https://pay\.cinemastar\.am/(\d+)[^"]*)"', row)
        if not name or not pay:
            continue
        name = _text(name.group(1))
        slug = re.search(r'/movie/([a-z0-9-]+)', row)
        cells = [_text(c) for c in re.findall(r'<td[^>]*>(.*?)</td>', row, flags=re.S)]
        time = re.search(r'\b\d{1,2}:\d{2}\b', _text(row))
        hall = ARMENIAN.sub('', cells[0]).strip() if cells else ''
        fmt = cells[1] if len(cells) > 1 else ''
        price = cells[2] if len(cells) > 2 else ''
        sessions.append(Session(
            key=f'{cinema_name}:{pay.group(2)}',
            date=day,
            title=f"{name} {slug.group(1).replace('-', ' ') if slug else ''}",
            movie=name,
            time=time.group(0) if time else '?',
            place=cinema_name,
            details=' · '.join(x for x in [hall, fmt.upper(), price] if x),
            url=html.unescape(pay.group(1)),
        ))
    return sessions


def fetch(dates: list[str]) -> list[Session]:
    if not dates:
        return []
    http = requests.Session()
    http.headers.update(HEADERS)
    r = http.get(BASE_URL, timeout=20)
    r.raise_for_status()
    page = r.text

    csrf = re.search(r'name="csrf-token" content="([^"]+)"', page)
    update_uri = re.search(r'data-update-uri="([^"]+)"', page)
    snapshot = None
    for raw in re.findall(r'wire:snapshot="([^"]+)"', page):
        raw = html.unescape(raw)
        if '"home.screenings"' in raw:
            snapshot = raw
    cinemas = re.findall(r"changeCinema\('(\d+)'\);\".*?<p[^>]*>(.*?)</p>", page, flags=re.S)
    if not (csrf and update_uri and snapshot and cinemas):
        raise ValueError('Livewire schedule component not found: site layout changed?')

    pairs = [(cid, _text(cname).replace('Синема Стар ', ''), day) for cid, cname in cinemas for day in dates]
    payload = {
        '_token': csrf.group(1),
        'components': [
            {
                'snapshot': snapshot,
                'updates': {'selectedDate': day},
                'calls': [{'path': '', 'method': 'changeCinema', 'params': [cid]}],
            }
            for cid, _, day in pairs
        ],
    }
    r = http.post(update_uri.group(1), json=payload, timeout=30, headers={
        'X-Livewire': '1', 'X-CSRF-TOKEN': csrf.group(1), 'Referer': BASE_URL,
    })
    r.raise_for_status()
    components = r.json()['components']
    if len(components) != len(pairs):
        raise ValueError(f'Livewire returned {len(components)} components for {len(pairs)} requests')

    sessions = []
    for (cid, cname, day), comp in zip(pairs, components):
        state = json.loads(comp['snapshot'])['data']
        # the server may clamp an out-of-range date: then this answer is not about `day`
        if str(state.get('selectedCinema')) != cid or not str(state.get('selectedDate', '')).startswith(day):
            continue
        sessions += _parse_rows(comp['effects'].get('html', ''), cname, day)
    return sessions
