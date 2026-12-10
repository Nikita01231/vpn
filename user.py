import html
from datetime import datetime

from aiogram import Bot, F, Router
from aiogram.filters import Command, CommandStart
from aiogram.fsm.context import FSMContext
from aiogram.types import CallbackQuery, Message

import db
import keyboards as kb
from config import ADMIN_IDS, CUR, MIN_TOPUP, PAYMENT_TEXT, SUPPORT
from states import TopUp

router = Router()
esc = html.escape


def fmt(ts):
    return datetime.fromtimestamp(ts).strftime("%d.%m.%Y")


def parse_amount(text: str):
    try:
        v = round(float(text.replace(",", ".").strip()), 2)
    except ValueError:
        return None
    return v if v > 0 else None


async def edit(c: CallbackQuery, text, markup=None):
    try:
        await c.message.edit_text(text, reply_markup=markup)
    except Exception:
        await c.message.answer(text, reply_markup=markup)
    await c.answer()


async def frozen_guard(c: CallbackQuery, u) -> bool:
    if u["status"] == "frozen":
        await c.message.answer("🧊 <b>Ваш аккаунт заморожен.</b>\nПричина: " + esc(u["status_reason"] or "не указана")
                               + f"\n\nПокупки и пополнения недоступны. Поддержка: {esc(SUPPORT)}")
        await c.answer()
        return True
    return False


MENU_TEXT = "🔐 <b>VPN-бот</b>\nБыстрый и стабильный VPN. Выберите действие:"


@router.message(CommandStart())
@router.message(Command("menu"))
async def start(m: Message, state: FSMContext):
    await state.clear()
    await m.answer(MENU_TEXT, reply_markup=kb.main_menu(m.from_user.id in ADMIN_IDS))


@router.callback_query(F.data == "u:menu")
async def menu(c: CallbackQuery, state: FSMContext):
    await state.clear()
    await edit(c, MENU_TEXT, kb.main_menu(c.from_user.id in ADMIN_IDS))


@router.callback_query(F.data == "u:profile")
async def profile(c: CallbackQuery, db_user):
    u = await db.get_user(c.from_user.id)
    status = {"active": "✅ Активен", "frozen": "🧊 Заморожен", "banned": "🚫 Забанен"}[u["status"]]
    text = (f"👤 <b>Профиль</b>\n🆔 <code>{u['id']}</code>\n💰 Баланс: <b>{u['balance']:.2f} {CUR}</b>\n"
            f"📌 Статус: {status}")
    if u["status"] != "active":
        text += "\n❗ Причина: " + esc(u["status_reason"] or "не указана")
    await edit(c, text, kb.back())


@router.callback_query(F.data == "u:support")
async def support(c: CallbackQuery):
    await edit(c, f"🆘 По любым вопросам пишите: {esc(SUPPORT)}", kb.back())


# ---------- покупка ----------
@router.callback_query(F.data == "u:buy")
async def buy(c: CallbackQuery):
    plans = await db.plans()
    if not plans:
        return await edit(c, "Тарифы пока не добавлены.", kb.back())
    await edit(c, "🛒 <b>Выберите тариф:</b>", kb.plans_kb(plans))


@router.callback_query(F.data.startswith("u:plan:"))
async def plan(c: CallbackQuery, db_user):
    if await frozen_guard(c, db_user):
        return
    p = await db.get_plan(int(c.data.split(":")[2]))
    if not p or not p["active"]:
        return await c.answer("Тариф недоступен", show_alert=True)
    await edit(c, f"📦 <b>{esc(p['name'])}</b>\n⏳ Срок: {p['days']} дн.\n💵 Цена: <b>{p['price']:g} {CUR}</b>\n"
                  f"💰 Ваш баланс: {db_user['balance']:.2f} {CUR}", kb.confirm_buy(p["id"]))


@router.callback_query(F.data.startswith("u:pay:"))
async def pay(c: CallbackQuery, db_user):
    if await frozen_guard(c, db_user):
        return
    status, data = await db.buy_plan(c.from_user.id, int(c.data.split(":")[2]))
    if status == "no_money":
        return await c.answer(f"Недостаточно средств. Нужно {data['price']:g} {CUR}", show_alert=True)
    if status == "no_stock":
        return await c.answer("Ключи для этого тарифа закончились. Напишите в поддержку.", show_alert=True)
    if status != "ok":
        return await c.answer("Тариф недоступен", show_alert=True)
    await edit(c, f"✅ <b>Оплачено!</b>\nТариф: {esc(data['plan']['name'])}\nДействует до: {fmt(data['expires'])}\n\n"
                  f"🔑 Ваш ключ:\n<code>{esc(data['key'])}</code>\n\n💰 Остаток: {data['balance']:.2f} {CUR}",
               kb.back())


@router.callback_query(F.data == "u:keys")
async def my_keys(c: CallbackQuery):
    subs = await db.user_subscriptions(c.from_user.id)
    if not subs:
        return await edit(c, "У вас пока нет ключей.", kb.back())
    import time
    lines = []
    for s in subs:
        mark = "🟢" if s["expires_at"] > time.time() else "🔴"
        lines.append(f"{mark} <b>{esc(s['plan_name'])}</b> до {fmt(s['expires_at'])}\n<code>{esc(s['key_text'])}</code>")
    await edit(c, "🔑 <b>Ваши ключи:</b>\n\n" + "\n\n".join(lines), kb.back())


# ---------- пополнение ----------
@router.callback_query(F.data == "u:topup")
async def topup_start(c: CallbackQuery, state: FSMContext, db_user):
    if await frozen_guard(c, db_user):
        return
    await state.set_state(TopUp.amount)
    await edit(c, f"💳 Введите сумму пополнения (минимум {MIN_TOPUP:g} {CUR}):", kb.cancel())


@router.message(TopUp.amount, F.text)
async def topup_amount(m: Message, state: FSMContext):
    v = parse_amount(m.text)
    if v is None or v < MIN_TOPUP:
        return await m.answer(f"Введите число не меньше {MIN_TOPUP:g}.")
    await state.update_data(amount=v)
    await state.set_state(TopUp.proof)
    await m.answer(f"Переведите <b>{v:g} {CUR}</b> по реквизитам:\n\n{PAYMENT_TEXT}\n\n"
                   "После оплаты отправьте сюда <b>скриншот чека</b> (или номер транзакции).",
                   reply_markup=kb.cancel())


@router.message(TopUp.proof, F.photo | F.document | F.text)
async def topup_proof(m: Message, state: FSMContext, bot: Bot):
    amount = (await state.get_data())["amount"]
    await state.clear()
    tid = await db.create_topup(m.from_user.id, amount)
    await m.answer(f"✅ Заявка #{tid} на {amount:g} {CUR} отправлена. Ожидайте проверки администратором.",
                   reply_markup=kb.back())
    text = (f"💳 <b>Заявка на пополнение #{tid}</b>\nОт: {esc(m.from_user.full_name)} "
            f"(<code>{m.from_user.id}</code>)\nСумма: <b>{amount:g} {CUR}</b>")
    for admin in ADMIN_IDS:
        try:
            await bot.copy_message(admin, m.chat.id, m.message_id)
            await bot.send_message(admin, text, reply_markup=kb.topup_actions(tid))
        except Exception:
            pass
