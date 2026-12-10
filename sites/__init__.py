"""Site checkers.

Each module in this package exposes:
  TITLE: str        -- human readable name shown in the bot
  NEEDS_DATE: bool  -- whether a watch is bound to a date
  fetch(dates: list[str]) -> list[Session]
      All bookable sessions for the given dates (YYYY-MM-DD, empty list when
      NEEDS_DATE is False). Called once per polling cycle for all watches of
      the site, so make as few requests as possible. Raise on any failure.
New modules are picked up automatically.
"""
import importlib
import pkgutil
from dataclasses import dataclass


@dataclass
class Session:
    key: str            # unique and stable id of the session
    date: str | None    # YYYY-MM-DD in venue local time
    title: str          # all known names of the movie/event, used by the movie filter
    movie: str          # name shown in the alert
    time: str           # HH:MM (or a range)
    place: str = ''     # cinema / branch, if the site has several
    details: str = ''   # hall, format, price, ...
    url: str = ''       # where to buy


def site_names() -> list[str]:
    return sorted(m.name for m in pkgutil.iter_modules(__path__))


def get_site(name: str):
    return importlib.import_module(f'{__name__}.{name}')
