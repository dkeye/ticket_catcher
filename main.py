"""Telegram bot: subscribe to ticket watches, get notified when sessions appear.

Works in private chats only; access is limited to ALLOWED_USERS.
UI: one message per flow, edited in place (menu -> site -> date -> movie -> done).
"""
import calendar
import re
import threading
from datetime import date, datetime
from html import escape

import telebot
from telebot import apihelper, types

from config import ALLOWED_USERS, CHECK_INTERVAL, TOKEN
from formatting import format_sessions
from sites import get_site, site_names
from watcher import WEEKDAYS, Checker, Store

HELP = (
    '<b>Как это работает</b>\n\n'
    'Выбираешь кинотеатр, дату и фильм — я проверяю сайт раз в 10 минут (каток — раз в минуту) '
    'и пишу, как только появятся сеансы. Время сеанса в сообщении — ссылка на покупку.\n\n'
    'Фильма ещё нет в расписании (премьера)? На шаге «Фильм» нажми «✏️ Написать название» '
    'и введи часть названия, лучше по-английски (avengers) — так он находится на всех сайтах.\n\n'
    '<b>Команды</b>\n'
    '/start — меню\n'
    '/watch — новая подписка\n'
    '/watch kinopark 20.01 avengers — то же одной строкой\n'
    '/list — мои подписки'
)
MONTHS = ['', 'Январь', 'Февраль', 'Март', 'Апрель', 'Май', 'Июнь',
          'Июль', 'Август', 'Сентябрь', 'Октябрь', 'Ноябрь', 'Декабрь']
MAX_MONTHS_AHEAD = 12
MAX_MOVIE_BUTTONS = 12
BTN_NEW = '➕ Подписка'
BTN_LIST = '📋 Мои подписки'

apihelper.ENABLE_MIDDLEWARE = True
bot = telebot.TeleBot(TOKEN)
store = Store()
# chat_id -> movies offered on the movie step (callback data carries only an index)
movie_choices: dict[int, list[str]] = {}


# ---- helpers ----

def send(chat_ids: list[int], text: str, kb=None) -> None:
    for chat_id in chat_ids:
        try:
            bot.send_message(chat_id, text, parse_mode='HTML', reply_markup=kb,
                             link_preview_options=types.LinkPreviewOptions(is_disabled=True))
        except Exception as e:
            print(f'telegram error for {chat_id}: {e}', flush=True)


checker = Checker(store, send, CHECK_INTERVAL)


def show(chat_id: int, text: str, kb: types.InlineKeyboardMarkup | None, message_id: int | None = None) -> None:
    """Edit the flow message in place, or send a new one."""
    if message_id:
        try:
            bot.edit_message_text(text, chat_id, message_id, parse_mode='HTML', reply_markup=kb,
                                  link_preview_options=types.LinkPreviewOptions(is_disabled=True))
            return
        except apihelper.ApiTelegramException as e:
            if 'message is not modified' in str(e):
                return
            print(f'edit failed, sending new message: {e}', flush=True)
    send([chat_id], text, kb)


def button(text: str, data: str) -> types.InlineKeyboardButton:
    return types.InlineKeyboardButton(text, callback_data=data)


def allowed(chat: types.Chat, user: types.User) -> bool:
    if chat.type != 'private':  # group chats are not supported for now
        try:
            bot.leave_chat(chat.id)
        except Exception:
            pass
        return False
    if user.id in ALLOWED_USERS:
        return True
    bot.send_message(chat.id, f'Нет доступа. Твой id: {user.id}')
    return False


def parse_date(text: str) -> date | None:
    text = text.strip()
    today = date.today()
    if text.count('.') == 1:  # 20.01 -> nearest upcoming 20.01
        try:
            d = datetime.strptime(f'{text}.{today.year}', '%d.%m.%Y').date()
        except ValueError:
            return None
        return d if d >= today else d.replace(year=today.year + 1)
    for fmt in ('%d.%m.%Y', '%Y-%m-%d'):
        try:
            return datetime.strptime(text, fmt).date()
        except ValueError:
            continue
    return None


