# ticket_catcher

Telegram bot that watches ticket sites and messages you as soon as sessions for
the chosen day go on sale (premieres, skating rink slots, etc.).

## Using the bot

Everything is done from Telegram.

| Command | What it does |
|---|---|
| `/watch` | Add a watch: pick a site with a button, then send a date |
| `/watch kinopark 20.01` | Same in one line |
| `/watch kinopark 20.01 Avengers` | Only sessions whose title contains "Avengers" |
| `/list` | Current watches: last check time, sessions found, ❌ button to remove |
| `/help` | Short help |

Dates: `20.01` (nearest upcoming 20 January), `20.01.2027` or `2027-01-20`.
Without a movie name any session on that date triggers the alert.

What the bot sends to every chat in `CHAT_IDS`:

- 🎟 when sessions for a watched date appear, with time, hall, price and free seats.
  It notifies again only when new sessions show up;
- ⚠️ on the first failed check in a row, ✅ when the site responds again;
- ⌛ when the date has passed: the watch is removed automatically;
- ▶ / ⏹ when the bot starts or stops.

Several watches can run at once; they are stored in `watches.json` and survive restarts.
Other people who message the bot get "no access" and their chat id, which you can add to `CHAT_IDS`.

## Setup

1. Create a bot with [@BotFather](https://t.me/BotFather) and copy its token.
2. Find your chat id: start the bot and send it anything, it will reply with the id
   (or use @userinfobot).
3. Install and run:

```sh
python -m venv .venv && .venv/bin/pip install -r requirements.txt
cp .env.example .env   # fill TELEGRAM_TOKEN and CHAT_IDS
.venv/bin/python main.py
```

The bot has to keep running to catch tickets: use `tmux`/`screen`, a systemd
user service or a small server.

`.env` settings:

| Variable | Meaning |
|---|---|
| `TELEGRAM_TOKEN` | Bot token from BotFather |
| `CHAT_IDS` | Comma-separated chat ids that may control the bot and receive alerts |
| `CHECK_INTERVAL` | Seconds between checks, default 60 |

## Supported sites

| Name | Site | Source |
|---|---|---|
| `katok` | bilet.katok.fanzilla.app | GraphQL API |
| `kinopark` | kinopark.am | schedule embedded in the home page HTML |

## Adding a site

Create `sites/<name>.py` — it appears in `/watch` automatically:

```python
TITLE = 'My cinema'      # shown on the button
NEEDS_DATE = True        # False if the site has no dates to pick

def check(date: str | None, movie: str = '') -> dict[str, str]:
    """{unique_session_key: 'text line for the alert'} for sessions on date (YYYY-MM-DD).
    Return {} if nothing yet, raise on any error."""
```
