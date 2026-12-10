import asyncio
import html
from datetime import datetime

from aiogram import Bot, F, Router
from aiogram.exceptions import TelegramBadRequest, TelegramForbiddenError, TelegramRetryAfter
from aiogram.filters import Command
from aiogram.fsm.context import FSMContext
from aiogram.types import CallbackQuery, Message

import db
import keyboards as kb
from config import ADMIN_IDS, CUR
from states import AddKeys, Balance, Broadcast, DirectMsg, NewPlan, RejectTopup, Restrict, Search

router = Router()
router.message.filter(F.from_user.id.in_(ADMIN_IDS))
router.callback_query.filter(F.from_user.id.in_(ADMIN_IDS))
esc = html.escape
_tasks: set = set()


def fmt(ts):
    return datetime.fromtimestamp(ts).strftime("%d.%m.%Y %H:%M")


async def show(ev, text, markup=None):
    if isinstance(ev, CallbackQuery):
        try:
            await ev.message.edit_text(text, reply_markup=markup)
        except TelegramBadRequest:
            await ev.message.answer(text, reply_markup=markup)
        await ev.answer()
    else:
        await ev.answer(text, reply_markup=markup)


async def safe_send(bot: Bot, uid: int, text: str):
    try:
        await bot.send_message(uid, text)
        return True
    except Exception:
        return False


def num(text: str):
    try:
        v = round(float(text.replace(",", ".").strip()), 2)
    except ValueError:
        return None
    return v if v > 0 else None


# ================= меню =================
@router.message(Command("admin"))
async def admin_cmd(m: Message, state: FSMContext):
    await state.clear()
    await m.answer("⚙️ <b>Админ-панель</b>", reply_markup=kb.admin_menu())


@router.callback_query(F.data == "a:menu")
async def admin_menu(c: CallbackQuery, state: FSMContext):
    await state.clear()
    await show(c, "⚙️ <b>Админ-панель</b>", kb.admin_menu())


@router.callback_query(F.data == "a:stats")
async def stats(c: CallbackQuery):
    s = await db.stats()
    await show(c, (f"📊 <b>Статистика</b>\n\n👥 Пользователей: {s['users']}\n🚫 Забанено: {s['banned']}\n"
                   f"🧊 Заморожено: {s['frozen']}\n💰 Сумма балансов: {s['balance']:.2f} {CUR}\n\n"
                   f"🛒 Продаж: {s['sales']} на {s['revenue']:.2f} {CUR}\n🔑 Свободных ключей: {s['stock']}\n"
                   f"💳 Заявок на проверке: {s['pending']}"), kb.admin_back())


# ================= пользователи =================
def card_text(u, txs):
    status = {"active": "✅ Активен", "banned": "🚫 Забанен", "frozen": "🧊 Заморожен"}[u["status"]]
    uname = "@" + esc(u["username"]) if u["username"] else "—"
    t = (f"👤 <b>{esc(u['full_name'] or '')}</b> {uname}\n🆔 <code>{u['id']}</code>\n"
         f"💰 Баланс: <b>{u['balance']:.2f} {CUR}</b>\n📌 Статус: {status}")
    if u["status"] != "active":
        t += "\n❗ Причина: " + esc(u["status_reason"] or "—")
    t += "\n📅 Регистрация: " + fmt(u["created_at"])
    if txs:
        lines = []
        for x in txs:
            sign = "+" if x["amount"] > 0 else ""
            lines.append(f"{sign}{x['amount']:.2f} — {esc(x['reason'] or '')} ({fmt(x['created_at'])})")
        t += "\n\n<b>Последние операции:</b>\n" + "\n".join(lines)
    return t


async def show_user(ev, uid: int):
    u = await db.get_user(uid)
    if not u:
        return await show(ev, "Пользователь не найден.", kb.admin_back())
    await show(ev, card_text(u, await db.last_transactions(uid)), kb.user_card(u))


@router.callback_query(F.data.startswith("a:users:"))
async def users(c: CallbackQuery):
    page = int(c.data.split(":")[2])
    rows, total = await db.users_page(page)
    await show(c, f"👥 <b>Пользователи</b> ({total})", kb.users_list(rows, page, total))


@router.callback_query(F.data.startswith("a:u:"))
async def user_open(c: CallbackQuery, state: FSMContext):
    await state.clear()
    await show_user(c, int(c.data.split(":")[2]))


@router.callback_query(F.data == "a:find")
async def find(c: CallbackQuery, state: FSMContext):
    await state.set_state(Search.query)
    await show(c, "🔎 Отправьте ID или @username пользователя:", kb.admin_cancel())