def day_label(iso: str) -> str:
    d = date.fromisoformat(iso)
    return f'{WEEKDAYS[d.weekday()]} {d:%d.%m}'


def clean_movie(name: str) -> str:
    """'Дюна: Часть третья (RUS)' -> 'Дюна: Часть третья' (any language version)."""
    return re.sub(r'\s*\([A-Za-z]{2,4}\)\s*$', '', name).strip()


# ---- screens ----

def screen_menu(chat_id: int, message_id: int | None = None) -> None:
    count = len(store.for_chat(chat_id))
    kb = types.InlineKeyboardMarkup()
    kb.row(button('➕ Новая подписка', 'new'))
    kb.row(button(f'📋 Мои подписки ({count})', 'list'), button('❓ Как это работает', 'help'))
    show(chat_id, '🎟 <b>Ловлю билеты</b>\nНапишу, как только на выбранную дату появятся сеансы.', kb, message_id)


def screen_sites(chat_id: int, message_id: int | None = None) -> None:
    kb = types.InlineKeyboardMarkup()
    names = site_names()
    for i in range(0, len(names), 2):
        kb.row(*[button(get_site(n).TITLE, f'site:{n}') for n in names[i:i + 2]])
    kb.row(button('✖ Отмена', 'menu'))
    show(chat_id, '<b>Новая подписка</b> · шаг 1 из 3\nГде ловим?', kb, message_id)


