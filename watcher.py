"""Watch list (persisted to watches.json) and the background polling loop."""
import json
import threading
import time
import uuid
from dataclasses import asdict, dataclass, field
from datetime import date, datetime
from pathlib import Path
from typing import Callable

from sites import get_site

STORE_PATH = Path(__file__).with_name('watches.json')


@dataclass
class Watch:
    id: str
    site: str
    date: str | None  # YYYY-MM-DD, None for sites without dates
    movie: str = ''
    notified: list[str] = field(default_factory=list)  # keys already reported
    failing: bool = False
    last_check: str = ''
    last_found: int = 0

    def title(self) -> str:
        text = get_site(self.site).TITLE
        if self.date:
            text += f', {date.fromisoformat(self.date):%d.%m.%Y}'
        if self.movie:
            text += f', «{self.movie}»'
        return text


class Store:
    def __init__(self, path: Path = STORE_PATH):
        self.path = path
        self.lock = threading.Lock()
        self.watches: dict[str, Watch] = {}
        if path.exists():
            for raw in json.loads(path.read_text()):
                w = Watch(**raw)
                self.watches[w.id] = w

    def save(self) -> None:
        with self.lock:
            data = [asdict(w) for w in self.watches.values()]
            self.path.write_text(json.dumps(data, ensure_ascii=False, indent=2))

    def add(self, site: str, day: str | None, movie: str = '') -> Watch:
        w = Watch(id=uuid.uuid4().hex[:8], site=site, date=day, movie=movie)
        with self.lock:
            self.watches[w.id] = w
        self.save()
        return w

    def remove(self, watch_id: str) -> Watch | None:
        with self.lock:
            w = self.watches.pop(watch_id, None)
        self.save()
        return w

    def all(self) -> list[Watch]:
        with self.lock:
            return list(self.watches.values())


def check_once(store: Store, notify: Callable[[str], None]) -> None:
    for w in store.all():
        if w.date and date.fromisoformat(w.date) < date.today():
            store.remove(w.id)
            notify(f'⌛ {w.title()}: дата прошла, слежение снято')
            continue

        try:
            found = get_site(w.site).check(w.date, w.movie)
        except Exception as e:
            print(f'[{w.id}] ERROR: {e}')
            if not w.failing:
                w.failing = True
                notify(f'⚠️ {w.title()}: ошибка проверки: {str(e)[:300]}')
            store.save()
            continue

        if w.failing:
            w.failing = False
            notify(f'✅ {w.title()}: сайт снова отвечает')

        new = [k for k in found if k not in w.notified]
        if new:
            lines = [f'🎟 Билеты появились! {w.title()} ({len(found)})']
            lines += [f'- {v}' for v in found.values()]
            notify('\n'.join(lines))
        # Forget items that disappeared, so they are reported again if they come back
        w.notified = list(found)
        w.last_check = datetime.now().strftime('%d.%m %H:%M:%S')
        w.last_found = len(found)
        print(f'[{w.id}] {w.title()}: found={len(found)}')
        store.save()


def run_forever(store: Store, notify: Callable[[str], None], interval: int) -> None:
    while True:
        check_once(store, notify)
        time.sleep(interval)
