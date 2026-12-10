# Roadmap

Ideas for later, roughly in order. Notes are starting points, not decisions.

## 1. More sites

The `sites/` plugin interface (`TITLE`, `NEEDS_DATE`, `fetch(dates) -> list[Session]`)
already covers it: one file per site, it shows up in the bot automatically.
Keep the per-site rule: as few requests per cycle as possible, raise on layout changes.

## 2. Public bot (with abuse protection)

Today access is limited by `ALLOWED_USERS`. To open it up:

- **Limits per user**: max active subscriptions (e.g. 10), max new subscriptions per hour,
  throttle commands/button presses (e.g. 30/min), ignore over the limit.
- **Global limits**: cap on total watches; `CHECK_INTERVAL` stays global, so the load on
  ticket sites depends on the number of *distinct* (site, date) pairs, not on users:
  shared fetch + subscriber dedup already guarantee that.
- **Input safety**: movie filter length limit, dates only within the calendar range,
  site names only from the list (already so).
- **Ban list** and admin alerts on suspicious activity (see 5).
- Storage: `watches.json` → SQLite once there are many users.

## 3. Group chats for shared alerts

Scenario: friends agreed to go to the cinema → the alert goes to their group.

- Subscribers are chat ids, so a group id can be a subscriber as-is.
- **Who manages**: only the group's admins (check `get_chat_member` status) or whoever
  created the group subscription; other members see the list read-only.
- **Simple flow without group UI**: set the subscription up in private chat →
  "📣 Send alerts to a group" → pick a group via `KeyboardButtonRequestChat`
  (Telegram's native chat picker, also checks that the bot is in the group).
- In groups: commands only with `@botname`, no wizards, so the chat stays clean;
  respect privacy mode (bot sees only commands and replies to it).
- Bot removed from the group → drop the group from all subscriptions.

## 4. Feedback

`/feedback` (+ button in the menu): the next message is forwarded to the admins
with user id; admins reply by replying to it, the bot relays the answer back.

## 5. Admin panel

`ADMIN_IDS` in `.env`; `/admin` menu:

- stats: users, watches per site, last check, failing sites, messages sent;
- manage users: ban/unban, allow (while the bot is not public);
- broadcast to all users;
- site health: last error per site, alert when a site has been failing for N minutes.

## 6. Telegram Mini App

A web UI instead of inline keyboards: cinema cards, a normal date picker, movie search
with posters, subscriptions with toggles. Another frontend over `watcher.Store`:

- small HTTP API next to the bot (sites, movies on a date, my subscriptions, subscribe/unsubscribe);
- validate Telegram `initData` on every request;
- needs public HTTPS hosting (the bot itself can stay on long polling).

## 7. Instant deploy

Now the server polls GitHub every minute (`deploy/update.sh` via a systemd timer).
For deploy right after `git push`: a GitHub Actions workflow that SSHes to the
server with a key restricted in `authorized_keys` to `command="…/deploy/update.sh"`
(the key can do nothing but run the update).
