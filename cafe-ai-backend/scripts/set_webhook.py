"""
Bazadakı bütün bizneslərin Telegram botları üçün webhook və komanda menyusunu qurur.

İstifadə (serverdə):
    docker compose exec api python -m scripts.set_webhook
    docker compose exec api python -m scripts.set_webhook --info   # yalnız vəziyyəti göstər
"""
import sys

from app.core import PUBLIC_BASE_URL, TELEGRAM_WEBHOOK_SECRET, supabase, tg


def main() -> None:
    info_only = "--info" in sys.argv
    if not info_only and not PUBLIC_BASE_URL.startswith("https://"):
        sys.exit("PUBLIC_BASE_URL https:// ilə başlamalıdır (.env faylını yoxla)")

    businesses = supabase.table("businesses").select("id, name, telegram_bot_token").execute().data or []
    if not businesses:
        sys.exit("businesses cədvəlində heç bir məkan yoxdur.")

    for b in businesses:
        token = b.get("telegram_bot_token")
        if not token:
            print(f"- {b['name']}: telegram_bot_token boşdur, keçildi")
            continue

        if info_only:
            info = tg(token, "getWebhookInfo", {}).get("result", {})
            print(f"- {b['name']}: url={info.get('url')!r} pending={info.get('pending_update_count')} "
                  f"last_error={info.get('last_error_message')!r}")
            continue

        url = f"{PUBLIC_BASE_URL}/webhook/telegram/{b['id']}"
        res = tg(token, "setWebhook", {
            "url": url,
            "secret_token": TELEGRAM_WEBHOOK_SECRET,
            "allowed_updates": ["message", "callback_query"],
            "drop_pending_updates": True,
        })
        tg(token, "setMyCommands", {"commands": [
            {"command": "start", "description": "Əsas menyu"},
            {"command": "myid", "description": "Chat ID-ni göstər (adminlər üçün)"},
        ]})
        print(f"- {b['name']}: {'OK' if res.get('ok') else 'XƏTA ' + str(res.get('description'))} -> {url}")


if __name__ == "__main__":
    main()
