import json

from watcher import Store


def test_subscribe_creates_joins_and_dedupes(tmp_path):
    store = Store(tmp_path / 'w.json')
    w1, status1 = store.subscribe(1, 'kinopark', '2026-12-11', '  Dune ')
    w2, status2 = store.subscribe(2, 'kinopark', '2026-12-11', 'dune')
    w3, status3 = store.subscribe(2, 'kinopark', '2026-12-11', 'DUNE')
    assert (status1, status2, status3) == ('created', 'joined', 'already')
    assert w1 is w2 is w3
    assert w1.movie == 'dune'
    assert w1.subscribers == [1, 2]


def test_different_date_or_movie_is_a_separate_watch(tmp_path):
    store = Store(tmp_path / 'w.json')
    store.subscribe(1, 'kinopark', '2026-12-11', 'dune')
    store.subscribe(1, 'kinopark', '2026-12-12', 'dune')
    store.subscribe(1, 'kinopark', '2026-12-11', '')
    assert len(store.all()) == 3


def test_unsubscribe_drops_watch_when_nobody_left(tmp_path):
    store = Store(tmp_path / 'w.json')
    w, _ = store.subscribe(1, 'kinopark', '2026-12-11')
    store.subscribe(2, 'kinopark', '2026-12-11')
    assert store.unsubscribe(w.id, 1)
    assert store.for_chat(1) == [] and len(store.all()) == 1
    assert store.unsubscribe(w.id, 1) is None, 'already unsubscribed'
    store.unsubscribe(w.id, 2)
    assert store.all() == []


def test_unsubscribe_all(tmp_path):
    store = Store(tmp_path / 'w.json')
    store.subscribe(1, 'kinopark', '2026-12-11')
    store.subscribe(1, 'cinemastar', '2026-12-11')
    store.subscribe(2, 'cinemastar', '2026-12-11')
    assert store.unsubscribe_all(1) == 2
    assert [w.site for w in store.all()] == ['cinemastar']


def test_watches_survive_restart(tmp_path):
    path = tmp_path / 'w.json'
    w, _ = Store(path).subscribe(1, 'kinopark', '2026-12-11', 'dune')
    again = Store(path)
    assert [(x.id, x.movie, x.subscribers) for x in again.all()] == [(w.id, 'dune', [1])]


def test_old_found_format_is_reset(tmp_path):
    path = tmp_path / 'w.json'
    path.write_text(json.dumps([{'id': 'a', 'site': 'kinopark', 'date': '2026-12-11',
                                 'subscribers': [1], 'found': {'k': 'old text line'}}]))
    assert Store(path).all()[0].found == {}


def test_save_is_atomic(tmp_path, monkeypatch):
    path = tmp_path / 'w.json'
    store = Store(path)
    store.subscribe(1, 'kinopark', '2026-12-11')
    good = path.read_text()

    def crash(*args, **kwargs):
        raise OSError('disk full')
    monkeypatch.setattr('watcher.os.replace', crash)
    try:
        store.subscribe(2, 'kinopark', '2026-12-12')
    except OSError:
        pass
    assert path.read_text() == good, 'a failed write leaves the previous file intact'
    assert len(Store(path).all()) == 1
