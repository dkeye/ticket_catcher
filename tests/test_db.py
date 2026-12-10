import db as db_module
from conftest import frozen_date
from db import Database, SiteState


def test_access_request_flow(tmp_path):
    db = Database(tmp_path / 'bot.db')
    assert db.request_access(1, 'Anna', 'anna', daily_limit=5) == 'sent'
    assert db.get_user(1).status == 'pending'
    assert db.request_access(1, 'Anna', 'anna', daily_limit=5) == 'already', 'no second notification'
    db.set_user(1, 'rejected')
    assert db.request_access(1, 'Anna', 'anna', daily_limit=5) == 'denied', 'rejected cannot ask again'
    db.set_user(1, 'allowed')
    assert db.get_user(1).status == 'allowed', 'the admin can still let a rejected user in'


def test_access_requests_are_limited_per_day(tmp_path):
    db = Database(tmp_path / 'bot.db')
    results = [db.request_access(i, f'u{i}', '', daily_limit=3) for i in range(5)]
    assert results == ['sent', 'sent', 'sent', 'limit', 'limit']
    assert db.get_user(4) is None, 'over the limit nothing is stored'


def test_set_user_keeps_known_name(tmp_path):
    db = Database(tmp_path / 'bot.db')
    db.request_access(1, 'Anna', 'anna', daily_limit=5)
    db.set_user(1, 'allowed')
    user = db.get_user(1)
    assert (user.name, user.username, user.status) == ('Anna', 'anna', 'allowed')
    assert [u.id for u in db.users('allowed')] == [1]


def test_unknown_site_is_enabled_and_healthy(tmp_path):
    db = Database(tmp_path / 'bot.db')
    assert db.site('kinopark') == SiteState(name='kinopark')
    db.save_site(SiteState(name='kinopark', enabled=False, fail_count=3, last_error='boom'))
    state = Database(tmp_path / 'bot.db').site('kinopark')  # reopened: persisted
    assert (state.enabled, state.fail_count, state.last_error) == (False, 3, 'boom')


def test_stats_sum_over_days(tmp_path, monkeypatch):
    db = Database(tmp_path / 'bot.db')
    monkeypatch.setattr(db_module, 'date', frozen_date('2026-12-01'))
    db.add_stat('check_ok', 'kinopark', 2.0)
    monkeypatch.setattr(db_module, 'date', frozen_date('2026-12-09'))
    db.add_stat('check_ok', 'kinopark', 1.0)
    monkeypatch.setattr(db_module, 'date', frozen_date('2026-12-10'))
    db.add_stat('check_ok', 'kinopark', 0.5)
    db.add_stat('alert', 'kinopark', count=3)
    assert db.stats(1)[('kinopark', 'check_ok')] == (1, 0.5)
    assert db.stats(7)[('kinopark', 'check_ok')] == (2, 1.5), '01.12 is older than 7 days'
    assert db.stats(7)[('kinopark', 'alert')] == (3, 0)
