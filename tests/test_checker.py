"""Polling loop: notifications, date gating, failure alerts. Sites are faked."""
from types import SimpleNamespace

import pytest

import watcher
from conftest import frozen_date
from sites import Session
from watcher import Checker, Store

TODAY = '2026-12-10'


class FakeSite:
    """Pretends to be a sites.<name> module; `open` maps date -> sessions on sale."""

    def __init__(self):
        self.open: dict[str, list[Session]] = {}
        self.error: Exception | None = None
        self.requests: list[list[str]] = []

    def fetch(self, dates):
        self.requests.append(list(dates))
        if self.error:
            raise self.error
        return [s for d in dates for s in self.open.get(d, [])]


def sess(key, day, movie='Dune: Part Two', time='19:00'):
    return Session(key=key, date=day, title=f'{movie} дюна', movie=movie, time=time, url='https://x.am/' + key)


@pytest.fixture
def env(tmp_path, monkeypatch):
    site = FakeSite()
    module = SimpleNamespace(TITLE='Fake cinema', NEEDS_DATE=True, CHECK_INTERVAL=600, fetch=site.fetch)
    monkeypatch.setattr(watcher, 'get_site', lambda name: module)
    monkeypatch.setattr(watcher, 'date', frozen_date(TODAY))
    clock = [1000.0]
    monkeypatch.setattr(watcher.time, 'monotonic', lambda: clock[0])
    sent = []
    store = Store(tmp_path / 'w.json')
    checker = Checker(store, lambda chats, text: sent.append((list(chats), text)), 600)
    return SimpleNamespace(site=site, store=store, checker=checker, sent=sent, clock=clock)


def texts(env):
    return [t for _, t in env.sent]


# --- notifications ------------------------------------------------------------

def test_first_sessions_are_announced_without_new_marks(env):
    env.store.subscribe(1, 'fake', '2026-12-11', 'dune')
    env.site.open['2026-12-11'] = [sess('a', '2026-12-11'), sess('b', '2026-12-11', time='21:00')]
    env.checker.check_once(force=True)
    assert len(env.sent) == 1
    chats, text = env.sent[0]
    assert chats == [1]
    assert 'Билеты появились' in text and 'сеансов: 2' in text
    assert '🆕' not in text and 'новых' not in text


def test_only_new_sessions_trigger_and_get_marked(env):
    env.store.subscribe(1, 'fake', '2026-12-11')
    env.site.open['2026-12-11'] = [sess('a', '2026-12-11')]
    env.checker.check_once(force=True)
    env.checker.check_once(force=True)
    assert len(env.sent) == 1, 'nothing new: no repeat alert'

    env.site.open['2026-12-11'].append(sess('b', '2026-12-11', time='22:00'))
    env.checker.check_once(force=True)
    assert len(env.sent) == 2
    text = texts(env)[1]
    assert 'новых: 1' in text and text.count('🆕') == 1
    assert '🆕 <b><a href="https://x.am/b">22:00</a></b>' in text.split('\n')


def test_session_that_disappears_and_returns_is_reported_again(env):
    env.store.subscribe(1, 'fake', '2026-12-11')
    env.site.open['2026-12-11'] = [sess('a', '2026-12-11')]
    env.checker.check_once(force=True)
    env.site.open['2026-12-11'] = []
    env.checker.check_once(force=True)
    env.site.open['2026-12-11'] = [sess('a', '2026-12-11')]
    env.checker.check_once(force=True)
    assert len(env.sent) == 2


def test_movie_filter_and_subscribers(env):
    env.store.subscribe(1, 'fake', '2026-12-11', 'dune')
    env.store.subscribe(2, 'fake', '2026-12-11', 'avatar')
    env.store.subscribe(3, 'fake', '2026-12-11', 'ДЮНА')  # matched against the Russian name in title
    env.site.open['2026-12-11'] = [sess('a', '2026-12-11')]
    env.checker.check_once(force=True)
    assert sorted(chats[0] for chats, _ in env.sent) == [1, 3]
    assert len(env.site.requests) == 1, 'one fetch per site for all its watches'


def test_watch_for_a_past_date_is_removed(env):
    env.store.subscribe(1, 'fake', '2026-12-09')
    env.checker.check_once(force=True)
    assert env.store.all() == []
    assert 'дата прошла' in texts(env)[0]


def test_site_is_not_fetched_before_its_interval(env):
    env.store.subscribe(1, 'fake', '2026-12-11')
    env.checker.check_once()
    env.clock[0] += 300
    env.checker.check_once()
    assert len(env.site.requests) == 1
    env.clock[0] += 400  # 700 s > 600 s * (1 + jitter)
    env.checker.check_once()
    assert len(env.site.requests) == 2


# --- dates go on sale in order -------------------------------------------------

def test_later_dates_wait_for_the_first_closed_one(env):
    for day in ['2026-12-11', '2026-12-12', '2026-12-13']:
        env.store.subscribe(1, 'fake', day)
    env.site.open['2026-12-11'] = [sess('a', '2026-12-11')]

    env.checker.check_once(force=True)  # first run: one request for every date
    env.checker.check_once(force=True)
    assert env.site.requests[-1] == ['2026-12-11', '2026-12-12'], '13th is not asked while 12th is closed'
    blocked = {w.date: w.blocked_by for w in env.store.all()}
    assert blocked == {'2026-12-11': '', '2026-12-12': '', '2026-12-13': '2026-12-12'}

    env.site.open['2026-12-12'] = [sess('b', '2026-12-12')]
    env.checker.check_once(force=True)
    assert env.site.requests[-2:] == [['2026-12-11', '2026-12-12'], ['2026-12-11', '2026-12-12', '2026-12-13']], \
        '12th opened: 13th is checked in the same cycle'
    assert all(not w.blocked_by for w in env.store.all())


# --- failures ------------------------------------------------------------------

def test_short_outage_is_not_reported(env):
    env.store.subscribe(1, 'fake', '2026-12-11')
    env.site.error = TimeoutError('Read timed out')
    env.checker.check_once(force=True)
    env.clock[0] += 600
    env.checker.check_once(force=True)
    env.site.error = None
    env.clock[0] += 600
    env.checker.check_once(force=True)
    assert env.sent == []
    assert env.checker.fail_counts == {}


def test_long_outage_is_reported_once_then_recovery(env):
    env.store.subscribe(1, 'fake', '2026-12-11')
    env.site.error = TimeoutError('Read timed out')
    for _ in range(4):  # 0, 10, 20, 30 minutes
        env.checker.check_once(force=True)
        env.clock[0] += 600
    alerts = [t for t in texts(env) if 'ошибка проверки' in t]
    assert len(alerts) == 1 and 'Read timed out' in alerts[0]
    assert 'fake' in env.checker.failing_sites

    env.site.error = None
    env.checker.check_once(force=True)
    assert 'сайт снова отвечает' in texts(env)[-1]
    assert env.checker.failing_sites == set()


def test_error_text_is_escaped(env):
    env.store.subscribe(1, 'fake', '2026-12-11')
    env.site.error = ValueError('<html> broke')
    env.checker.check_once(force=True)
    env.clock[0] += Checker.FAIL_ALERT_AFTER
    env.checker.check_once(force=True)
    assert '&lt;html&gt; broke' in texts(env)[0]
