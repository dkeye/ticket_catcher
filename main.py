"""Telegram bot: subscribe to ticket watches, get notified when sessions appear.

Works in private chats only; access is limited to ALLOWED_USERS.
"""
import calendar
import threading
from datetime import date, datetime

import telebot
from telebot import types

from config import ALLOWED_USERS, CHECK_INTERVAL, TOKEN
from sites import get_site, site_names
from watcher import Checker, Store

HELP = (
    'Я слежу за сайтами продажи билетов и пишу, когда появляются сеансы.\n\n'
    '/watch — подписаться: выбрать сайт и дату в календаре\n'
    '/watch kinopark 20.01 [фильм] — то же одной строкой\n'
    '/list — мои подписки, отписаться\n'
    '/help — эта справка\n\n'
    'Дата текстом: 20.01, 20.01.2027 или 2027-01-20. '
    'Фильм — необязательная часть названия (лучше по-английски, например avengers: '
    'так он находится на всех сайтах). Без него ловлю любой сеанс на дату.'
)
MONTHS = ['', 'Январь', 'Февраль', 'Март', 'Апрель', 'Май', 'Июнь',
          'Июль', 'Август', 'Сентябрь', 'Октябрь', 'Ноябрь', 'Декабрь']
MAX_MONTHS_AHEAD = 12

bot = telebot.TeleBot(TOKEN)
store = Store()


# ---- helpers ----

def send(chat_ids: list[int], text: str) -> None:
    for chat_id in chat_ids:
        try:
            bot.send_message(chat_id, text)
        except Exception as e:
            print(f'telegram error for {chat_id}: {e}')


checker = Checker(store, send, CHECK_INTERVAL)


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


def subscribe(chat_id: int, site: str, day: date | None, movie: str = '') -> None:
    if day and day < date.today():
        bot.send_message(chat_id, 'Эта дата уже прошла.')
        return
    w, status = store.subscribe(chat_id, site, day.isoformat() if day else None, movie)
    if status == 'already':
        bot.send_message(chat_id, f'Ты уже подписан: {w.title()}')
        return
    bot.send_message(chat_id, f'👀 Слежу: {w.title()}')
    if status == 'created':
        checker.wake.set()  # check right away
    elif w.found:  # joined an existing watch: show what is already on sale
        lines = [f'🎟 Уже в продаже: {w.title()} ({len(w.found)})']
        lines += [f'- {t}' for t in w.found.values()]
        bot.send_message(chat_id, '\n'.join(lines))


