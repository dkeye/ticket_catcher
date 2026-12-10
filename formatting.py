"""Telegram HTML rendering of session lists."""
from html import escape

MESSAGE_LIMIT = 3800  # Telegram allows 4096 characters, keep a margin


def _time_order(time: str) -> tuple[int, str]:
    """Sessions after midnight (00:05) belong to the end of the cinema day."""
    hour = int(time[:2]) if time[:2].isdigit() else 0
    return (hour + 24 if hour < 5 else hour, time)


def format_sessions(header: str, sessions: list[dict], new_keys: set[str] | None = None) -> list[str]:
    """Render sessions grouped by movie and place; split into Telegram-sized messages.

    header is already HTML; sessions are Session dicts; new_keys get a 🆕 mark.
    """
    by_movie: dict[str, dict[str, list[dict]]] = {}
    for s in sorted(sessions, key=lambda s: _time_order(s['time'])):
        by_movie.setdefault(s['movie'], {}).setdefault(s['place'], []).append(s)

    lines = [header]
    for movie, places in by_movie.items():
        lines.append('')
        lines.append(f'🎬 <b>{escape(movie)}</b>')
        for place, items in places.items():
            if place:
                lines.append(f'📍 <i>{escape(place)}</i>')
            for s in items:
                time = escape(s['time'])
                if s['url']:
                    time = f'<a href="{escape(s["url"])}">{time}</a>'
                mark = '🆕 ' if new_keys and s['key'] in new_keys else ''
                details = f' · {escape(s["details"])}' if s['details'] else ''
                lines.append(f'{mark}<b>{time}</b>{details}')

    messages = []
    current = ''
    for line in lines:
        if current and len(current) + len(line) + 1 > MESSAGE_LIMIT:
            messages.append(current)
            current = ''
        current = f'{current}\n{line}' if current else line
    messages.append(current)
    return messages
