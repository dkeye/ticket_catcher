"""Watches with subscribers (persisted to watches.json) and the polling loop.

One watch per (site, date, movie); each Telegram user subscribes to it separately.
Every site is fetched once per cycle and the result is shared by all its watches.

Sales open in date order: if a future date has no sessions yet, later dates
can't have them either. So each cycle asks only for the dates already open plus
the first one that is not; watches on later dates wait (`blocked_by`).
"""
import json
import random
import threading
import time
import uuid
from collections import defaultdict
from dataclasses import asdict, dataclass, field
from datetime import date, datetime
from html import escape
from pathlib import Path
from typing import Callable

from formatting import format_sessions
from sites import get_site

STORE_PATH = Path(__file__).with_name('watches.json')

WEEKDAYS = ['пн', 'вт', 'ср', 'чт', 'пт', 'сб', 'вс']

# send(chat_ids, html_text)
Sender = Callable[[list[int], str], None]


@dataclass
class Watch:
    id: str
    site: str
    date: str | None  # YYYY-MM-DD, None for sites without dates
    movie: str = ''   # lowercase substring of the title, '' = any
    subscribers: list[int] = field(default_factory=list)
    found: dict[str, dict] = field(default_factory=dict)  # last seen sessions: key -> Session dict
    last_check: str = ''
    blocked_by: str = ''  # earlier date that is not on sale yet, so this one is not checked

    def title(self) -> str:
        text = get_site(self.site).TITLE
        if self.date:
            d = date.fromisoformat(self.date)
            text += f', {WEEKDAYS[d.weekday()]} {d:%d.%m.%Y}'
        if self.movie:
            text += f', «{self.movie}»'
        return text

    def short_title(self) -> str:
        """Compact form for buttons: 'Cinema Star · пт 18.12 · dune'."""
        parts = [get_site(self.site).TITLE.split(' (')[0]]
        if self.date:
            d = date.fromisoformat(self.date)
            parts.append(f'{WEEKDAYS[d.weekday()]} {d:%d.%m}')
        parts.append(self.movie or 'любой фильм')
        return ' · '.join(parts)


