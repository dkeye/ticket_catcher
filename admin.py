"""/admin: sites on/off and health, users and access requests, stats, broadcast.

Same UI style as the user part: one message edited in place. Callback data: adm:<action>:<args>.
"""
import time
from datetime import datetime
from html import escape

from telebot import types

from app import ADMIN_IDS, STARTED_AT, bot, button, checker, db, is_admin, send, show, store, user_label
from sites import get_site, site_names

USER_ICONS = {'pending': '⏳', 'allowed': '✅', 'rejected': '🚫', 'banned': '⛔'}
USER_STATUS_TEXT = {'pending': 'ждёт ответа', 'allowed': 'есть доступ', 'rejected': 'отклонён', 'banned': 'забанен'}
SITE_ICONS = {'ok': '🟢', 'failing': '🟡', 'auto_off': '🔴', 'off': '⚪'}
MAX_USER_BUTTONS = 40

# admin chat_id -> broadcast text waiting for confirmation
drafts: dict[int, str] = {}


# ---- formatting helpers ----

def ago(ts: float | None) -> str:
    if not ts:
        return 'никогда'
    seconds = time.time() - ts
    if seconds < 60:
        return 'только что'
    if seconds < 3600:
        return f'{seconds / 60:.0f} мин назад'
    if seconds < 86400:
        return f'{seconds / 3600:.0f} ч назад'
    return datetime.fromtimestamp(ts).strftime('%d.%m %H:%M')