@router.message(Search.query, F.text)
async def find_do(m: Message, state: FSMContext):
    u = await db.search_user(m.text)
    if not u:
        return await m.answer("Не найден (пользователь должен был запускать бота). Попробуйте ещё раз.")
    await state.clear()
    await show_user(m, u["id"])


# ---------- баланс (с причиной) ----------
@router.callback_query(F.data.startswith("a:bal:"))
async def bal_start(c: CallbackQuery, state: FSMContext):
    _, _, mode, uid = c.data.split(":")
    await state.set_state(Balance.amount)
    await state.update_data(mode=mode, uid=int(uid))
    word = "пополнения" if mode == "plus" else "списания"
    await show(c, f"Введите сумму {word} ({CUR}):", kb.admin_cancel(f"a:u:{uid}"))


@router.message(Balance.amount, F.text)
async def bal_amount(m: Message, state: FSMContext):
    v = num(m.text)
    if v is None:
        return await m.answer("Введите положительное число.")
    await state.update_data(amount=v)
    await state.set_state(Balance.reason)
    await m.answer("📝 Укажите <b>причину</b> (обязательно):")


@router.message(Balance.reason, F.text)
async def bal_reason(m: Message, state: FSMContext, bot: Bot):
    reason = m.text.strip()
    if len(reason) < 3:
        return await m.answer("Причина слишком короткая, напишите подробнее.")
    d = await state.get_data()
    await state.clear()
    delta = d["amount"] if d["mode"] == "plus" else -d["amount"]
    res = await db.change_balance(d["uid"], delta, reason, admin_id=m.from_user.id)
    if res is None:
        return await m.answer("Пользователь не найден.")
    if res is False:
        await m.answer("❌ Недостаточно средств на балансе пользователя.")
    else:
        verb = "пополнен на" if delta > 0 else "уменьшен на"
        await safe_send(bot, d["uid"], f"💰 Ваш баланс {verb} <b>{d['amount']:g} {CUR}</b>.\n"
                                       f"Причина: {esc(reason)}\nТекущий баланс: {res:.2f} {CUR}")
    await show_user(m, d["uid"])


# ---------- бан / заморозка (с причиной) ----------
@router.callback_query(F.data.startswith("a:rs:"))
async def rs_start(c: CallbackQuery, state: FSMContext):
    _, _, mode, uid = c.data.split(":")
    await state.set_state(Restrict.reason)
    await state.update_data(mode=mode, uid=int(uid))
    hint = "" if mode in ("ban", "freeze") else "\n(отправьте «-», чтобы пропустить)"
    names = {"ban": "бана", "freeze": "заморозки", "unban": "разбана", "unfreeze": "разморозки"}
    await show(c, f"📝 Укажите <b>причину</b> {names[mode]}:{hint}", kb.admin_cancel(f"a:u:{uid}"))


@router.message(Restrict.reason, F.text)
async def rs_reason(m: Message, state: FSMContext, bot: Bot):
    d = await state.get_data()
    mode, uid = d["mode"], d["uid"]
    reason = m.text.strip()
    lifting = mode in ("unban", "unfreeze")
    if reason == "-" and lifting:
        reason = ""
    elif len(reason) < 3:
        return await m.answer("Причина слишком короткая, напишите подробнее.")
    await state.clear()
    if uid in ADMIN_IDS and mode in ("ban", "freeze"):
        return await m.answer("Нельзя ограничить администратора.")
    if mode == "ban":
        await db.set_status(uid, "banned", reason)
        note = "🚫 Ваш аккаунт заблокирован.\nПричина: " + esc(reason)
    elif mode == "freeze":
        await db.set_status(uid, "frozen", reason)
        note = "🧊 Ваш аккаунт заморожен (покупки и пополнения недоступны).\nПричина: " + esc(reason)
    else:
        await db.set_status(uid, "active", None)
        note = "✅ Ограничения с вашего аккаунта сняты." + ("\nКомментарий: " + esc(reason) if reason else "")
    await safe_send(bot, uid, note)
    await show_user(m, uid)


# ---------- личное сообщение ----------
@router.callback_query(F.data.startswith("a:dm:"))
async def dm_start(c: CallbackQuery, state: FSMContext):
    uid = int(c.data.split(":")[2])
    await state.set_state(DirectMsg.text)
    await state.update_data(uid=uid)
    await show(c, "💬 Отправьте текст сообщения пользователю:", kb.admin_cancel(f"a:u:{uid}"))


