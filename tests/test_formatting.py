from formatting import MESSAGE_LIMIT, format_sessions


def session(key, time, movie='Dune', place='', url='', details=''):
    return {'key': key, 'date': '2026-12-11', 'title': movie, 'movie': movie,
            'time': time, 'place': place, 'details': details, 'url': url}


def test_after_midnight_sessions_go_last():
    text = format_sessions('H', [session('a', '00:10'), session('b', '23:00'), session('c', '10:00')])[0]
    assert text.index('10:00') < text.index('23:00') < text.index('00:10')


def test_groups_by_movie_and_place():
    text = format_sessions('H', [
        session('a', '10:00', movie='Dune', place='Dalma'),
        session('b', '11:00', movie='Dune', place='Rio'),
        session('c', '12:00', movie='Avatar'),
    ])[0]
    assert text.count('🎬') == 2
    assert '📍 <i>Dalma</i>' in text and '📍 <i>Rio</i>' in text


def test_html_is_escaped_and_time_links_to_purchase():
    text = format_sessions('H', [session('a', '10:00', movie='Tom & <Jerry>', url='https://x.am/?a=1&b=2')])[0]
    assert 'Tom &amp; &lt;Jerry&gt;' in text
    assert '<a href="https://x.am/?a=1&amp;b=2">10:00</a>' in text


def test_new_sessions_are_marked():
    text = format_sessions('H', [session('a', '10:00'), session('b', '11:00')], new_keys={'b'})[0]
    lines = text.split('\n')
    assert '🆕 <b>11:00</b>' in lines
    assert '<b>10:00</b>' in lines


def test_long_lists_are_split_under_telegram_limit():
    sessions = [session(str(i), f'{10 + i % 12}:00', movie=f'Movie {i}', details='x' * 100) for i in range(200)]
    messages = format_sessions('HEADER', sessions)
    assert len(messages) > 1
    assert messages[0].startswith('HEADER')
    assert all(len(m) <= MESSAGE_LIMIT for m in messages)
    assert sum(m.count('🎬') for m in messages) == 200
