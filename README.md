# ticket_catcher

Telegram bot that polls a ticket site and notifies when sessions for a given day appear.

## Run

```sh
python -m venv .venv && .venv/bin/pip install -r requirements.txt
cp .env.example .env   # fill TELEGRAM_TOKEN, CHAT_IDS, SITE, DATE
.venv/bin/python main.py
```

The bot sends a message on start/stop, when new sessions show up, and on the first
error of a streak (plus when the site recovers).

## Sites

| SITE | Source |
|---|---|
| `katok` | GraphQL API of bilet.katok.fanzilla.app |
| `kinopark` | schedule embedded in the kinopark.am home page |

## Adding a site

Create `sites/<name>.py` with `check(date: str, movie: str) -> dict[str, str]`
returning `{unique_key: text line}` for bookable sessions on `date` (empty dict
if none, raise on failure), then set `SITE=<name>`.
