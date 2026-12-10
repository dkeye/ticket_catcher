"""SQLite storage for everything except watches: users, site state, daily stats.

Every write is one transaction, so a crash can't leave a half-written file.
Watches stay in watches.json (see watcher.Store).
"""
import sqlite3
import threading
import time
from dataclasses import dataclass
from datetime import date, timedelta
from pathlib import Path

DB_PATH = Path(__file__).with_name('bot.db')

SCHEMA = '''
CREATE TABLE IF NOT EXISTS users (
    id INTEGER PRIMARY KEY,
    status TEXT NOT NULL CHECK (status IN ('allowed', 'pending', 'rejected', 'banned')),
    name TEXT NOT NULL DEFAULT '',
    username TEXT NOT NULL DEFAULT '',
    requested_at REAL,           -- unix time of the access request
    updated_at REAL NOT NULL
);
CREATE TABLE IF NOT EXISTS sites (
    name TEXT PRIMARY KEY,
    enabled INTEGER NOT NULL DEFAULT 1,  -- switched off by the admin
    auto_off INTEGER NOT NULL DEFAULT 0, -- failing for hours: checked rarely until it answers
    failing_since REAL,                  -- unix time of the first failure in a row
    fail_count INTEGER NOT NULL DEFAULT 0,
    admin_warned INTEGER NOT NULL DEFAULT 0,
    users_warned INTEGER NOT NULL DEFAULT 0,
    last_ok REAL,
    last_error TEXT NOT NULL DEFAULT '',
    last_error_at REAL
);
CREATE TABLE IF NOT EXISTS stats_daily (
    day TEXT NOT NULL,     -- YYYY-MM-DD
    site TEXT NOT NULL,    -- '' for events not tied to a site
    kind TEXT NOT NULL,    -- check_ok, check_fail, alert, ...
    count INTEGER NOT NULL DEFAULT 0,
    total REAL NOT NULL DEFAULT 0,  -- e.g. sum of response times for check_ok
    PRIMARY KEY (day, site, kind)
);
'''

USER_STATUSES = ('allowed', 'pending', 'rejected', 'banned')


@dataclass
class User:
    id: int
    status: str
    name: str = ''
    username: str = ''
    requested_at: float | None = None
    updated_at: float = 0


@dataclass
class SiteState:
    name: str
    enabled: bool = True
    auto_off: bool = False
    failing_since: float | None = None
    fail_count: int = 0
    admin_warned: bool = False
    users_warned: bool = False
    last_ok: float | None = None
    last_error: str = ''
    last_error_at: float | None = None


class Database:
    def __init__(self, path: Path | str = DB_PATH):
        self.lock = threading.RLock()
        # the bot handlers and the checker run in different threads: share one connection under a lock
        self.conn = sqlite3.connect(str(path), check_same_thread=False, isolation_level=None)
        self.conn.row_factory = sqlite3.Row
        with self.lock:
            self.conn.execute('PRAGMA journal_mode=WAL')
            self.conn.executescript(SCHEMA)

    def _write(self, sql: str, params: tuple = ()) -> None:
        with self.lock:
            self.conn.execute('BEGIN')
            try:
                self.conn.execute(sql, params)
                self.conn.execute('COMMIT')
            except Exception:
                self.conn.execute('ROLLBACK')
                raise

    def _rows(self, sql: str, params: tuple = ()) -> list[sqlite3.Row]:
        with self.lock:
            return self.conn.execute(sql, params).fetchall()

    # ---- users ----

    def get_user(self, user_id: int) -> User | None:
        rows = self._rows('SELECT * FROM users WHERE id = ?', (user_id,))
        return User(**dict(rows[0])) if rows else None

    def users(self, status: str | None = None) -> list[User]:
        if status:
            rows = self._rows('SELECT * FROM users WHERE status = ? ORDER BY updated_at DESC', (status,))
        else:
            rows = self._rows('SELECT * FROM users ORDER BY updated_at DESC')
        return [User(**dict(r)) for r in rows]

    def set_user(self, user_id: int, status: str, name: str | None = None, username: str | None = None) -> None:
        """Create or update a user; name/username None keeps the stored ones."""
        if status not in USER_STATUSES:
            raise ValueError(status)
        self._write(
            '''INSERT INTO users (id, status, name, username, updated_at) VALUES (?, ?, ?, ?, ?)
               ON CONFLICT(id) DO UPDATE SET status = excluded.status, updated_at = excluded.updated_at,
                   name = COALESCE(?, name), username = COALESCE(?, username)''',
            (user_id, status, name or '', username or '', time.time(), name, username),
        )

    def request_access(self, user_id: int, name: str, username: str, daily_limit: int) -> str:
        """Returns 'sent', 'already' (pending), 'denied' (rejected/banned/allowed) or 'limit'."""
        with self.lock:
            user = self.get_user(user_id)
            if user and user.status == 'pending':
                return 'already'
            if user:
                return 'denied'
            day_ago = time.time() - 86400
            recent = self._rows('SELECT COUNT(*) AS n FROM users WHERE requested_at > ?', (day_ago,))[0]['n']
            if recent >= daily_limit:
                return 'limit'
            self._write(
                'INSERT INTO users (id, status, name, username, requested_at, updated_at) VALUES (?, ?, ?, ?, ?, ?)',
                (user_id, 'pending', name, username, time.time(), time.time()),
            )
            return 'sent'

    # ---- sites ----

    def site(self, name: str) -> SiteState:
        rows = self._rows('SELECT * FROM sites WHERE name = ?', (name,))
        if not rows:
            return SiteState(name=name)
        raw = dict(rows[0])
        for flag in ('enabled', 'auto_off', 'admin_warned', 'users_warned'):
            raw[flag] = bool(raw[flag])
        return SiteState(**raw)

    def save_site(self, s: SiteState) -> None:
        self._write(
            '''INSERT OR REPLACE INTO sites (name, enabled, auto_off, failing_since, fail_count, admin_warned,
                   users_warned, last_ok, last_error, last_error_at) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)''',
            (s.name, int(s.enabled), int(s.auto_off), s.failing_since, s.fail_count, int(s.admin_warned),
             int(s.users_warned), s.last_ok, s.last_error, s.last_error_at),
        )

    # ---- stats ----

    def add_stat(self, kind: str, site: str = '', value: float = 0, count: int = 1) -> None:
        self._write(
            '''INSERT INTO stats_daily (day, site, kind, count, total) VALUES (?, ?, ?, ?, ?)
               ON CONFLICT(day, site, kind) DO UPDATE SET count = count + excluded.count,
                   total = total + excluded.total''',
            (date.today().isoformat(), site, kind, count, value),
        )

    def stats(self, days: int) -> dict[tuple[str, str], tuple[int, float]]:
        """(site, kind) -> (count, total) over the last `days` days including today."""
        since = (date.today() - timedelta(days=days - 1)).isoformat()
        rows = self._rows(
            'SELECT site, kind, SUM(count) AS n, SUM(total) AS t FROM stats_daily WHERE day >= ? GROUP BY site, kind',
            (since,),
        )
        return {(r['site'], r['kind']): (r['n'], r['t']) for r in rows}
