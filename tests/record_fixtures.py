"""Save real site responses to tests/fixtures (run when a site changes its layout).

Usage: .venv/bin/python tests/record_fixtures.py [kinopark moscowcinema cinemastar]
"""
import gzip
import json
import sys
from datetime import date, timedelta
from pathlib import Path

import requests

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from sites import cinemastar, kinopark, moscowcinema  # noqa: E402

OUT = Path(__file__).resolve().parent.parent / 'tests' / 'fixtures'
OUT.mkdir(parents=True, exist_ok=True)

# Record every response the site modules receive, in call order
recorded = []
real_send = requests.Session.send


def recording_send(self, request, **kwargs):
    response = real_send(self, request, **kwargs)
    recorded.append(response)
    return response


requests.Session.send = recording_send

today = date.today()
dates = [(today + timedelta(days=i)).isoformat() for i in range(3)]
meta_path = OUT / 'meta.json'
meta = json.loads(meta_path.read_text()) if meta_path.exists() else {}
wanted = sys.argv[1:] or ['kinopark', 'moscowcinema', 'cinemastar']

# kinopark: one GET
if 'kinopark' in wanted:
    recorded.clear()
    sessions = kinopark.fetch(dates)
    (OUT / 'kinopark.html.gz').write_bytes(gzip.compress(recorded[-1].text.encode()))
    meta['kinopark'] = {'recorded_on': today.isoformat(), 'dates': dates, 'sessions': len(sessions)}
    print('kinopark', len(sessions))

# moscowcinema: one GET (dates on the page have no year: tests freeze "today" to recorded_on)
if 'moscowcinema' in wanted:
    recorded.clear()
    sessions = moscowcinema.fetch(dates)
    (OUT / 'moscowcinema.html.gz').write_bytes(gzip.compress(recorded[-1].text.encode()))
    meta['moscowcinema'] = {'recorded_on': today.isoformat(), 'dates': dates, 'sessions': len(sessions)}
    print('moscowcinema', len(sessions))

# cinemastar: GET home page, POST livewire update (two dates: 3 cinemas x 2 = 6 components)
if 'cinemastar' in wanted:
    recorded.clear()
    sessions = cinemastar.fetch(dates[:2])
    (OUT / 'cinemastar.html.gz').write_bytes(gzip.compress(recorded[0].text.encode()))
    (OUT / 'cinemastar_update.json.gz').write_bytes(gzip.compress(recorded[-1].text.encode()))
    meta['cinemastar'] = {'recorded_on': today.isoformat(), 'dates': dates[:2], 'sessions': len(sessions)}
    print('cinemastar', len(sessions))

meta_path.write_text(json.dumps(meta, indent=2) + '\n')
print('saved to', OUT)