@router.message(DirectMsg.text, F.text)
async def dm_send(m: Message, state: FSMContext, bot: Bot):
    uid = (await state.get_data())["uid"]
    await state.clear()
    ok = await safe_send(bot, uid, "💬 <b>Сообщение от администрации:</b>\n" + esc(m.text))
    await m.answer("✅ Отправлено" if ok else "❌ Не удалось доставить")
    await show_user(m, uid)


# ================= заявки на пополнение =================
@router.callback_query(F.data == "a:topups")
async def topups(c: CallbackQuery):
    items = await db.pending_topups()
    await show(c, f"💳 <b>Заявки на проверке:</b> {len(items)}", kb.topups_list(items))


@router.callback_query(F.data.startswith("a:tp:"))
async def topup_open(c: CallbackQuery):
    t = await db.get_topup(int(c.data.split(":")[2]))
    if not t or t["status"] != "pending":
        return await c.answer("Заявка уже обработана", show_alert=True)
    await show(c, f"💳 Заявка #{t['id']}\nПользователь: <code>{t['user_id']}</code>\n"
                  f"Сумма: <b>{t['amount']:g} {CUR}</b>", kb.topup_actions(t["id"]))


@router.callback_query(F.data.startswith("a:tp_ok:"))
async def topup_ok(c: CallbackQuery, bot: Bot):
    tid = int(c.data.split(":")[2])
    t = await db.get_topup(tid)
    if not t or not await db.resolve_topup(tid, "approved"):
        return await c.answer("Заявка уже обработана", show_alert=True)
    new = await db.change_balance(t["user_id"], t["amount"], f"Пополнение по заявке #{tid}",
                                  admin_id=c.from_user.id, kind="topup")
    await safe_send(bot, t["user_id"], f"✅ Пополнение на <b>{t['amount']:g} {CUR}</b> подтверждено.\n"
                                       f"Баланс: {new:.2f} {CUR}")
    await show(c, f"✅ Заявка #{tid} подтверждена ({t['amount']:g} {CUR} → <code>{t['user_id']}</code>)")


@router.callback_query(F.data.startswith("a:tp_no:"))
async def topup_no(c: CallbackQuery, state: FSMContext):
    tid = int(c.data.split(":")[2])
    t = await db.get_topup(tid)
    if not t or t["status"] != "pending":
        return await c.answer("Заявка уже обработана", show_alert=True)
    await state.set_state(RejectTopup.reason)
    await state.update_data(tid=tid)
    await show(c, f"📝 Укажите <b>причину отказа</b> по заявке #{tid}:", kb.admin_cancel("a:topups"))


@router.message(RejectTopup.reason, F.text)
async def topup_no_reason(m: Message, state: FSMContext, bot: Bot):
    reason = m.text.strip()
    if len(reason) < 3:
        return await m.answer("Причина слишком короткая.")
    tid = (await state.get_data())["tid"]
    await state.clear()
    t = await db.get_topup(tid)
    if t and await db.resolve_topup(tid, "rejected", reason):
        await safe_send(bot, t["user_id"], f"❌ Заявка на пополнение #{tid} отклонена.\nПричина: {esc(reason)}")
        await m.answer(f"❌ Заявка #{tid} отклонена.", reply_markup=kb.admin_back())
    else:
        await m.answer("Заявка уже обработана.", reply_markup=kb.admin_back())


# ================= рассылка =================
@router.callback_query(F.data == "a:bc")
async def bc_start(c: CallbackQuery, state: FSMContext):
    await state.set_state(Broadcast.content)
    await show(c, "📢 Отправьте сообщение для рассылки (текст, фото, видео — что угодно).\n"
                  "Рассылка уйдёт всем, кроме забаненных.", kb.admin_cancel())


@router.message(Broadcast.content)
async def bc_preview(m: Message, state: FSMContext, bot: Bot):
    ids = await db.broadcast_ids()
    await state.update_data(chat=m.chat.id, msg=m.message_id)
    await state.set_state(Broadcast.confirm)
    await bot.copy_message(m.chat.id, m.chat.id, m.message_id)
    await m.answer(f"👆 Так выглядит рассылка. Получателей: <b>{len(ids)}</b>. Отправить?",
                   reply_markup=kb.broadcast_confirm())


