"""Shared bot objects and Telegram helpers, used by main.py (user UI) and admin.py."""
import time
from html import escape

import telebot
from telebot import apihelper, types

from config import ACCESS_REQUESTS_PER_DAY, ADMIN_IDS, ALLOWED_USERS, CHECK_INTERVAL, TOKEN
from db import Database
from watcher import Checker, Store

apihelper.ENABLE_MIDDLEWARE = True
bot = telebot.TeleBot(TOKEN)
store = Store()
db = Database()
STARTED_AT = time.time()

for user_id in ALLOWED_USERS:  # first start: move the .env list into the database
    if db.get_user(user_id) is None:
        db.set_user(user_id, 'allowed')


def send(chat_ids: list[int], text: str, kb=None) -> None:
    for chat_id in chat_ids:
        try:
            bot.send_message(chat_id, text, parse_mode='HTML', reply_markup=kb,
                             link_preview_options=types.LinkPreviewOptions(is_disabled=True))
        except Exception as e:
            print(f'telegram error for {chat_id}: {e}', flush=True)


checker = Checker(store, send, CHECK_INTERVAL, db, ADMIN_IDS)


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


def is_admin(user_id: int) -> bool:
    return user_id in ADMIN_IDS


def user_label(name: str, username: str, user_id: int) -> str:
    """Plain text: 'Anna @anna' or the id when nothing else is known."""
    parts = [p for p in [name, f'@{username}' if username else ''] if p]
    return ' '.join(parts) or str(user_id)


def full_name(user: types.User) -> str:
    return ' '.join(p for p in [user.first_name, user.last_name] if p)


def allowed(chat: types.Chat, user: types.User) -> bool:
    """Admins and allowed users pass. Strangers can ask for access, banned users get silence."""
    if chat.type != 'private':  # group chats are not supported for now
        try:
            bot.leave_chat(chat.id)
        except Exception:
            pass
        return False
    if is_admin(user.id):
        return True
    record = db.get_user(user.id)
    status = record.status if record else None
    if status == 'allowed':
        name, username = full_name(user), user.username or ''
        if (record.name, record.username) != (name, username):  # e.g. added by id: learn the name
            db.set_user(user.id, 'allowed', name, username)
        return True
    if status == 'banned':
        return False
    if status == 'pending':
        send([chat.id], '⏳ Заявка на доступ уже отправлена, жду ответа владельца.')
    elif status == 'rejected':
        send([chat.id], 'Нет доступа.')
    else:
        kb = types.InlineKeyboardMarkup()
        kb.row(button('🙋 Запросить доступ', 'req'))
        send([chat.id], 'Это личный бот, доступ по приглашению.', kb)
    return False


def request_access(chat_id: int, user: types.User, message_id: int) -> None:
    """The stranger pressed «Запросить доступ»: one request per person, a few per day in total."""
    name = full_name(user)
    result = db.request_access(user.id, name, user.username or '', ACCESS_REQUESTS_PER_DAY)
    texts = {
        'sent': '✅ Заявка отправлена. Напишу, когда владелец ответит.',
        'already': '⏳ Заявка уже отправлена, жду ответа владельца.',
        'denied': 'Нет доступа.',
        'limit': 'Сейчас заявки не принимаются, попробуй завтра.',
    }
    show(chat_id, texts[result], None, message_id)
    if result != 'sent':
        return
    kb = types.InlineKeyboardMarkup()
    kb.row(button('✅ Пустить', f'adm:set:{user.id}:allowed'), button('🚫 Отклонить', f'adm:set:{user.id}:rejected'))
    kb.row(button('⛔ Забанить', f'adm:set:{user.id}:banned'))
    send(ADMIN_IDS, f'🙋 <b>Заявка на доступ</b>\n{escape(user_label(name, user.username or "", user.id))}\n'
                    f'id <code>{user.id}</code>', kb)
