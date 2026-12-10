"""Site checkers.

Each module in this package exposes:
  TITLE: str        -- human readable name shown in the bot
  NEEDS_DATE: bool  -- whether the user must pick a date
  check(date: str | None, movie: str) -> dict[str, str]
      {unique_key: text line} for every bookable item on `date` (YYYY-MM-DD).
      Empty dict means "nothing yet". Raise on any failure.
New modules are picked up automatically.
"""
import importlib
import pkgutil


def site_names() -> list[str]:
    return sorted(m.name for m in pkgutil.iter_modules(__path__))


def get_site(name: str):
    return importlib.import_module(f'{__name__}.{name}')
