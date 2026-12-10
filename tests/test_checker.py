"""Polling loop: notifications, date gating, failures, site on/off. Sites are faked."""
from types import SimpleNamespace

import pytest

import watcher
from conftest import frozen_date
from sites import Session
from db import Database
from watcher import Checker, Store

TODAY = '2026-12-10'
ADMIN = 99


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
    clock = [1_800_000_000.0]
    monkeypatch.setattr(watcher.time, 'time', lambda: clock[0])
    sent = []
    store = Store(tmp_path / 'w.json')
    db = Database(tmp_path / 'bot.db')

    def make_checker():
        return Checker(store, lambda chats, text: sent.append((list(chats), text)), 600, db, [ADMIN])

    return SimpleNamespace(site=site, store=store, db=db, checker=make_checker(), make_checker=make_checker,
                           sent=sent, clock=clock)


def texts(env, chat=None):
    return [t for chats, t in env.sent if chat is None or chat in chats]


def run(env, minutes, step=10):
    """Check every `step` minutes for `minutes` minutes (both ends included)."""
    for _ in range(minutes // step + 1):
        env.checker.check_once(force=True)
        env.clock[0] += step * 60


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
    run(env, 10)  # fails at 0 and 10 min
    env.site.error = None
    env.checker.check_once(force=True)
    assert env.sent == []
    assert env.checker.site_status('fake') == 'ok'


def test_admin_hears_first_with_the_error_text(env):
    env.store.subscribe(1, 'fake', '2026-12-11')
    env.site.error = TimeoutError('<Read timed out>')
    run(env, 20)
    assert texts(env, 1) == [], 'subscribers wait for an hour'
    admin = texts(env, ADMIN)
    assert len(admin) == 1 and 'не отвечает' in admin[0] and '&lt;Read timed out&gt;' in admin[0]
    assert env.checker.site_status('fake') == 'failing'

    env.site.error = None
    env.checker.check_once(force=True)
    assert 'снова отвечает' in texts(env, ADMIN)[-1]
    assert texts(env, 1) == [], 'they were not told about the outage, so no recovery message either'


def test_subscribers_warned_after_an_hour_once(env):
    env.store.subscribe(1, 'fake', '2026-12-11')
    env.store.subscribe(2, 'fake', '2026-12-12')
    env.site.error = TimeoutError('Read timed out')
    run(env, 120)
    for chat in (1, 2):
        user = texts(env, chat)
        assert len(user) == 1 and 'не отвечает уже час' in user[0]
    assert len(texts(env, ADMIN)) == 1

    env.site.error = None
    env.checker.check_once(force=True)
    assert 'снова работает' in texts(env, 1)[-1]


def test_long_outage_switches_to_rare_checks_and_back(env):
    env.store.subscribe(1, 'fake', '2026-12-11')
    env.site.error = TimeoutError('Read timed out')
    run(env, 6 * 60)
    assert env.checker.site_status('fake') == 'auto_off'
    assert env.checker.interval('fake') == Checker.AUTO_OFF_INTERVAL
    admin = texts(env, ADMIN)
    assert len(admin) == 2 and 'проверяю раз в 6 ч' in admin[1]
    assert len(texts(env, 1)) == 1, 'only the one-hour warning, no reminders'

    requests_before = len(env.site.requests)
    for _ in range(34):  # up to 5h50m after the last check: no fetch while auto-off
        env.clock[0] += 600
        env.checker.check_once()
    assert len(env.site.requests) == requests_before
    env.clock[0] += 3600
    env.checker.check_once()
    assert len(env.site.requests) == requests_before + 1, 'checked again after 6 h'
    assert len(texts(env, ADMIN)) == 2 and len(texts(env, 1)) == 1, 'still silent'

    env.site.error = None
    env.checker.check_now('fake')
    env.checker.check_once()
    assert env.checker.site_status('fake') == 'ok'
    assert env.checker.interval('fake') == 600
    assert 'снова отвечает' in texts(env, ADMIN)[-1] and 'ч)' in texts(env, ADMIN)[-1]
    assert 'снова работает' in texts(env, 1)[-1]


def test_failure_state_survives_restart(env):
    env.store.subscribe(1, 'fake', '2026-12-11')
    env.site.error = TimeoutError('Read timed out')
    run(env, 6 * 60)
    sent_before = len(env.sent)

    env.checker = env.make_checker()  # bot restarted
    assert env.checker.site_status('fake') == 'auto_off'
    env.checker.check_once()  # first check after the restart
    env.clock[0] += 3600
    env.checker.check_once()
    assert len(env.site.requests) == 6 * 6 + 1 + 1, 'one check right after the restart, then the 6 h interval'
    assert len(env.sent) == sent_before, 'no repeated warnings after a restart'


# --- admin switch ----------------------------------------------------------------

def test_disabled_site_is_not_fetched_and_subscribers_are_told(env):
    env.store.subscribe(1, 'fake', '2026-12-11')
    env.store.subscribe(2, 'fake', '2026-12-11', 'dune')
    assert env.checker.set_enabled('fake', False) == 2
    assert all('временно отключён' in t for t in texts(env))
    assert env.checker.site_status('fake') == 'off'
    env.checker.check_once(force=True)
    assert env.site.requests == []
    assert env.checker.set_enabled('fake', False) == 0, 'already off: nobody is told twice'


def test_enabling_resets_failures_and_checks_right_away(env):
    env.store.subscribe(1, 'fake', '2026-12-11')
    env.site.error = TimeoutError('Read timed out')
    run(env, 6 * 60)
    env.checker.set_enabled('fake', False)
    env.site.error = None
    env.sent.clear()

    env.checker.set_enabled('fake', True)
    assert 'снова включён' in texts(env, 1)[0]
    assert env.checker.site_status('fake') == 'ok'
    assert env.checker.next_check['fake'] == 0
    env.checker.check_once()
    assert texts(env, ADMIN) == [], 'manual enable is not a recovery: no ✅ for the old outage'


def test_switch_off_during_a_check_is_kept(env, monkeypatch):
    env.store.subscribe(1, 'fake', '2026-12-11')

    def fetch_while_admin_switches_off(dates):
        env.checker.set_enabled('fake', False)
        return []

    env.site.fetch = fetch_while_admin_switches_off
    monkeypatch.setattr(watcher, 'get_site', lambda name: SimpleNamespace(
        TITLE='Fake cinema', NEEDS_DATE=True, CHECK_INTERVAL=600, fetch=fetch_while_admin_switches_off))
    env.checker.check_once(force=True)
    assert env.checker.site_status('fake') == 'off'


# --- stats -----------------------------------------------------------------------

def test_checks_and_alerts_are_counted(env):
    env.store.subscribe(1, 'fake', '2026-12-11')
    env.store.subscribe(2, 'fake', '2026-12-11')
    env.site.open['2026-12-11'] = [sess('a', '2026-12-11')]
    env.checker.check_once(force=True)
    env.site.error = TimeoutError('x')
    env.checker.check_once(force=True)
    stats = env.db.stats(1)
    assert stats[('fake', 'check_ok')][0] == 1
    assert stats[('fake', 'check_fail')][0] == 1
    assert stats[('fake', 'alert')][0] == 2, 'one alert, two recipients'
