"""Site checkers.

Each module exposes `check(date: str, movie: str) -> dict[str, str]`:
returns {unique_key: human readable line} for every bookable item on `date`
(YYYY-MM-DD). An empty dict means "nothing yet". Raise on any failure.
"""
import importlib


def get_checker(name: str):
    return importlib.import_module(f'sites.{name}').check
