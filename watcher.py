"""Watches with subscribers (persisted to watches.json) and the polling loop.

One watch per (site, date, movie); each Telegram user subscribes to it separately.
Every site is fetched once per cycle and the result is shared by all its watches.
"""
import json
import threading
import uuid
from collections import defaultdict
from dataclasses import asdict, dataclass, field
from datetime import date, datetime
from pathlib import Path
from typing import Callable

from sites import get_site

STORE_PATH = Path(__file__).with_name('watches.json')

# send(chat_ids, text)
Sender = Callable[[list[int], str], None]


@dataclass
class Watch:
    id: str
    site: str
    date: str | None  # YYYY-MM-DD, None for sites without dates
    movie: str = ''   # lowercase substring of the title, '' = any
    subscribers: list[int] = field(default_factory=list)
    found: dict[str, str] = field(default_factory=dict)  # last seen sessions: key -> text
    last_check: str = ''

    def title(self) -> str:
        text = get_site(self.site).TITLE
        if self.date:
            text += f', {date.fromisoformat(self.date):%d.%m.%Y}'
        if self.movie:
            text += f', «{self.movie}»'
        return text


class Store:
    def __init__(self, path: Path = STORE_PATH):
        self.path = path
        self.lock = threading.RLock()
        self.watches: dict[str, Watch] = {}
        if path.exists():
            for raw in json.loads(path.read_text()):
                w = Watch(**raw)
                self.watches[w.id] = w

    def save(self) -> None:
        with self.lock:
            data = [asdict(w) for w in self.watches.values()]
            self.path.write_text(json.dumps(data, ensure_ascii=False, indent=2))

    def subscribe(self, chat_id: int, site: str, day: str | None, movie: str = '') -> tuple[Watch, str]:
        """Returns (watch, status), status is 'created', 'joined' or 'already'."""
        movie = movie.strip().lower()
        with self.lock:
            for w in self.watches.values():
                if (w.site, w.date, w.movie) == (site, day, movie):
                    if chat_id in w.subscribers:
                        return w, 'already'
                    w.subscribers.append(chat_id)
                    self.save()
                    return w, 'joined'
            w = Watch(id=uuid.uuid4().hex[:8], site=site, date=day, movie=movie, subscribers=[chat_id])
            self.watches[w.id] = w
            self.save()
            return w, 'created'

    def unsubscribe(self, watch_id: str, chat_id: int) -> Watch | None:
        """Removes the chat from the watch; drops the watch when nobody is left."""
        with self.lock:
            w = self.watches.get(watch_id)
            if not w or chat_id not in w.subscribers:
                return None
            w.subscribers.remove(chat_id)
            if not w.subscribers:
                del self.watches[watch_id]
            self.save()
            return w

    def remove(self, watch_id: str) -> None:
        with self.lock:
            self.watches.pop(watch_id, None)
            self.save()

    def all(self) -> list[Watch]:
        with self.lock:
            return list(self.watches.values())

    def for_chat(self, chat_id: int) -> list[Watch]:
        return [w for w in self.all() if chat_id in w.subscribers]


class Checker:
    def __init__(self, store: Store, send: Sender, interval: int):
        self.store = store
        self.send = send
        self.interval = interval
        self.failing_sites: set[str] = set()
        self.wake = threading.Event()  # set() to check right now (e.g. a new watch)

    def check_once(self) -> None:
        by_site: dict[str, list[Watch]] = defaultdict(list)
        for w in self.store.all():
            if w.date and date.fromisoformat(w.date) < date.today():
                self.store.remove(w.id)
                self.send(w.subscribers, f'⌛ {w.title()}: дата прошла, слежение снято')
                continue
            by_site[w.site].append(w)

        for site, watches in by_site.items():
            subscribers = sorted({c for w in watches for c in w.subscribers})
            dates = sorted({w.date for w in watches if w.date})
            try:
                sessions = get_site(site).fetch(dates)
            except Exception as e:
                print(f'[{site}] ERROR: {e}')
                if site not in self.failing_sites:
                    self.failing_sites.add(site)
                    self.send(subscribers, f'⚠️ {get_site(site).TITLE}: ошибка проверки: {str(e)[:300]}')
                continue
            if site in self.failing_sites:
                self.failing_sites.discard(site)
                self.send(subscribers, f'✅ {get_site(site).TITLE}: сайт снова отвечает')

            for w in watches:
                found = {
                    s.key: s.text for s in sessions
                    if (s.date is None or s.date == w.date) and (not w.movie or w.movie in s.title.lower())
                }
                if any(k not in w.found for k in found):
                    lines = [f'🎟 Билеты появились! {w.title()} ({len(found)})']
                    lines += [f'- {t}' for t in found.values()]
                    self.send(w.subscribers, '\n'.join(lines))
                # Forget sessions that disappeared, so they are reported again if they come back
                w.found = found
                w.last_check = datetime.now().strftime('%d.%m %H:%M:%S')
                print(f'[{site}] {w.title()}: found={len(found)}')
            self.store.save()

    def run_forever(self) -> None:
        while True:
            try:
                self.check_once()
            except Exception as e:  # never let the loop die
                print('checker crashed:', e)
            self.wake.wait(self.interval)
            self.wake.clear()
