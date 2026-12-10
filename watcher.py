"""Watches with subscribers (persisted to watches.json) and the polling loop.

One watch per (site, date, movie); each Telegram user subscribes to it separately.
Every site is fetched once per cycle and the result is shared by all its watches.

Sales open in date order: if a future date has no sessions yet, later dates
can't have them either. So each cycle asks only for the dates already open plus
the first one that is not; watches on later dates wait (`blocked_by`).
"""
import json
import os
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

from db import Database, SiteState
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
        """Atomic write: a crash mid-write leaves the old file, never a broken one."""
        with self.lock:
            data = [asdict(w) for w in self.watches.values()]
            tmp = self.path.with_name(self.path.name + '.tmp')
            with open(tmp, 'w') as f:
                f.write(json.dumps(data, ensure_ascii=False, indent=2))
                f.flush()
                os.fsync(f.fileno())
            os.replace(tmp, self.path)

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
    # A failing site: single timeouts are normal, so people hear about it only when it lasts
    ADMIN_ALERT_AFTER = 15 * 60   # admins get the error text
    USER_ALERT_AFTER = 60 * 60    # subscribers learn they may miss tickets
    AUTO_OFF_AFTER = 6 * 3600     # then the site is checked only every AUTO_OFF_INTERVAL
    AUTO_OFF_INTERVAL = 6 * 3600  # until it answers again

    def __init__(self, store: Store, send: Sender, interval: int, db: Database, admins: list[int]):
        self.store = store
        self.send = send
        self.default_interval = interval  # for sites without their own CHECK_INTERVAL
        self.db = db
        self.admins = admins
        self.open_dates: dict[str, set[str]] = {}  # site -> dates seen on sale last time
        self.next_check: dict[str, float] = {}  # site -> time.time() of the next fetch
        self.wake = threading.Event()

    def interval(self, site: str) -> int:
        if self.db.site(site).auto_off:
            return self.AUTO_OFF_INTERVAL
        return getattr(get_site(site), 'CHECK_INTERVAL', self.default_interval)

    def check_now(self, site: str) -> None:
        """Fetch this site on the next tick (e.g. a new watch), regardless of its schedule."""
        self.next_check[site] = 0
        self.wake.set()

    def site_status(self, site: str) -> str:
        """'off' (by admin), 'auto_off' (failing for hours), 'failing' (long enough to tell) or 'ok'."""
        s = self.db.site(site)
        if not s.enabled:
            return 'off'
        if s.auto_off:
            return 'auto_off'
        if s.admin_warned:
            return 'failing'
        return 'ok'

    def subscribers_of(self, site: str) -> list[int]:
        return sorted({c for w in self.store.all() if w.site == site for c in w.subscribers})

    def set_enabled(self, site: str, enabled: bool) -> int:
        """Admin switch. Tells the site's subscribers; returns how many were told."""
        s = self.db.site(site)
        if s.enabled == enabled:
            return 0
        title = escape(get_site(site).TITLE)
        subscribers = self.subscribers_of(site)
        if enabled:
            self.db.save_site(SiteState(name=site, last_ok=s.last_ok))  # fresh start: no failure history
            self.send(subscribers, f'▶️ <b>{title}</b> снова включён, слежу дальше.')
            self.check_now(site)
        else:
            s.enabled = False
            self.db.save_site(s)
            self.send(subscribers, f'⏸ <b>{title}</b> временно отключён, подписки на паузе. '
                                   'Напишу, когда включу обратно.')
        return len(subscribers)

    def check_once(self, force: bool = False) -> None:
        """Check every enabled site whose time has come (all of them if force)."""
        now = time.time()
        by_site: dict[str, list[Watch]] = defaultdict(list)
        for w in self.store.all():
            if w.date and date.fromisoformat(w.date) < date.today():
                self.store.remove(w.id)
                self.send(w.subscribers, f'⌛ {escape(w.title())}: дата прошла, слежение снято')
                continue
            by_site[w.site].append(w)

        for site, watches in by_site.items():
            if not self.db.site(site).enabled:
                continue
            if not force and now < self.next_check.get(site, 0):
                continue
            interval = self.interval(site)
            self.next_check[site] = now + interval * random.uniform(1 - self.JITTER, 1 + self.JITTER)
            subscribers = sorted({c for w in watches for c in w.subscribers})
            dates = sorted({w.date for w in watches if w.date})
            started = time.monotonic()
            try:
                sessions, checked = self.fetch_open_dates(site, dates)
            except Exception as e:
                self.db.add_stat('check_fail', site)
                self.on_failure(site, subscribers, e, now)
                continue
            self.db.add_stat('check_ok', site, time.monotonic() - started)
            self.on_success(site, subscribers, now)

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
                    self.db.add_stat('alert', site, count=len(w.subscribers))
                # Forget sessions that disappeared, so they are reported again if they come back
                w.found = found
                w.last_check = datetime.now().strftime('%d.%m %H:%M:%S')
                print(f'{datetime.now():%H:%M:%S} [{site}] {w.title()}: found={len(found)}', flush=True)
            self.store.save()

    def on_failure(self, site: str, subscribers: list[int], error: Exception, now: float) -> None:
        s = self.db.site(site)
        if s.failing_since is None:
            s.failing_since = now
        s.fail_count += 1
        s.last_error = str(error)[:300]
        s.last_error_at = now
        failing_for = now - s.failing_since
        print(f'[{site}] ERROR ({s.fail_count} in a row, {failing_for / 60:.0f} min): {error}', flush=True)
        title = escape(get_site(site).TITLE)

        if failing_for >= self.ADMIN_ALERT_AFTER and not s.admin_warned:
            s.admin_warned = True
            self.send(self.admins, f'⚠️ <b>{title}</b> не отвечает {failing_for / 60:.0f} мин '
                                   f'({s.fail_count} проверок)\n<code>{escape(s.last_error)}</code>')
        if failing_for >= self.USER_ALERT_AFTER and not s.users_warned:
            s.users_warned = True
            self.send(subscribers, f'⚠️ <b>{title}</b> не отвечает уже час. Могу пропустить билеты — '
                                   'загляни на сайт сам. Напишу, когда он снова заработает.')
        if failing_for >= self.AUTO_OFF_AFTER and not s.auto_off:
            s.auto_off = True
            self.next_check[site] = now + self.AUTO_OFF_INTERVAL
            self.send(self.admins, f'🔴 <b>{title}</b> не отвечает {failing_for / 3600:.0f} ч: '
                                   'проверяю раз в 6 ч, включу сам, когда ответит.')
        self.db.save_site(s)

    def on_success(self, site: str, subscribers: list[int], now: float) -> None:
        s = self.db.site(site)
        title = escape(get_site(site).TITLE)
        if s.failing_since is not None:
            down = (now - s.failing_since) / 60
            down_text = f'{down:.0f} мин' if down < 120 else f'{down / 60:.0f} ч'
            if s.admin_warned:
                self.send(self.admins, f'✅ <b>{title}</b> снова отвечает (лежал {down_text})')
            if s.users_warned:
                self.send(subscribers, f'✅ <b>{title}</b> снова работает, слежу дальше.')
        # keep `enabled`: the admin may have switched the site off while this check was running
        self.db.save_site(SiteState(name=site, enabled=s.enabled, last_ok=now, last_error=s.last_error,
                                    last_error_at=s.last_error_at))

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
