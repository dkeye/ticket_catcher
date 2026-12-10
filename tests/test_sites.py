"""Site parsers against saved real pages (tests/fixtures)."""
import json
import re

import pytest
import requests

from conftest import META, FakeResponse, fixture_text, frozen_date
from sites import cinemastar, katok, kinopark, moscowcinema, site_names

TIME = re.compile(r'^\d{2}:\d{2}$')


def check_common(sessions, dates):
    assert sessions, 'parser found nothing in the saved page'
    keys = [s.key for s in sessions]
    assert len(keys) == len(set(keys)), 'session keys must be unique'
    for s in sessions:
        assert s.date in dates
        assert s.movie and s.title
        assert TIME.match(s.time), s.time
        assert s.url.startswith('https://')


def test_all_site_modules_follow_the_interface():
    for name in site_names():
        module = __import__(f'sites.{name}', fromlist=['fetch'])
        assert isinstance(module.TITLE, str) and module.TITLE
        assert isinstance(module.NEEDS_DATE, bool)
        assert callable(module.fetch)
        assert getattr(module, 'CHECK_INTERVAL', 60) >= 60, 'do not hammer the site'


# --- kinopark ---------------------------------------------------------------

@pytest.fixture
def kinopark_page(monkeypatch):
    page = fixture_text('kinopark.html.gz')
    monkeypatch.setattr(kinopark.requests, 'get', lambda *a, **k: FakeResponse(page))
    return page


def test_kinopark_parses_saved_page(kinopark_page):
    dates = META['kinopark']['dates']
    sessions = kinopark.fetch(dates)
    assert len(sessions) == META['kinopark']['sessions']
    check_common(sessions, dates)
    for s in sessions:
        assert s.url.startswith('https://kinopark.am/en/movie/')
        assert 'AMD' in s.details and 'мест' in s.details


def test_kinopark_returns_only_requested_dates(kinopark_page):
    one_day = META['kinopark']['dates'][1]
    sessions = kinopark.fetch([one_day])
    assert sessions
    assert {s.date for s in sessions} == {one_day}


def test_kinopark_title_has_english_and_armenian_names(kinopark_page):
    s = kinopark.fetch(META['kinopark']['dates'])[0]
    assert s.movie in s.title
    assert re.search(r'[԰-֏]', s.title), 'Armenian name is kept for the movie filter'


def test_kinopark_layout_change_raises(monkeypatch):
    monkeypatch.setattr(kinopark.requests, 'get', lambda *a, **k: FakeResponse('<html>new design</html>'))
    with pytest.raises(ValueError, match='layout changed'):
        kinopark.fetch(['2026-12-11'])


def test_kinopark_http_error_raises(monkeypatch):
    monkeypatch.setattr(kinopark.requests, 'get', lambda *a, **k: FakeResponse('', status=503))
    with pytest.raises(RuntimeError):
        kinopark.fetch(['2026-12-11'])


# --- moscowcinema -----------------------------------------------------------

@pytest.fixture
def moscow_page(monkeypatch):
    page = fixture_text('moscowcinema.html.gz')
    monkeypatch.setattr(moscowcinema.requests, 'get', lambda *a, **k: FakeResponse(page))
    # the page has dd.mm without a year: pretend it is the day the page was saved
    monkeypatch.setattr(moscowcinema, 'date', frozen_date(META['moscowcinema']['recorded_on']))
    return page


def test_moscowcinema_parses_saved_page(moscow_page):
    dates = META['moscowcinema']['dates']
    sessions = moscowcinema.fetch(dates)
    assert len(sessions) == META['moscowcinema']['sessions']
    check_common(sessions, dates)
    for s in sessions:
        assert re.fullmatch(r'https://kinomoscow\.am/ru/halls/\d+', s.url)


def test_moscowcinema_title_has_english_slug(moscow_page):
    sessions = moscowcinema.fetch(META['moscowcinema']['dates'])
    assert any(re.search(r'[a-z]{3,}', s.title) for s in sessions), 'slug makes English filters work'


def test_moscowcinema_layout_change_raises(monkeypatch):
    monkeypatch.setattr(moscowcinema.requests, 'get', lambda *a, **k: FakeResponse('<html></html>'))
    with pytest.raises(ValueError, match='layout changed'):
        moscowcinema.fetch(['2026-12-11'])


