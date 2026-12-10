# ticket_catcher

Telegram bot that watches ticket sites and messages you as soon as sessions for
the chosen day go on sale (premieres, skating rink slots, etc.).

## Using the bot

The bot works in private chats only (it leaves any group it is added to) and
answers admins (`ADMIN_IDS`) and users the admin let in. A stranger gets
**🙋 Запросить доступ**; the request reaches the admins (see "Admin panel").

`/start` opens the menu; two buttons stay at the bottom of the chat:
**➕ Подписка** and **📋 Мои подписки**. Every flow lives in one message that is
edited in place:

1. **Site** — pick a cinema.
2. **Date** — pick a day in the calendar.
3. **Movie** — buttons with the movies already in the schedule for that day
   (language versions like (RUS)/(ARM) are merged), **🎬 Любой фильм**, or
   **✏️ Написать название** for a premiere that is not on the site yet.

**📋 Мои подписки** shows each subscription with its status (on sale / waiting /
waiting for an earlier date to open / site down), ❌ to unsubscribe and
**🗑 Отписаться от всего**.

Alerts group sessions by movie and cinema; each session time is a link to buy.

| Command | What it does |
|---|---|
| `/start` | Menu |
| `/watch` | New subscription (same as the button) |
| `/watch kinopark 20.01 avengers` | Subscribe in one line, movie is optional |
| `/list` | My subscriptions |
| `/help` | How it works |

Text dates: `20.01` (nearest upcoming 20 January), `20.01.2027` or `2027-01-20`.
Without a movie name any session on that date triggers the alert. Use the English
title for the movie filter: it works on all sites (see "Supported sites").

Subscriptions are personal. If several people watch the same site + date + movie,
the bot keeps one watch with several subscribers; joining a watch whose sessions
are already on sale shows them right away. Unsubscribing removes only you; the
watch is dropped when nobody is left.

What a subscriber gets:

- 🎟 when sessions appear, with time, hall, price and free seats.
  It notifies again only when new sessions show up;