def duration(seconds: float) -> str:
    minutes = int(seconds // 60)
    if minutes < 60:
        return f'{minutes} мин'
    hours = minutes // 60
    if hours < 48:
        return f'{hours} ч {minutes % 60} мин'
    return f'{hours // 24} дн {hours % 24} ч'


def site_title(site: str) -> str:
    return get_site(site).TITLE


def watch_count(site: str) -> int:
    return sum(1 for w in store.all() if w.site == site)


# ---- screens ----

def screen_home(chat_id: int, message_id: int | None = None) -> None:
    users = db.users('allowed')
    pending = db.users('pending')
    sites_line = '  '.join(f'{SITE_ICONS[checker.site_status(s)]} {site_title(s).split(" (")[0]}'
                           for s in site_names())
    text = (f'🛠 <b>Админка</b>\n\n'
            f'Пользователей: {len(users)}' + (f' · заявок: {len(pending)}' if pending else '') +
            f'\nПодписок: {len(store.all())}\n{sites_line}')
    kb = types.InlineKeyboardMarkup()
    kb.row(button('🌐 Сайты', 'adm:sites'),
           button('👥 Пользователи' + (f' ({len(pending)} ⏳)' if pending else ''), 'adm:users'))
    kb.row(button('📊 Статистика', 'adm:stats'), button('📣 Рассылка', 'adm:bc'))
    kb.row(button('◀ Меню', 'menu'))
    show(chat_id, text, kb, message_id)


def screen_sites(chat_id: int, message_id: int | None = None) -> None:
    lines = []
    kb = types.InlineKeyboardMarkup()
    for site in site_names():
        status = checker.site_status(site)
        state = db.site(site)
        if status == 'off':
            info = 'выключен'
        elif status == 'auto_off':
            info = f'не отвечает {duration(time.time() - state.failing_since)}, проверка раз в 6 ч'
        elif status == 'failing':
            info = f'не отвечает {duration(time.time() - state.failing_since)}'
        elif not watch_count(site):
            info = 'нет подписок, не опрашивается'
        else:
            info = f'ок, {ago(state.last_ok)}' if state.last_ok else 'ещё не проверялся'
        lines.append(f'{SITE_ICONS[status]} <b>{escape(site_title(site))}</b> · {info} · подписок {watch_count(site)}')
        kb.row(button(f'{SITE_ICONS[status]} {site_title(site)}', f'adm:site:{site}'))
    kb.row(button('◀ Админка', 'adm:home'))
    legend = '🟢 работает · 🟡 не отвечает · 🔴 отключился сам · ⚪ выключен'
    show(chat_id, '🌐 <b>Сайты</b>\n\n' + '\n'.join(lines) + f'\n\n<i>{legend}</i>', kb, message_id)


def screen_site(chat_id: int, site: str, message_id: int | None = None) -> None:
    status = checker.site_status(site)
    state = db.site(site)
    lines = [f'{SITE_ICONS[status]} <b>{escape(site_title(site))}</b>',
             f'Проверка раз в {checker.interval(site) // 60} мин' if status != 'off' else 'Выключен, не проверяется',
             f'Последний успешный ответ: {ago(state.last_ok)}',
             f'Подписок: {watch_count(site)}, подписчиков: {len(checker.subscribers_of(site))}']
    if state.failing_since:
        lines.append(f'Не отвечает {duration(time.time() - state.failing_since)}, '
                     f'неудачных проверок подряд: {state.fail_count}')
    if state.last_error:
        lines.append(f'Последняя ошибка ({ago(state.last_error_at)}):\n<code>{escape(state.last_error)}</code>')
    kb = types.InlineKeyboardMarkup()
    if status == 'off':
        kb.row(button('🟢 Включить', f'adm:on:{site}'))
    else:
        kb.row(button('⚪ Выключить', f'adm:off:{site}'), button('🔄 Проверить сейчас', f'adm:check:{site}'))
    kb.row(button('◀ Сайты', 'adm:sites'))
    show(chat_id, '\n'.join(lines), kb, message_id)


def screen_users(chat_id: int, message_id: int | None = None) -> None:
    order = {'pending': 0, 'allowed': 1, 'rejected': 2, 'banned': 3}
    users = sorted(db.users(), key=lambda u: (order[u.status], -u.updated_at))
    counts = {s: sum(1 for u in users if u.status == s) for s in order}
    text = (f'👥 <b>Пользователи</b>\n\n'
            f'⏳ заявок: {counts["pending"]} · ✅ с доступом: {counts["allowed"]} · '
            f'🚫 отклонено: {counts["rejected"]} · ⛔ бан: {counts["banned"]}\n'
            f'Админы (всегда с доступом): {", ".join(map(str, ADMIN_IDS))}')
    kb = types.InlineKeyboardMarkup()
    for u in users[:MAX_USER_BUTTONS]:
        kb.row(button(f'{USER_ICONS[u.status]} {user_label(u.name, u.username, u.id)}', f'adm:user:{u.id}'))
    if len(users) > MAX_USER_BUTTONS:
        text += f'\n\nПоказаны первые {MAX_USER_BUTTONS}.'
    kb.row(button('➕ Добавить по id', 'adm:add'))
    kb.row(button('◀ Админка', 'adm:home'))
    show(chat_id, text, kb, message_id)


def screen_user(chat_id: int, user_id: int, message_id: int | None = None) -> None:
    u = db.get_user(user_id)
    kb = types.InlineKeyboardMarkup()
    if u is None:
        kb.row(button('◀ Пользователи', 'adm:users'))
        show(chat_id, 'Пользователь не найден.', kb, message_id)
        return
    watches = store.for_chat(user_id)
    lines = [f'{USER_ICONS[u.status]} <b>{escape(user_label(u.name, u.username, u.id))}</b>',
             f'id <code>{u.id}</code> · {USER_STATUS_TEXT[u.status]} · изменён {ago(u.updated_at)}']
    if u.requested_at:
        lines.append(f'Заявка: {ago(u.requested_at)}')
    lines.append(f'Подписок: {len(watches)}')
    for w in watches:
        lines.append(f'  • {escape(w.short_title())}')
    actions = {
        'pending': [('✅ Пустить', 'allowed'), ('🚫 Отклонить', 'rejected'), ('⛔ Бан', 'banned')],
        'allowed': [('🚫 Закрыть доступ', 'rejected'), ('⛔ Бан', 'banned')],
        'rejected': [('✅ Пустить', 'allowed'), ('⛔ Бан', 'banned')],
        'banned': [('✅ Пустить', 'allowed'), ('Разбанить (без доступа)', 'rejected')],
    }
    kb.row(*[button(label, f'adm:set:{u.id}:{status}') for label, status in actions[u.status]])
    kb.row(button('◀ Пользователи', 'adm:users'))
    show(chat_id, '\n'.join(lines), kb, message_id)


def screen_stats(chat_id: int, message_id: int | None = None) -> None:
    today = db.stats(1)
    week = db.stats(7)

    def pair(site: str, kind: str) -> str:
        return f'{today.get((site, kind), (0, 0))[0]} / {week.get((site, kind), (0, 0))[0]}'

    alerts_today = sum(n for (site, kind), (n, _) in today.items() if kind == 'alert')
    alerts_week = sum(n for (site, kind), (n, _) in week.items() if kind == 'alert')
    lines = ['📊 <b>Статистика</b>',
             f'Бот работает без перезапуска: {duration(time.time() - STARTED_AT)}',
             f'Пользователей: {len(db.users("allowed"))} + админы {len(ADMIN_IDS)} · подписок: {len(store.all())}',
             '',
             '<b>Сегодня / 7 дней</b>',
             f'🎟 Уведомлений о билетах: {alerts_today} / {alerts_week}']
    for site in site_names():
        ok, total = week.get((site, 'check_ok'), (0, 0))
        avg = f', ответ в среднем {total / ok:.1f} с' if ok else ''
        lines.append(f'\n<b>{escape(site_title(site))}</b> · подписок {watch_count(site)}\n'
                     f'проверок {pair(site, "check_ok")}, ошибок {pair(site, "check_fail")}{avg}')
    kb = types.InlineKeyboardMarkup()
    kb.row(button('🔄 Обновить', 'adm:stats'), button('◀ Админка', 'adm:home'))
    show(chat_id, '\n'.join(lines), kb, message_id)


# ---- actions ----

def set_user_status(user_id: int, status: str) -> str:
    """Changes the status, tells the user when it matters; returns a toast for the admin."""
    if is_admin(user_id):
        return 'Это админ'
    before = db.get_user(user_id)
    old = before.status if before else None
    if old == status:
        return 'Уже так'
    db.set_user(user_id, status)
    if status in ('rejected', 'banned'):
        store.unsubscribe_all(user_id)
    if status == 'allowed':
        send([user_id], '✅ Доступ открыт! Нажми /start.')
    elif status == 'rejected' and old == 'pending':
        send([user_id], 'Заявка на доступ отклонена.')
    elif status == 'rejected' and old == 'allowed':
        send([user_id], 'Доступ к боту закрыт.')
    print(f'{datetime.now():%H:%M:%S} [admin] user {user_id}: {old} -> {status}', flush=True)
    return USER_STATUS_TEXT[status].capitalize()


def ask_text(chat_id: int, prompt_text: str, placeholder: str, handler) -> None:
    prompt = bot.send_message(chat_id, prompt_text, reply_markup=types.ForceReply(input_field_placeholder=placeholder))
    bot.register_next_step_handler(prompt, handler, prompt.message_id)


def cleanup(message: types.Message, prompt_id: int) -> None:
    for mid in (prompt_id, message.message_id):
        try:
            bot.delete_message(message.chat.id, mid)
        except Exception:
            pass


def on_add_user(message: types.Message, prompt_id: int) -> None:
    cleanup(message, prompt_id)
    text = (message.text or '').strip()
    if not text.lstrip('-').isdigit():
        send([message.chat.id], 'Нужен числовой id (его покажет @userinfobot). '
                                'Проще — пусть человек нажмёт у бота «Запросить доступ».')
        return
    toast = set_user_status(int(text), 'allowed')
    send([message.chat.id], f'{escape(toast)}: <code>{text}</code>')
    screen_user(message.chat.id, int(text))


def on_broadcast_text(message: types.Message, prompt_id: int) -> None:
    cleanup(message, prompt_id)
    text = (message.text or '').strip()
    if not text or text.startswith('/'):
        send([message.chat.id], 'Рассылка отменена.')
        return
    drafts[message.chat.id] = text
    recipients = broadcast_recipients()
    kb = types.InlineKeyboardMarkup()
    kb.row(button(f'📣 Отправить ({len(recipients)})', 'adm:bcsend'), button('✖ Отмена', 'adm:home'))
    send([message.chat.id], f'<b>Так увидят пользователи:</b>\n\n📣 {escape(text)}', kb)


def broadcast_recipients() -> list[int]:
    return sorted({u.id for u in db.users('allowed')} | set(ADMIN_IDS))


# ---- handlers ----

@bot.message_handler(commands=['admin'], func=lambda m: m.chat.type == 'private' and is_admin(m.from_user.id))
def cmd_admin(message: types.Message) -> None:
    screen_home(message.chat.id)


@bot.callback_query_handler(func=lambda c: (c.data or '').startswith('adm:'))
def on_admin_button(call: types.CallbackQuery) -> None:
    if not is_admin(call.from_user.id):
        bot.answer_callback_query(call.id)
        return
    chat_id = call.message.chat.id
    mid = call.message.message_id
    parts = call.data.split(':')
    action, args = parts[1], parts[2:]
    toast = None
    bot.clear_step_handler_by_chat_id(chat_id)

    if action == 'home':
        screen_home(chat_id, mid)
    elif action == 'sites':
        screen_sites(chat_id, mid)
    elif action == 'site':
        screen_site(chat_id, args[0], mid)
    elif action == 'off':
        site = args[0]
        if len(args) > 1 and args[1] == 'yes':
            told = checker.set_enabled(site, False)
            toast = f'Выключен, подписчиков уведомлено: {told}'
            screen_site(chat_id, site, mid)
        else:
            kb = types.InlineKeyboardMarkup()
            kb.row(button('⚪ Да, выключить', f'adm:off:{site}:yes'), button('Отмена', f'adm:site:{site}'))
            show(chat_id, f'Выключить <b>{escape(site_title(site))}</b>?\n'
                          f'Подписчикам ({len(checker.subscribers_of(site))}) придёт уведомление, '
                          'подписки встанут на паузу.', kb, mid)
    elif action == 'on':
        told = checker.set_enabled(args[0], True)
        toast = f'Включен, подписчиков уведомлено: {told}'
        screen_site(chat_id, args[0], mid)
    elif action == 'check':
        checker.check_now(args[0])
        toast = 'Проверю в ближайшие секунды'
    elif action == 'users':
        screen_users(chat_id, mid)
    elif action == 'user':
        screen_user(chat_id, int(args[0]), mid)
    elif action == 'set':
        toast = set_user_status(int(args[0]), args[1])
        screen_user(chat_id, int(args[0]), mid)
    elif action == 'add':
        ask_text(chat_id, 'Telegram id пользователя:', 'например, 123456789', on_add_user)
    elif action == 'stats':
        screen_stats(chat_id, mid)
    elif action == 'bc':
        ask_text(chat_id, 'Текст рассылки (все пользователи с доступом и админы):', 'текст сообщения',
                 on_broadcast_text)
    elif action == 'bcsend':
        text = drafts.pop(chat_id, None)
        if text is None:
            toast = 'Черновик потерялся, начни заново'
        else:
            recipients = broadcast_recipients()
            send(recipients, f'📣 {escape(text)}')
            toast = f'Отправлено: {len(recipients)}'
            print(f'{datetime.now():%H:%M:%S} [admin] broadcast to {len(recipients)}', flush=True)
        screen_home(chat_id, mid)

    bot.answer_callback_query(call.id, toast)
