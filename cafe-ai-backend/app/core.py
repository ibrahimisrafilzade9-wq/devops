"""Ümumi konfiqurasiya, Supabase / OpenAI klientləri və Telegram köməkçiləri."""
import logging
import os
from datetime import datetime
from zoneinfo import ZoneInfo

import httpx
from dotenv import load_dotenv
from openai import OpenAI
from supabase import Client, create_client

load_dotenv()

logging.basicConfig(
    level=os.getenv("LOG_LEVEL", "INFO"),
    format="%(asctime)s %(levelname)s %(name)s: %(message)s",
)
log = logging.getLogger("cafe-ai")


def _required(name: str) -> str:
    value = os.getenv(name)
    if not value:
        raise RuntimeError(f"'{name}' env dəyişəni təyin edilməyib (.env faylını yoxla)")
    return value


SUPABASE_URL = _required("SUPABASE_URL")
SUPABASE_SERVICE_ROLE_KEY = _required("SUPABASE_SERVICE_ROLE_KEY")
OPENAI_API_KEY = _required("OPENAI_API_KEY")
ADMIN_API_KEY = _required("ADMIN_API_KEY")
TELEGRAM_WEBHOOK_SECRET = _required("TELEGRAM_WEBHOOK_SECRET")

OPENAI_MODEL = os.getenv("OPENAI_MODEL", "gpt-4o-mini")
PUBLIC_BASE_URL = os.getenv("PUBLIC_BASE_URL", "").rstrip("/")
TZ = ZoneInfo(os.getenv("TIMEZONE", "Asia/Baku"))
MAX_HISTORY_MESSAGES = int(os.getenv("MAX_HISTORY_MESSAGES", "12"))
MAX_GUESTS = int(os.getenv("MAX_GUESTS", "30"))
LOG_PRODUCTS = os.getenv("LOG_PRODUCTS", "true").lower() == "true"

supabase: Client = create_client(SUPABASE_URL, SUPABASE_SERVICE_ROLE_KEY)
openai_client = OpenAI(api_key=OPENAI_API_KEY, timeout=40, max_retries=2)
_http = httpx.Client(timeout=15)


def now_local() -> datetime:
    return datetime.now(TZ)


def tg(bot_token: str, method: str, payload: dict) -> dict:
    """Telegram Bot API çağırışı. Xəta olsa loglayır, exception atmır."""
    try:
        r = _http.post(f"https://api.telegram.org/bot{bot_token}/{method}", json=payload)
        data = r.json()
        if not data.get("ok"):
            log.warning("Telegram %s xətası: %s", method, data.get("description"))
        return data
    except Exception as e:  # şəbəkə xətası botu yıxmamalıdır
        log.error("Telegram %s çağırışı alınmadı: %s", method, e)
        return {"ok": False}


def send_message(bot_token: str, chat_id: str, text: str, reply_markup: dict | None = None) -> dict:
    payload = {"chat_id": chat_id, "text": text[:4096]}
    if reply_markup:
        payload["reply_markup"] = reply_markup
    return tg(bot_token, "sendMessage", payload)


def send_location(bot_token: str, chat_id: str, lat: float, lon: float) -> dict:
    return tg(bot_token, "sendLocation", {"chat_id": chat_id, "latitude": lat, "longitude": lon})


def admin_ids(business: dict) -> list[str]:
    return [str(x) for x in (business.get("admin_chat_ids") or []) if str(x).strip()]


def notify_admins(business: dict, text: str, reply_markup: dict | None = None) -> None:
    for admin_chat in admin_ids(business):
        send_message(business["telegram_bot_token"], admin_chat, text, reply_markup)


def get_business(business_id: str) -> dict | None:
    res = supabase.table("businesses").select("*").eq("id", business_id).limit(1).execute()
    return res.data[0] if res.data else None
