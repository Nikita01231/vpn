from aiogram.types import InlineKeyboardButton as B, InlineKeyboardMarkup

from config import CUR


def _kb(rows):
    return InlineKeyboardMarkup(inline_keyboard=rows)


def main_menu(is_admin=False):
    rows = [
        [B(text="🛒 Купить VPN", callback_data="u:buy"), B(text="🔑 Мои ключи", callback_data="u:keys")],
        [B(text="👤 Профиль", callback_data="u:profile"), B(text="💳 Пополнить", callback_data="u:topup")],
        [B(text="🆘 Поддержка", callback_data="u:support")],
    ]
    if is_admin:
        rows.append([B(text="⚙️ Админ-панель", callback_data="a:menu")])
    return _kb(rows)


def back(to="u:menu"):
    return _kb([[B(text="⬅️ Назад", callback_data=to)]])


def cancel(to="u:menu"):
    return _kb([[B(text="✖️ Отмена", callback_data=to)]])


def plans_kb(plans):
    rows = [[B(text=f"{p['name']} — {p['price']:g} {CUR}", callback_data=f"u:plan:{p['id']}")] for p in plans]
    rows.append([B(text="⬅️ Назад", callback_data="u:menu")])
    return _kb(rows)


def confirm_buy(pid):
    return _kb([[B(text="✅ Купить", callback_data=f"u:pay:{pid}")], [B(text="⬅️ Назад", callback_data="u:buy")]])


# ---------------- admin ----------------
def admin_menu():
    return _kb([
        [B(text="📊 Статистика", callback_data="a:stats"), B(text="👥 Пользователи", callback_data="a:users:0")],
        [B(text="🔎 Найти пользователя", callback_data="a:find"), B(text="📢 Рассылка", callback_data="a:bc")],
        [B(text="💳 Заявки на пополнение", callback_data="a:topups"), B(text="📦 Тарифы и ключи", callback_data="a:plans")],
        [B(text="⬅️ В меню бота", callback_data="u:menu")],
    ])


def admin_back():
    return _kb([[B(text="⬅️ Админ-панель", callback_data="a:menu")]])


def admin_cancel(to="a:menu"):
    return _kb([[B(text="✖️ Отмена", callback_data=to)]])


def users_list(users, page, total, size=8):
    rows = []
    icon = {"active": "✅", "banned": "🚫", "frozen": "🧊"}
    for u in users:
        name = u["full_name"] or str(u["id"])
        rows.append([B(text=f"{icon[u['status']]} {name[:20]} · {u['balance']:g}{CUR}", callback_data=f"a:u:{u['id']}")])
    nav = []
    if page > 0:
        nav.append(B(text="◀️", callback_data=f"a:users:{page - 1}"))
    if (page + 1) * size < total:
        nav.append(B(text="▶️", callback_data=f"a:users:{page + 1}"))
    if nav:
        rows.append(nav)
    rows.append([B(text="⬅️ Админ-панель", callback_data="a:menu")])
    return _kb(rows)


def user_card(u):
    uid = u["id"]
    rows = [[B(text="➕ Пополнить баланс", callback_data=f"a:bal:plus:{uid}"),
             B(text="➖ Снять с баланса", callback_data=f"a:bal:minus:{uid}")]]
    if u["status"] == "banned":
        rows.append([B(text="✅ Разбанить", callback_data=f"a:rs:unban:{uid}")])
    else:
        rows.append([B(text="🚫 Забанить", callback_data=f"a:rs:ban:{uid}")])
    if u["status"] == "frozen":
        rows.append([B(text="🔥 Разморозить", callback_data=f"a:rs:unfreeze:{uid}")])
    elif u["status"] == "active":
        rows.append([B(text="🧊 Заморозить", callback_data=f"a:rs:freeze:{uid}")])
    rows.append([B(text="💬 Написать", callback_data=f"a:dm:{uid}")])
    rows.append([B(text="⬅️ К списку", callback_data="a:users:0")])
    return _kb(rows)


def topup_actions(tid):
    return _kb([[B(text="✅ Подтвердить", callback_data=f"a:tp_ok:{tid}"),
                 B(text="❌ Отклонить", callback_data=f"a:tp_no:{tid}")]])


def topups_list(items):
    rows = [[B(text=f"#{t['id']} · user {t['user_id']} · {t['amount']:g}{CUR}", callback_data=f"a:tp:{t['id']}")]
            for t in items]
    rows.append([B(text="⬅️ Админ-панель", callback_data="a:menu")])
    return _kb(rows)


def broadcast_confirm():
    return _kb([[B(text="✅ Отправить всем", callback_data="a:bc_go"), B(text="✖️ Отмена", callback_data="a:menu")]])


def plans_admin(plans):
    rows = [[B(text=f"{'🟢' if p['active'] else '⚪️'} {p['name']} · {p['price']:g}{CUR} · ключей: {p['stock']}",
               callback_data=f"a:plan:{p['id']}")] for p in plans]
    rows.append([B(text="➕ Новый тариф", callback_data="a:newplan")])
    rows.append([B(text="⬅️ Админ-панель", callback_data="a:menu")])
    return _kb(rows)


def plan_admin(p):
    return _kb([
        [B(text="🔑 Добавить ключи", callback_data=f"a:keys:{p['id']}")],
        [B(text="🔴 Скрыть" if p["active"] else "🟢 Показать", callback_data=f"a:ptoggle:{p['id']}")],
        [B(text="⬅️ К тарифам", callback_data="a:plans")],
    ])
