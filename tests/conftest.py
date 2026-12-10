import gzip
import json
import sys
from datetime import date
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

FIXTURES = Path(__file__).resolve().parent / 'fixtures'
META = json.loads((FIXTURES / 'meta.json').read_text())


def fixture_text(name: str) -> str:
    """Saved site response (tests/record_fixtures.py re-records them)."""
    return gzip.decompress((FIXTURES / name).read_bytes()).decode()


class FakeResponse:
    def __init__(self, text: str = '', status: int = 200):
        self.text = text
        self.status_code = status

    def raise_for_status(self) -> None:
        if self.status_code >= 400:
            raise RuntimeError(f'HTTP {self.status_code}')

    def json(self):
        return json.loads(self.text)


def frozen_date(today: str) -> type:
    """A date class whose today() is fixed; patch it over `module.date`."""
    fixed = date.fromisoformat(today)

    class FrozenDate(date):
        @classmethod
        def today(cls):
            return cls(fixed.year, fixed.month, fixed.day)

    return FrozenDate


@pytest.fixture(autouse=True)
def no_network(monkeypatch):
    """Tests never touch real sites (except test_live.py, which opts out)."""
    def blocked(*args, **kwargs):
        raise AssertionError('network access in a unit test')
    monkeypatch.setattr('requests.Session.send', blocked)
