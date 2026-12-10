"""Smoke test against the real sites: catches layout changes.

Skipped by default. Run: LIVE=1 .venv/bin/python -m pytest tests/test_live.py -v
"""
import os
from datetime import date, timedelta

import pytest

from sites import get_site, site_names

pytestmark = pytest.mark.skipif(not os.getenv('LIVE'), reason='set LIVE=1 to hit the real sites')


@pytest.fixture(autouse=True)
def no_network():
    """Overrides the conftest fixture: this module needs the network."""


@pytest.mark.parametrize('name', site_names())
def test_site_answers_and_parses(name):
    days = [(date.today() + timedelta(days=i)).isoformat() for i in range(2)]
    sessions = get_site(name).fetch(days)  # raises on HTTP errors and layout changes
    print(f'{name}: {len(sessions)} sessions')
