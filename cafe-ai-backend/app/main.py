"""FastAPI giriş nöqtəsi: Telegram webhook + admin API + health check."""
import os
import secrets

from fastapi import BackgroundTasks, FastAPI, Header, HTTPException, Request
from fastapi.middleware.cors import CORSMiddleware

from .admin_api import router as admin_router
from .bot import handle_update
from .core import TELEGRAM_WEBHOOK_SECRET

app = FastAPI(title="Cafe AI Chatbot API", docs_url=os.getenv("DOCS_URL") or None, redoc_url=None)

_origins = [o.strip() for o in os.getenv("CORS_ORIGINS", "").split(",") if o.strip()]
if _origins:
    app.add_middleware(
        CORSMiddleware, allow_origins=_origins, allow_methods=["*"], allow_headers=["*"],
    )

app.include_router(admin_router)


@app.get("/health")
def health():
    return {"status": "ok"}


@app.post("/webhook/telegram/{business_id}")
async def telegram_webhook(
    business_id: str,
    request: Request,
    background: BackgroundTasks,
    x_telegram_bot_api_secret_token: str = Header(default=""),
):
    # Yalnız Telegram-dan gələn sorğuları qəbul et (setWebhook-da verilən secret_token)
    if not secrets.compare_digest(x_telegram_bot_api_secret_token, TELEGRAM_WEBHOOK_SECRET):
        raise HTTPException(status_code=403, detail="forbidden")
    update = await request.json()
    # Telegram-a dərhal 200 qaytarırıq ki, təkrar göndərməsin; emal fonda (threadpool) gedir
    background.add_task(handle_update, business_id, update)
    return {"ok": True}