def calendar_keyboard(site: str, year: int, month: int) -> types.InlineKeyboardMarkup:
    today = date.today()
    kb = types.InlineKeyboardMarkup(row_width=7)
    noop = 'noop'

    first = (today.year, today.month)
    last_index = today.year * 12 + today.month - 1 + MAX_MONTHS_AHEAD
    last = (last_index // 12, last_index % 12 + 1)
    prev_month = (year - 1, 12) if month == 1 else (year, month - 1)
    next_month = (year + 1, 1) if month == 12 else (year, month + 1)

    def nav(target: tuple[int, int], label: str, enabled: bool) -> types.InlineKeyboardButton:
        data = f'cal:{site}:{target[0]}-{target[1]:02d}' if enabled else noop
        return types.InlineKeyboardButton(label if enabled else ' ', callback_data=data)

    kb.row(
        nav(prev_month, '◀', (year, month) > first),
        types.InlineKeyboardButton(f'{MONTHS[month]} {year}', callback_data=noop),
        nav(next_month, '▶', (year, month) < last),
    )
    kb.row(*[types.InlineKeyboardButton(d, callback_data=noop) for d in ['Пн', 'Вт', 'Ср', 'Чт', 'Пт', 'Сб', 'Вс']])
    for week in calendar.monthcalendar(year, month):
        buttons = []
        for day in week:
            if day == 0:
                buttons.append(types.InlineKeyboardButton(' ', callback_data=noop))
                continue
            d = date(year, month, day)
            if d < today:
                buttons.append(types.InlineKeyboardButton('·', callback_data=noop))
            else:
                buttons.append(types.InlineKeyboardButton(str(day), callback_data=f'day:{site}:{d.isoformat()}'))
        kb.row(*buttons)
    return kb


# ---- group chats: leave right away ----

@bot.my_chat_member_handler()
def on_membership(update: types.ChatMemberUpdated) -> None:
    if update.chat.type != 'private' and update.new_chat_member.status in ('member', 'administrator'):
        bot.leave_chat(update.chat.id)


# ---- commands ----

@bot.message_handler(commands=['start', 'help'])
def cmd_help(message: types.Message) -> None:
    if allowed(message.chat, message.from_user):
        bot.send_message(message.chat.id, HELP)


@bot.message_handler(commands=['watch'])
def cmd_watch(message: types.Message) -> None:
    if not allowed(message.chat, message.from_user):
        return
    args = message.text.split(maxsplit=3)[1:]

    if not args:  # interactive: pick a site
        kb = types.InlineKeyboardMarkup()
        for name in site_names():
            kb.add(types.InlineKeyboardButton(get_site(name).TITLE, callback_data=f'site:{name}'))
        bot.send_message(message.chat.id, 'Какой сайт?', reply_markup=kb)
        return

    site = args[0].lower()
    if site not in site_names():
        bot.send_message(message.chat.id, f'Не знаю сайт {site}. Есть: {", ".join(site_names())}')
        return
    if not get_site(site).NEEDS_DATE:
        subscribe(message.chat.id, site, None, ' '.join(args[1:]))
        return
    day = parse_date(args[1]) if len(args) > 1 else None
    if not day:
        bot.send_message(message.chat.id, 'Нужна дата: /watch kinopark 20.01 [фильм]')
        return
    subscribe(message.chat.id, site, day, args[2] if len(args) > 2 else '')


@bot.message_handler(commands=['list', 'stop'])
def cmd_list(message: types.Message) -> None:
    if not allowed(message.chat, message.from_user):
        return
    watches = store.for_chat(message.chat.id)
    if not watches:
        bot.send_message(message.chat.id, 'Подписок нет. Добавить: /watch')
        return
    kb = types.InlineKeyboardMarkup()
    lines = []
    for i, w in enumerate(watches, 1):
        if w.site in checker.failing_sites:
            status = '⚠️ сайт не отвечает'
        elif w.blocked_by:
            status = f'жду, пока откроется продажа на {date.fromisoformat(w.blocked_by):%d.%m}'
        elif w.last_check:
            status = f'найдено {len(w.found)}, проверено {w.last_check}'
        else:
            status = 'ещё не проверялось'
        others = len(w.subscribers) - 1
        lines.append(f'{i}. {w.title()} — {status}' + (f' (ещё подписчиков: {others})' if others else ''))
        kb.add(types.InlineKeyboardButton(f'❌ Отписаться {i}', callback_data=f'del:{w.id}'))
    bot.send_message(message.chat.id, '\n'.join(lines), reply_markup=kb)


# ---- inline buttons ----

@bot.callback_query_handler(func=lambda c: True)
def on_button(call: types.CallbackQuery) -> None:
    chat_id = call.message.chat.id
    if call.data == 'noop' or not allowed(call.message.chat, call.from_user):
        bot.answer_callback_query(call.id)
        return
    kind, _, rest = call.data.partition(':')

    if kind == 'site':
        bot.answer_callback_query(call.id)
        site = rest
        if not get_site(site).NEEDS_DATE:
            bot.edit_message_text(f'Сайт: {get_site(site).TITLE}', chat_id, call.message.message_id)
            subscribe(chat_id, site, None)
            return
        today = date.today()
        bot.edit_message_text(f'{get_site(site).TITLE}: выбери дату', chat_id, call.message.message_id,
                              reply_markup=calendar_keyboard(site, today.year, today.month))

    elif kind == 'cal':
        bot.answer_callback_query(call.id)
        site, _, ym = rest.partition(':')
        year, month = map(int, ym.split('-'))
        bot.edit_message_reply_markup(chat_id, call.message.message_id,
                                      reply_markup=calendar_keyboard(site, year, month))

    elif kind == 'day':
        bot.answer_callback_query(call.id)
        site, _, iso = rest.partition(':')
        day = date.fromisoformat(iso)
        bot.edit_message_text(f'{get_site(site).TITLE}: {day:%d.%m.%Y}', chat_id, call.message.message_id)
        subscribe(chat_id, site, day)

    elif kind == 'del':
        w = store.unsubscribe(rest, chat_id)
        bot.answer_callback_query(call.id, 'Отписан' if w else 'Уже отписан')
        if w:
            bot.send_message(chat_id, f'🛑 Отписал: {w.title()}')


if __name__ == '__main__':
    bot.set_my_commands([
        types.BotCommand('watch', 'Подписаться на слежение'),
        types.BotCommand('list', 'Мои подписки'),
        types.BotCommand('help', 'Справка'),
    ])
    threading.Thread(target=checker.run_forever, daemon=True).start()
    for user_id in ALLOWED_USERS:
        titles = ', '.join(w.title() for w in store.for_chat(user_id)) or 'подписок нет, добавь через /watch'
        send([user_id], f'▶ Бот запущен. Твои подписки: {titles}')
    try:
        bot.infinity_polling()
    finally:
        send(ALLOWED_USERS, '⏹ Бот выключен')
