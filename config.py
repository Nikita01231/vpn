import os
from dotenv import load_dotenv

load_dotenv()

BOT_TOKEN = os.getenv("BOT_TOKEN", "9179455220:AAGQNdeThTW1_rIsNxO8AHQTiVjId3r3CHo")
ADMIN_IDS = [int(x) for x in os.getenv("ADMIN_IDS", "").replace(" ", "").split(",") if x]
DB_PATH = os.getenv("DB_PATH", "bot.db")
CUR = os.getenv("CURRENCY", "₽")
MIN_TOPUP = float(os.getenv("MIN_TOPUP", "50"))
SUPPORT = os.getenv("SUPPORT_USERNAME", "@support")
PAYMENT_TEXT = os.getenv("PAYMENT_TEXT", "Реквизиты не настроены").replace("\\n", "\n")
