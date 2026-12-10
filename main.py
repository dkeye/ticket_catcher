"""Telegram bot: manage watches with commands, get notified when tickets appear."""
import threading
from datetime import date, datetime

import telebot
from telebot import types

from config import CHAT_IDS, CHECK_INTERVAL, TOKEN
from sites import get_site, site_names
from watcher import Store, run_forever

HELP = (
    'Я слежу за сайтами продажи билетов и пишу, когда появляются сеансы.\n\n'
    '/watch — добавить слежение (выбрать сайт и дату)\n'
    '/watch kinopark 20.01 [фильм] — то же одной строкой\n'
    '/list — текущие слежения, снять ненужные\n'
    '/help — эта справка\n\n'
    'Дата: 20.01, 20.01.2027 или 2027-01-20. '
    'Фильм — необязательная часть названия, без него ловлю любой сеанс на дату.'
)

bot = telebot.TeleBot(TOKEN)
store = Store()
allowed = set(CHAT_IDS)


# ---- helpers ----

def notify(text: str) -> None:
    for chat_id in CHAT_IDS:
        try:
            bot.send_message(chat_id, text)
        except Exception as e:
            print(f'telegram error for {chat_id}: {e}')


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


def create_watch(chat_id: int, site: str, day: date | None, movie: str = '') -> None:
    if day and day < date.today():
        bot.send_message(chat_id, 'Эта дата уже прошла.')
        return
    w = store.add(site, day.isoformat() if day else None, movie)
    notify(f'👀 Слежу: {w.title()}')


def is_allowed(message: types.Message) -> bool:
    if str(message.chat.id) in allowed:
        return True
    bot.send_message(message.chat.id, f'Нет доступа. Твой chat id: {message.chat.id}')
    return False


# ---- commands ----

@bot.message_handler(commands=['start', 'help'])
def cmd_help(message: types.Message) -> None:
    if is_allowed(message):
        bot.send_message(message.chat.id, HELP)


@bot.message_handler(commands=['watch'])
def cmd_watch(message: types.Message) -> None:
    if not is_allowed(message):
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
    day = None
    movie = ''
    if get_site(site).NEEDS_DATE:
        day = parse_date(args[1]) if len(args) > 1 else None
        if not day:
            bot.send_message(message.chat.id, 'Нужна дата: /watch kinopark 20.01 [фильм]')
            return
        movie = args[2] if len(args) > 2 else ''
    else:
        movie = ' '.join(args[1:])
    create_watch(message.chat.id, site, day, movie)


@bot.callback_query_handler(func=lambda c: c.data.startswith('site:'))
def on_site(call: types.CallbackQuery) -> None:
    bot.answer_callback_query(call.id)
    site = call.data.split(':', 1)[1]
    chat_id = call.message.chat.id
    bot.edit_message_text(f'Сайт: {get_site(site).TITLE}', chat_id, call.message.message_id)
    if not get_site(site).NEEDS_DATE:
        create_watch(chat_id, site, None)
        return
    msg = bot.send_message(chat_id, 'На какую дату? Например 20.01 или 20.01.2027')
    bot.register_next_step_handler(msg, on_date, site)


def on_date(message: types.Message, site: str) -> None:
    if message.text and message.text.startswith('/'):
        bot.process_new_messages([message])  # user switched to another command
        return
    day = parse_date(message.text or '')
    if not day:
        msg = bot.send_message(message.chat.id, 'Не понял дату. Формат: 20.01, 20.01.2027 или 2027-01-20')
        bot.register_next_step_handler(msg, on_date, site)
        return
    create_watch(message.chat.id, site, day)


@bot.message_handler(commands=['list', 'stop'])
def cmd_list(message: types.Message) -> None:
    if not is_allowed(message):
        return
    watches = store.all()
    if not watches:
        bot.send_message(message.chat.id, 'Слежений нет. Добавить: /watch')
        return
    kb = types.InlineKeyboardMarkup()
    lines = []
    for i, w in enumerate(watches, 1):
        status = '⚠️ ошибка' if w.failing else f'найдено {w.last_found}'
        checked = f', проверено {w.last_check}' if w.last_check else ', ещё не проверялось'
        lines.append(f'{i}. {w.title()} — {status}{checked}')
        kb.add(types.InlineKeyboardButton(f'❌ Снять {i}', callback_data=f'del:{w.id}'))
    bot.send_message(message.chat.id, '\n'.join(lines), reply_markup=kb)


@bot.callback_query_handler(func=lambda c: c.data.startswith('del:'))
def on_delete(call: types.CallbackQuery) -> None:
    if str(call.message.chat.id) not in allowed:
        return
    w = store.remove(call.data.split(':', 1)[1])
    bot.answer_callback_query(call.id, 'Снято' if w else 'Уже снято')
    if w:
        notify(f'🛑 Больше не слежу: {w.title()}')


if __name__ == '__main__':
    bot.set_my_commands([
        types.BotCommand('watch', 'Добавить слежение'),
        types.BotCommand('list', 'Текущие слежения'),
        types.BotCommand('help', 'Справка'),
    ])
    threading.Thread(target=run_forever, args=(store, notify, CHECK_INTERVAL), daemon=True).start()
    titles = ', '.join(w.title() for w in store.all()) or 'слежений нет, добавь через /watch'
    notify(f'▶ Бот запущен. {titles}')
    try:
        bot.infinity_polling()
    finally:
        notify('⏹ Бот выключен')
