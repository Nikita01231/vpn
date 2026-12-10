import html

from aiogram import BaseMiddleware
from aiogram.types import CallbackQuery, Message

import db
from config import ADMIN_IDS


class AccessMiddleware(BaseMiddleware):
    """Регистрирует пользователя и блокирует забаненных. Заморозку проверяют хендлеры покупок/пополнений."""

    async def __call__(self, handler, event, data):
        tg = data.get("event_from_user")
        if tg is None:
            return await handler(event, data)
        user = await db.get_or_create_user(tg.id, tg.username, tg.full_name)
        data["db_user"] = user
        if tg.id not in ADMIN_IDS and user["status"] == "banned":
            text = "🚫 Ваш аккаунт заблокирован.\nПричина: " + html.escape(user["status_reason"] or "не указана")
            if isinstance(event, CallbackQuery):
                await event.answer("🚫 Аккаунт заблокирован", show_alert=True)
            elif isinstance(event, Message):
                await event.answer(text)
            return
        return await handler(event, data)