class Store:
    def __init__(self, path: Path = STORE_PATH):
        self.path = path
        self.lock = threading.RLock()
        self.watches: dict[str, Watch] = {}
        if path.exists():
            for raw in json.loads(path.read_text()):
                w = Watch(**raw)
                if any(not isinstance(v, dict) for v in w.found.values()):
                    w.found = {}  # old format (key -> text line)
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

    def unsubscribe_all(self, chat_id: int) -> int:
        """Removes the chat from every watch; returns how many subscriptions it had."""
        count = 0
        for w in self.for_chat(chat_id):
            if self.unsubscribe(w.id, chat_id):
                count += 1
        return count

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
    TICK = 5  # seconds between scheduler wake-ups
    JITTER = 0.1  # ±10% so requests do not hit the site on an exact timer
    FAIL_ALERT_AFTER = 15 * 60  # seconds a site must keep failing before users are warned

    def __init__(self, store: Store, send: Sender, interval: int):
        self.store = store
        self.send = send
        self.default_interval = interval  # for sites without their own CHECK_INTERVAL
        self.failing_sites: set[str] = set()  # sites users were warned about
        self.fail_counts: dict[str, int] = defaultdict(int)  # consecutive failed checks
        self.failing_since: dict[str, float] = {}  # site -> time.monotonic() of the first failure
        self.open_dates: dict[str, set[str]] = {}  # site -> dates seen on sale last time
        self.next_check: dict[str, float] = {}  # site -> time.monotonic() of the next fetch
        self.wake = threading.Event()

    def interval(self, site: str) -> int:
        return getattr(get_site(site), 'CHECK_INTERVAL', self.default_interval)

    def check_now(self, site: str) -> None:
        """Fetch this site on the next tick (e.g. a new watch), regardless of its schedule."""
        self.next_check[site] = 0
        self.wake.set()

    def check_once(self, force: bool = False) -> None:
        """Check every site whose time has come (all sites if force)."""
        now = time.monotonic()
        by_site: dict[str, list[Watch]] = defaultdict(list)
        for w in self.store.all():
            if w.date and date.fromisoformat(w.date) < date.today():
                self.store.remove(w.id)
                self.send(w.subscribers, f'⌛ {escape(w.title())}: дата прошла, слежение снято')
                continue
            by_site[w.site].append(w)

        for site, watches in by_site.items():
            if not force and now < self.next_check.get(site, 0):
                continue
            interval = self.interval(site)
            self.next_check[site] = now + interval * random.uniform(1 - self.JITTER, 1 + self.JITTER)
            subscribers = sorted({c for w in watches for c in w.subscribers})
            dates = sorted({w.date for w in watches if w.date})
            try:
                sessions, checked = self.fetch_open_dates(site, dates)
            except Exception as e:
                self.fail_counts[site] += 1
                self.failing_since.setdefault(site, now)
                print(f'[{site}] ERROR ({self.fail_counts[site]} in a row): {e}')
                failing_long = now - self.failing_since[site] >= self.FAIL_ALERT_AFTER
                if failing_long and site not in self.failing_sites:
                    self.failing_sites.add(site)
                    self.send(subscribers, f'⚠️ <b>{escape(get_site(site).TITLE)}</b>: ошибка проверки\n<code>{escape(str(e)[:300])}</code>')
                continue
            self.fail_counts.pop(site, None)
            self.failing_since.pop(site, None)
            if site in self.failing_sites:
                self.failing_sites.discard(site)
                self.send(subscribers, f'✅ <b>{escape(get_site(site).TITLE)}</b>: сайт снова отвечает')

            for w in watches:
                if w.date and w.date not in checked:
                    w.blocked_by = checked[-1]  # the first date not on sale yet
                    continue
                w.blocked_by = ''
                found = {
                    s.key: asdict(s) for s in sessions
                    if (s.date is None or s.date == w.date) and (not w.movie or w.movie in s.title.lower())
                }
                new_keys = {k for k in found if k not in w.found}
                if new_keys:
                    header = f'🎟 <b>Билеты появились!</b>\n{escape(w.title())} · сеансов: {len(found)}'
                    if w.found:  # some were known before: mark the new ones
                        header += f', новых: {len(new_keys)}'
                    else:
                        new_keys = set()
                    for message in format_sessions(header, list(found.values()), new_keys):
                        self.send(w.subscribers, message)
                # Forget sessions that disappeared, so they are reported again if they come back
                w.found = found
                w.last_check = datetime.now().strftime('%d.%m %H:%M:%S')
                print(f'{datetime.now():%H:%M:%S} [{site}] {w.title()}: found={len(found)}', flush=True)
            self.store.save()

    def fetch_open_dates(self, site: str, dates: list[str]) -> tuple[list, list[str]]:
        """Fetch sessions for the open dates plus the first future date that is not open.

        If that date turns out to be open now, the next one is fetched right away.
        Returns (sessions, dates actually checked).
        """
        module = get_site(site)
        if not dates:
            return module.fetch([]), []
        if site not in self.open_dates:  # first run: learn what is open with one request
            sessions = module.fetch(dates)
            self.open_dates[site] = {s.date for s in sessions if s.date}
            return sessions, dates
        today = date.today().isoformat()
        known_open = self.open_dates.get(site, set())
        checked: list[str] = []
        while True:
            prefix = []
            for d in dates:
                prefix.append(d)
                if d > today and d not in known_open:
                    break
            if prefix == checked:  # nothing new became open
                break
            sessions = module.fetch(prefix)
            checked = prefix
            known_open = {s.date for s in sessions if s.date}
        self.open_dates[site] = known_open
        return sessions, checked

    def run_forever(self) -> None:
        while True:
            try:
                self.check_once()
            except Exception as e:  # never let the loop die
                print('checker crashed:', e)
            self.wake.wait(self.TICK)
            self.wake.clear()