async def run_broadcast(bot: Bot, admin: int, chat: int, msg: int, ids: list[int]):
    ok = blocked = failed = 0
    for uid in ids:
        try:
            await bot.copy_message(uid, chat, msg)
            ok += 1
        except TelegramRetryAfter as e:
            await asyncio.sleep(e.retry_after)
            try:
                await bot.copy_message(uid, chat, msg)
                ok += 1
            except Exception:
                failed += 1
        except TelegramForbiddenError:
            blocked += 1
        except Exception:
            failed += 1
        await asyncio.sleep(0.05)
    await safe_send(bot, admin, f"📢 <b>Рассылка завершена</b>\n✅ Доставлено: {ok}\n"
                                f"🚫 Заблокировали бота: {blocked}\n⚠️ Ошибок: {failed}")


@router.callback_query(Broadcast.confirm, F.data == "a:bc_go")
async def bc_go(c: CallbackQuery, state: FSMContext, bot: Bot):
    d = await state.get_data()
    await state.clear()
    ids = await db.broadcast_ids()
    task = asyncio.create_task(run_broadcast(bot, c.from_user.id, d["chat"], d["msg"], ids))
    _tasks.add(task)
    task.add_done_callback(_tasks.discard)
    await show(c, f"🚀 Рассылка запущена ({len(ids)} получателей). Пришлю отчёт по завершении.", kb.admin_back())


# ================= тарифы и ключи =================
@router.callback_query(F.data == "a:plans")
async def plans(c: CallbackQuery, state: FSMContext):
    await state.clear()
    await show(c, "📦 <b>Тарифы</b>", kb.plans_admin(await db.plans(only_active=False)))


@router.callback_query(F.data.startswith("a:plan:"))
async def plan_open(c: CallbackQuery):
    p = await db.get_plan(int(c.data.split(":")[2]))
    await show(c, f"📦 <b>{esc(p['name'])}</b>\nЦена: {p['price']:g} {CUR}\nСрок: {p['days']} дн.\n"
                  f"Свободных ключей: {p['stock']}\nСтатус: {'🟢 виден' if p['active'] else '⚪️ скрыт'}",
               kb.plan_admin(p))


@router.callback_query(F.data.startswith("a:ptoggle:"))
async def plan_toggle(c: CallbackQuery):
    pid = int(c.data.split(":")[2])
    await db.toggle_plan(pid)
    p = await db.get_plan(pid)
    await show(c, f"📦 <b>{esc(p['name'])}</b>\nСтатус: {'🟢 виден' if p['active'] else '⚪️ скрыт'}", kb.plan_admin(p))


@router.callback_query(F.data.startswith("a:keys:"))
async def keys_start(c: CallbackQuery, state: FSMContext):
    pid = int(c.data.split(":")[2])
    await state.set_state(AddKeys.keys)
    await state.update_data(pid=pid)
    await show(c, "🔑 Отправьте ключи/ссылки подписки — <b>по одному на строку</b>:", kb.admin_cancel(f"a:plan:{pid}"))


@router.message(AddKeys.keys, F.text)
async def keys_save(m: Message, state: FSMContext):
    pid = (await state.get_data())["pid"]
    keys = [k.strip() for k in m.text.splitlines() if k.strip()]
    await state.clear()
    await db.add_keys(pid, keys)
    await m.answer(f"✅ Добавлено ключей: {len(keys)}", reply_markup=kb.admin_back())


@router.callback_query(F.data == "a:newplan")
async def newplan(c: CallbackQuery, state: FSMContext):
    await state.set_state(NewPlan.name)
    await show(c, "Название тарифа (например «1 месяц»):", kb.admin_cancel("a:plans"))


@router.message(NewPlan.name, F.text)
async def newplan_name(m: Message, state: FSMContext):
    await state.update_data(name=m.text.strip()[:40])
    await state.set_state(NewPlan.price)
    await m.answer(f"Цена ({CUR}):")


@router.message(NewPlan.price, F.text)
async def newplan_price(m: Message, state: FSMContext):
    v = num(m.text)
    if v is None:
        return await m.answer("Введите положительное число.")
    await state.update_data(price=v)
    await state.set_state(NewPlan.days)
    await m.answer("Срок действия в днях:")


@router.message(NewPlan.days, F.text)
async def newplan_days(m: Message, state: FSMContext):
    if not m.text.strip().isdigit() or int(m.text) <= 0:
        return await m.answer("Введите целое число дней.")
    d = await state.get_data()
    await state.clear()
    pid = await db.add_plan(d["name"], d["price"], int(m.text))
    await m.answer("✅ Тариф создан. Теперь добавьте ключи.", reply_markup=kb.plan_admin(await db.get_plan(pid)))