- ⚠️ when the site has not answered for an hour ("may miss tickets, check
  yourself"), ✅ when it works again. Shorter outages are not reported;
- ⏸ / ▶️ when the admin switches the site off / on;
- ⌛ when the date has passed: the watch is removed automatically.

Start and stop are only written to the console log.

Each site is fetched once per check for all its watches, on its own schedule
(`CHECK_INTERVAL` in the site module, ±10% jitter): cinemas every 10 minutes,
the skating rink every minute. A site that has failed for 6 hours is checked only
every 6 hours and goes back to normal by itself once it answers. A new watch is checked immediately. Sales are assumed to open in date order: the bot checks
dates already on sale plus the nearest future date that is not; later dates wait
(`/list` shows "жду, пока откроется продажа на …") and are checked in the same
cycle as soon as that date opens. Watches are stored in `watches.json` and survive restarts.

## Setup

1. Create a bot with [@BotFather](https://t.me/BotFather) and copy its token.
2. Find your user id, e.g. with @userinfobot.
3. Install and run:

```sh
python -m venv .venv && .venv/bin/pip install -r requirements.txt
cp .env.example .env   # fill TELEGRAM_TOKEN and ADMIN_IDS
.venv/bin/python main.py
```

The bot has to keep running to catch tickets: use `tmux`/`screen`, a systemd
user service or a small server.

`.env` settings:

| Variable | Meaning |
|---|---|
| `TELEGRAM_TOKEN` | Bot token from BotFather |
| `ADMIN_IDS` | Comma-separated Telegram user ids of the admins: always allowed, `/admin`, site failure alerts |
| `ALLOWED_USERS` | Users let in on first start; after that users are managed in `/admin` (`bot.db`) |
| `ACCESS_REQUESTS_PER_DAY` | Access requests from strangers forwarded to admins per day (5) |
| `CHECK_INTERVAL` | Default seconds between checks, for sites without their own (600) |

## Admin panel

`/admin` (or **🛠 Админка** in the menu; only admins see it):

- **🌐 Сайты**: health of every site (🟢 works · 🟡 not answering · 🔴 failing for
  6 h, checked every 6 h · ⚪ switched off), last error, check now, switch off/on.
  Switching off pauses the site's subscriptions and tells their subscribers.
- **👥 Пользователи**: requests, users, rejected, banned; each user card shows
  their subscriptions and lets you allow, reject, close access or ban.
  **➕ Добавить по id** lets someone in directly.
  A stranger can send one request; a rejected user can't ask again, but the admin
  can still let them in from the list. Banned users get no answer at all.
  Closing access or banning removes the user's subscriptions.
- **📊 Статистика**: users, subscriptions, ticket alerts and checks / errors /
  average response time per site, today and over 7 days.
- **📣 Рассылка**: a message to every user with access, with a preview first.

Admins get ⚠️ with the error text when a site has not answered for 15 minutes,
🔴 when it switches to 6-hour checks and ✅ when it recovers.

Users, site state and daily stats are stored in SQLite `bot.db` (each write is a
transaction); subscriptions stay in `watches.json` (written atomically).

## Deploy (server)

The bot runs as a systemd **user** service of a non-root user. Deploying is one
command from the laptop after `git push`:

```sh
ssh dkeye-dk ~/ticket_catcher/deploy/update.sh
```

It fast-forwards to `origin/master`, reinstalls dependencies if `requirements.txt`
changed and restarts the bot (does nothing if there are no new commits).
Auto-update is available but off: `systemctl --user enable --now ticket_catcher-update.timer`
polls GitHub every minute.

One-time setup:

```sh
# as root
apt install git python3-venv
loginctl enable-linger <user>            # user services run without a login session

# as <user>, with a read-only deploy key for the repo
git clone git@github.com:dkeye/ticket_catcher.git ~/ticket_catcher
cd ~/ticket_catcher
cp .env.example .env                     # fill TELEGRAM_TOKEN, ADMIN_IDS
deploy/install.sh
```

Useful commands:

```sh
systemctl --user status ticket_catcher            # is it running
journalctl --user -u ticket_catcher -f            # bot log
journalctl --user -u ticket_catcher-update        # deploy history
systemctl --user restart ticket_catcher           # manual restart
```

Only one instance may poll Telegram with a token: stop any local copy first.

## Supported sites

| Name | Site | Source |
|---|---|---|
| `katok` | bilet.katok.fanzilla.app | GraphQL API |
| `kinopark` | kinopark.am | schedule embedded in the home page HTML (all dates at once) |
| `cinemastar` | cinemastar.am (Dalma, Rio, Megamall) | Livewire component: one GET + one batched POST for all cinemas × dates |
| `moscowcinema` | moscowcinema.com → kinomoscow.am | home page HTML, about a week ahead |

Russian pages (`/ru`) are used where the site has them. The movie filter matches the
title on the page plus the English name or URL slug, so an English name
("avengers") works on every site; a Russian one only where the page is in Russian.

## Adding a site

Create `sites/<name>.py` — it appears in `/watch` automatically:

```python
from sites import Session

TITLE = 'My cinema'      # shown on the button
NEEDS_DATE = True        # False if the site has no dates to pick
CHECK_INTERVAL = 600     # seconds between checks (optional, default from .env)

def fetch(dates: list[str]) -> list[Session]:
    """All bookable sessions for the requested dates (YYYY-MM-DD).
    Called once per cycle for every watch of the site: make as few requests
    as possible. Return [] if nothing yet, raise on any error."""
```

`Session(key, date, title, movie, time, place, details, url)`: `key` is a stable
unique id, `title` holds every known name of the movie (used by the movie filter),
`movie`/`time`/`place`/`details` are shown in the alert, `url` is the buy link
(the session time becomes a link).

For a new site add its saved page to `tests/record_fixtures.py` and a parser test
to `tests/test_sites.py`.

## Tests

```sh
.venv/bin/pip install -r requirements-dev.txt
.venv/bin/python -m pytest                          # offline, about a second
LIVE=1 .venv/bin/python -m pytest tests/test_live.py -s   # real sites: did a layout change?
```

Parser tests run against real pages saved in `tests/fixtures/` (gzipped). When a
site changes its layout and the live test fails, fix the parser and re-record:
`.venv/bin/python tests/record_fixtures.py moscowcinema`.

Failure thresholds live in `watcher.Checker` (`ADMIN_ALERT_AFTER`,
`USER_ALERT_AFTER`, `AUTO_OFF_AFTER`, `AUTO_OFF_INTERVAL`).