@pytest.mark.parametrize('today, day, month, expected', [
    ('2026-12-10', 11, 12, '2026-12-11'),
    ('2026-12-28', 2, 1, '2027-01-02'),   # January tab seen in late December
    ('2027-01-03', 30, 12, '2026-12-30'),  # December tab seen in early January
])
def test_moscowcinema_year_guess(monkeypatch, today, day, month, expected):
    monkeypatch.setattr(moscowcinema, 'date', frozen_date(today))
    assert moscowcinema._with_year(day, month).isoformat() == expected


# --- cinemastar -------------------------------------------------------------

@pytest.fixture
def cinemastar_site(monkeypatch):
    home = fixture_text('cinemastar.html.gz')
    update = json.loads(fixture_text('cinemastar_update.json.gz'))
    calls = []

    def fake_get(self, url, **kwargs):
        calls.append(('GET', url))
        return FakeResponse(home)

    def fake_post(self, url, **kwargs):
        calls.append(('POST', url, kwargs['json']))
        return FakeResponse(json.dumps(update))

    monkeypatch.setattr(requests.Session, 'get', fake_get)
    monkeypatch.setattr(requests.Session, 'post', fake_post)
    return update, calls


def test_cinemastar_parses_saved_responses(cinemastar_site):
    _, calls = cinemastar_site
    dates = META['cinemastar']['dates']
    sessions = cinemastar.fetch(dates)
    assert len(sessions) == META['cinemastar']['sessions']
    check_common(sessions, dates)
    assert [c[0] for c in calls] == ['GET', 'POST'], 'one GET and one batched POST per cycle'
    places = {s.place for s in sessions}
    assert len(places) > 1, 'sessions of several cinemas'
    assert not any('Синема Стар' in p for p in places)
    for s in sessions:
        assert s.url.startswith('https://pay.cinemastar.am/')
        assert s.key.startswith(s.place + ':')


def test_cinemastar_batches_every_cinema_and_date(cinemastar_site):
    update, calls = cinemastar_site
    cinemastar.fetch(META['cinemastar']['dates'])
    payload = calls[1][2]
    assert len(payload['components']) == len(update['components'])
    asked = {(c['updates']['selectedDate'], c['calls'][0]['params'][0]) for c in payload['components']}
    assert len(asked) == len(payload['components']), 'each cinema × date asked once'


def test_cinemastar_skips_answers_for_a_clamped_date(cinemastar_site):
    update, _ = cinemastar_site
    dates = META['cinemastar']['dates']
    for comp in update['components']:
        snapshot = json.loads(comp['snapshot'])
        snapshot['data']['selectedDate'] = '2099-01-01'  # server answered about another day
        comp['snapshot'] = json.dumps(snapshot)
    assert cinemastar.fetch(dates) == []


def test_cinemastar_component_count_mismatch_raises(cinemastar_site):
    update, _ = cinemastar_site
    update['components'].pop()
    with pytest.raises(ValueError, match='components'):
        cinemastar.fetch(META['cinemastar']['dates'])


def test_cinemastar_no_dates_makes_no_requests(cinemastar_site):
    _, calls = cinemastar_site
    assert cinemastar.fetch([]) == []
    assert calls == []


# --- katok (GraphQL) ----------------------------------------------------------

def katok_event(i, start, end):
    return {'id': f'e{i}', 'startTime': start, 'endTime': end}


def test_katok_paginates_and_converts_to_venue_time(monkeypatch):
    first_page = [katok_event(i, '2026-12-11T07:00:00Z', '2026-12-11T08:00:00Z') for i in range(katok.PAGE_SIZE)]
    second_page = [
        katok_event('late', '2026-12-11T21:30:00Z', '2026-12-11T22:30:00Z'),  # 00:30 Moscow, next day
        katok_event('odd', 'soon', 'later'),
    ]
    pages = [first_page, second_page]
    requests_made = []

    def fake_post(url, json, **kwargs):
        requests_made.append(json['variables']['pagination']['page'])
        result = {'total': katok.PAGE_SIZE + 2, 'list': pages[json['variables']['pagination']['page']]}
        return FakeResponse(__import__('json').dumps({'data': {'eventLocalised': {'getAvailableList': result}}}))

    monkeypatch.setattr(katok.requests, 'post', fake_post)
    sessions = katok.fetch(['2026-12-11'])

    assert requests_made == [0, 1]
    by_key = {s.key: s for s in sessions}
    assert by_key['e0'].date == '2026-12-11'
    assert by_key['e0'].time == '10:00–11:00'
    assert 'elate' not in by_key, '00:30 Moscow time belongs to 12.12, not requested'
    assert by_key['eodd'].date is None, 'unknown time format is still shown'


def test_katok_no_dates_makes_no_requests():
    assert katok.fetch([]) == []