def screen_calendar(chat_id: int, site: str, year: int, month: int, message_id: int | None = None) -> None:
    today = date.today()
    kb = types.InlineKeyboardMarkup(row_width=7)
    first = (today.year, today.month)
    last_index = today.year * 12 + today.month - 1 + MAX_MONTHS_AHEAD
    last = (last_index // 12, last_index % 12 + 1)
    prev_month = (year - 1, 12) if month == 1 else (year, month - 1)
    next_month = (year + 1, 1) if month == 12 else (year, month + 1)

    def nav(target: tuple[int, int], label: str, enabled: bool) -> types.InlineKeyboardButton:
        if not enabled:
            return button(' ', 'noop')
        return button(label, f'cal:{site}:{target[0]}-{target[1]:02d}')

    kb.row(nav(prev_month, '◀', (year, month) > first),
           button(f'{MONTHS[month]} {year}', 'noop'),
           nav(next_month, '▶', (year, month) < last))
    kb.row(*[button(d, 'noop') for d in ['Пн', 'Вт', 'Ср', 'Чт', 'Пт', 'Сб', 'Вс']])
    for week in calendar.monthcalendar(year, month):
        row = []
        for day in week:
            if day == 0:
                row.append(button(' ', 'noop'))
                continue
            d = date(year, month, day)
            if d < today:
                row.append(button('·', 'noop'))
            elif d == today:
                row.append(button(f'•{day}•', f'day:{site}:{d.isoformat()}'))
            else:
                row.append(button(str(day), f'day:{site}:{d.isoformat()}'))
        kb.row(*row)
    kb.row(button('◀ Назад', 'new'), button('✖ Отмена', 'menu'))
    show(chat_id, f'<b>Новая подписка</b> · шаг 2 из 3\n{escape(get_site(site).TITLE)}: на какую дату?',
         kb, message_id)


def screen_movies(chat_id: int, site: str, iso: str | None, message_id: int | None = None) -> None:
    title = escape(get_site(site).TITLE) + (f', {day_label(iso)}' if iso else '')
    show(chat_id, f'<b>Новая подписка</b> · шаг 3 из 3\n{title}\n\n⏳ Смотрю расписание…', None, message_id)

    counts: dict[str, int] = {}
    failed = False
    try:
        for s in get_site(site).fetch([iso] if iso else []):
            if s.date is None or s.date == iso:
                name = clean_movie(s.movie)
                counts[name] = counts.get(name, 0) + 1
    except Exception as e:
        print(f'movie list for {site} {iso} failed: {e}', flush=True)
        failed = True
    movies = sorted(counts, key=lambda m: (-counts[m], m))[:MAX_MOVIE_BUTTONS]
    movie_choices[chat_id] = movies

    key = f'{site}:{iso or "-"}'
    kb = types.InlineKeyboardMarkup()
    for i, m in enumerate(movies):
        kb.row(button(f'{m} · {counts[m]}', f'mv:{key}:{i}'))
    kb.row(button('🎬 Любой фильм', f'any:{key}'), button('✏️ Написать название', f'txt:{key}'))
    back = f'site:{site}' if iso else 'new'
    kb.row(button('◀ Назад', back), button('✖ Отмена', 'menu'))

    if failed:
        hint = ('⚠️ Не удалось загрузить расписание: сайт не ответил. Можно вернуться и попробовать ещё раз, '
                'или ловить любой сеанс / написать название фильма.')
    elif movies:
        hint = 'Какой фильм ловим? Ниже то, что уже есть в расписании (число — сеансы).'
    else:
        hint = ('Расписания на эту дату ещё нет. Ловить любой сеанс, '
                'или напиши название фильма (премьеры, которых пока нет на сайте).')
    show(chat_id, f'<b>Новая подписка</b> · шаг 3 из 3\n{title}\n\n{hint}', kb, message_id)


def screen_list(chat_id: int, message_id: int | None = None) -> None:
    watches = store.for_chat(chat_id)
    kb = types.InlineKeyboardMarkup()
    if not watches:
        kb.row(button('➕ Новая подписка', 'new'), button('◀ Меню', 'menu'))
        show(chat_id, '📋 <b>Мои подписки</b>\n\nПока пусто.', kb, message_id)
        return

    items = []
    for w in watches:
        if w.site in checker.failing_sites:
            status = '⚠️ сайт не отвечает'
        elif w.blocked_by:
            status = f'⏸ жду продажу на {day_label(w.blocked_by)}'
        elif not w.last_check:
            status = '⏳ ещё не проверялось'
        elif w.found:
            status = f'🎟 в продаже: {len(w.found)} сеанс(ов)'
        else:
            status = '👀 сеансов пока нет'
        items.append(f'<b>{escape(w.short_title())}</b>\n{status}'
                     + (f' · проверено {w.last_check.split(" ")[1]}' if w.last_check else ''))
        kb.row(button(f'❌ {w.short_title()}', f'del:{w.id}'))
    if len(watches) > 1:
        kb.row(button('🗑 Отписаться от всего', 'delall'))
    kb.row(button('➕ Новая подписка', 'new'), button('◀ Меню', 'menu'))
    show(chat_id, '📋 <b>Мои подписки</b>\n\n' + '\n\n'.join(items), kb, message_id)


def subscribe(chat_id: int, site: str, day: date | None, movie: str = '', message_id: int | None = None) -> None:
    if day and day < date.today():
        show(chat_id, 'Эта дата уже прошла.', None, message_id)
        return
    w, status = store.subscribe(chat_id, site, day.isoformat() if day else None, movie)
    kb = types.InlineKeyboardMarkup()
    kb.row(button('➕ Ещё подписка', 'new'), button('📋 Мои подписки', 'list'))
    if status == 'already':
        show(chat_id, f'Ты уже подписан:\n<b>{escape(w.short_title())}</b>', kb, message_id)
        return
    show(chat_id, f'✅ <b>Подписка оформлена</b>\n{escape(w.title())}\n\n'
                  'Напишу, как только появятся сеансы.', kb, message_id)
    if status == 'created':
        checker.check_now(site)  # check right away; it reports what is already on sale
    elif w.found:  # joined an existing watch: show what is already on sale
        header = f'🎟 <b>Уже в продаже</b>\n{escape(w.title())} · сеансов: {len(w.found)}'
        for text in format_sessions(header, list(w.found.values())):
            send([chat_id], text)


def on_movie_text(message: types.Message, site: str, iso: str | None, flow_message_id: int, prompt_id: int) -> None:
    try:
        bot.delete_message(message.chat.id, prompt_id)
    except Exception:
        pass
    text = (message.text or '').strip()
    if not text or text.startswith('/') or text in (BTN_NEW, BTN_LIST):
        bot.process_new_messages([message])  # user went elsewhere
        return
    try:
        bot.delete_message(message.chat.id, message.message_id)  # keep the chat clean
    except Exception:
        pass
    subscribe(message.chat.id, site, date.fromisoformat(iso) if iso else None, text, flow_message_id)


# ---- log every incoming command / button ----

@bot.middleware_handler(update_types=['message', 'callback_query'])
def log_update(bot_instance, update) -> None:
    now = datetime.now().strftime('%H:%M:%S')
    if isinstance(update, types.CallbackQuery):
        print(f'{now} [tg] {update.from_user.id} button {update.data}', flush=True)
    else:
        print(f'{now} [tg] {update.from_user.id} ({update.chat.type}) {update.text!r}', flush=True)


# ---- group chats: leave right away ----

@bot.my_chat_member_handler()
def on_membership(update: types.ChatMemberUpdated) -> None:
    if update.chat.type != 'private' and update.new_chat_member.status in ('member', 'administrator'):
        bot.leave_chat(update.chat.id)


# ---- commands and reply-keyboard buttons ----

@bot.message_handler(commands=['start'])
def cmd_start(message: types.Message) -> None:
    if not allowed(message.chat, message.from_user):
        return
    reply_kb = types.ReplyKeyboardMarkup(resize_keyboard=True, is_persistent=True)
    reply_kb.row(BTN_NEW, BTN_LIST)
    bot.send_message(message.chat.id, 'Привет! Кнопки внизу всегда под рукой.', reply_markup=reply_kb)
    screen_menu(message.chat.id)


@bot.message_handler(commands=['help'])
def cmd_help(message: types.Message) -> None:
    if allowed(message.chat, message.from_user):
        kb = types.InlineKeyboardMarkup()
        kb.row(button('◀ Меню', 'menu'))
        show(message.chat.id, HELP, kb)


@bot.message_handler(func=lambda m: m.text == BTN_NEW)
@bot.message_handler(commands=['watch'])
def cmd_watch(message: types.Message) -> None:
    if not allowed(message.chat, message.from_user):
        return
    args = message.text.split(maxsplit=3)[1:] if message.text.startswith('/') else []
    if not args:
        screen_sites(message.chat.id)
        return

    site = args[0].lower()
    if site not in site_names():
        send([message.chat.id], f'Не знаю сайт <b>{escape(site)}</b>. Есть: {", ".join(site_names())}')
        return
    if not get_site(site).NEEDS_DATE:
        subscribe(message.chat.id, site, None, ' '.join(args[1:]))
        return
    day = parse_date(args[1]) if len(args) > 1 else None
    if not day:
        send([message.chat.id], 'Не понял дату. Пример: <code>/watch kinopark 20.01 avengers</code>')
        return
    subscribe(message.chat.id, site, day, args[2] if len(args) > 2 else '')


@bot.message_handler(func=lambda m: m.text == BTN_LIST)
@bot.message_handler(commands=['list', 'stop'])
def cmd_list(message: types.Message) -> None:
    if allowed(message.chat, message.from_user):
        screen_list(message.chat.id)


# ---- inline buttons ----

@bot.callback_query_handler(func=lambda c: True)
def on_button(call: types.CallbackQuery) -> None:
    chat_id = call.message.chat.id
    mid = call.message.message_id
    if call.data == 'noop' or not allowed(call.message.chat, call.from_user):
        bot.answer_callback_query(call.id)
        return
    kind, _, rest = call.data.partition(':')
    toast = None

    if kind == 'menu':
        bot.clear_step_handler_by_chat_id(chat_id)
        screen_menu(chat_id, mid)
    elif kind == 'help':
        kb = types.InlineKeyboardMarkup()
        kb.row(button('◀ Меню', 'menu'))
        show(chat_id, HELP, kb, mid)
    elif kind == 'new':
        bot.clear_step_handler_by_chat_id(chat_id)
        screen_sites(chat_id, mid)
    elif kind == 'site':
        bot.clear_step_handler_by_chat_id(chat_id)
        if get_site(rest).NEEDS_DATE:
            today = date.today()
            screen_calendar(chat_id, rest, today.year, today.month, mid)
        else:
            bot.answer_callback_query(call.id)
            screen_movies(chat_id, rest, None, mid)
            return
    elif kind == 'cal':
        site, _, ym = rest.partition(':')
        year, month = map(int, ym.split('-'))
        screen_calendar(chat_id, site, year, month, mid)
    elif kind == 'day':
        site, _, iso = rest.partition(':')
        bot.answer_callback_query(call.id)
        screen_movies(chat_id, site, iso, mid)
        return
    elif kind in ('mv', 'any', 'txt'):
        parts = rest.split(':')
        site, iso = parts[0], (None if parts[1] == '-' else parts[1])
        day = date.fromisoformat(iso) if iso else None
        if kind == 'any':
            subscribe(chat_id, site, day, '', mid)
        elif kind == 'mv':
            movies = movie_choices.get(chat_id, [])
            index = int(parts[2])
            if index >= len(movies):
                toast = 'Список устарел, выбери ещё раз'
                screen_movies(chat_id, site, iso, mid)
            else:
                subscribe(chat_id, site, day, clean_movie(movies[index]).lower(), mid)
        else:
            kb = types.InlineKeyboardMarkup()
            kb.row(button('◀ Назад', f'day:{site}:{iso}' if iso else f'site:{site}'), button('✖ Отмена', 'menu'))
            show(chat_id, '<b>Новая подписка</b> · шаг 3 из 3\n'
                          f'{escape(get_site(site).TITLE)}' + (f', {day_label(iso)}' if iso else '') +
                          '\n\n✏️ Напиши в чат часть названия фильма.\n'
                          'Лучше по-английски — <code>avengers</code> — так он находится на всех сайтах.',
                 kb, mid)
            prompt = bot.send_message(chat_id, 'Название фильма:', reply_markup=types.ForceReply(
                input_field_placeholder='например, avengers'))
            bot.register_next_step_handler(prompt, on_movie_text, site, iso, mid, prompt.message_id)
    elif kind == 'list':
        screen_list(chat_id, mid)
    elif kind == 'del':
        w = store.unsubscribe(rest, chat_id)
        toast = f'Отписал: {w.short_title()}' if w else 'Уже отписан'
        screen_list(chat_id, mid)
    elif kind == 'delall':
        if rest == 'yes':
            count = store.unsubscribe_all(chat_id)
            toast = f'Отписал от всех ({count})'
            screen_list(chat_id, mid)
        else:
            kb = types.InlineKeyboardMarkup()
            kb.row(button('🗑 Да, от всех', 'delall:yes'), button('Отмена', 'list'))
            show(chat_id, f'Отписаться от всех подписок ({len(store.for_chat(chat_id))})?', kb, mid)

    bot.answer_callback_query(call.id, toast)


if __name__ == '__main__':
    bot.set_my_commands([
        types.BotCommand('start', 'Меню'),
        types.BotCommand('watch', 'Новая подписка'),
        types.BotCommand('list', 'Мои подписки'),
        types.BotCommand('help', 'Как это работает'),
    ])
    threading.Thread(target=checker.run_forever, daemon=True).start()
    print(f'{datetime.now():%H:%M:%S} bot started: {len(store.all())} watches, users {ALLOWED_USERS}', flush=True)
    try:
        bot.infinity_polling()
    finally:
        print(f'{datetime.now():%H:%M:%S} bot stopped', flush=True)
