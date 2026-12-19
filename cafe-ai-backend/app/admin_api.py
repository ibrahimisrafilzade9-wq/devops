"""Admin panel (C# WinForms) üçün REST API. Hər sorğuda `X-API-Key` header-i tələb olunur."""
import secrets

from fastapi import APIRouter, Depends, Header, HTTPException
from pydantic import BaseModel, Field

from . import bot
from .core import ADMIN_API_KEY, get_business, supabase


def require_api_key(x_api_key: str = Header(default="")) -> None:
    if not secrets.compare_digest(x_api_key, ADMIN_API_KEY):
        raise HTTPException(status_code=401, detail="Yanlış və ya çatışmayan X-API-Key")


router = APIRouter(prefix="/api", dependencies=[Depends(require_api_key)])


class StatusUpdate(BaseModel):
    status: str = Field(min_length=1, max_length=30)


class MenuCreate(BaseModel):
    business_id: str
    item_name: str = Field(min_length=1, max_length=120)
    price: float = Field(ge=0)
    ingredients_and_tags: str = ""
    is_available: bool = True


class MenuUpdate(BaseModel):
    item_name: str | None = None
    price: float | None = Field(default=None, ge=0)
    ingredients_and_tags: str | None = None
    is_available: bool | None = None


class TakeoverUpdate(BaseModel):
    is_human_takeover: bool


class AdminReply(BaseModel):
    text: str = Field(min_length=1, max_length=4000)


class BusinessUpdate(BaseModel):
    name: str | None = None
    address: str | None = None
    working_hours: str | None = None
    is_bot_active: bool | None = None
    menu_url: str | None = None
    location_url: str | None = None
    latitude: float | None = None
    longitude: float | None = None
    custom_style_prompt: str | None = None
    admin_chat_ids: list[str] | None = None


def _only_set(model: BaseModel) -> dict:
    return model.model_dump(exclude_none=True)


@router.get("/dashboard/{business_id}")
def get_dashboard_data(business_id: str):
    business = get_business(business_id)
    if not business:
        raise HTTPException(status_code=404, detail="Biznes tapılmadı")
    business = {k: v for k, v in business.items() if k != "telegram_bot_token"}

    def rows(table: str, desc: bool = True):
        return supabase.table(table).select("*").eq("business_id", business_id).order("id", desc=desc).execute().data

    return {
        "business": business,
        "orders": rows("takeaway_orders"),
        "reservations": rows("reservations"),
        "menu_items": rows("menu_items", desc=False),
        "conversations": rows("conversations"),
        "question_logs": rows("question_logs"),
    }


@router.patch("/orders/{order_id}/status")
def update_order_status(order_id: str, payload: StatusUpdate):
    res = supabase.table("takeaway_orders").update({"status": payload.status}).eq("id", order_id).execute()
    if res.data:
        bot.notify_order_status(res.data[0])
    return {"ok": True, "data": res.data}


@router.patch("/reservations/{reservation_id}/status")
def update_reservation_status(reservation_id: str, payload: StatusUpdate):
    res = supabase.table("reservations").update({"status": payload.status}).eq("id", reservation_id).execute()
    if res.data:
        bot.notify_reservation_status(res.data[0])
    return {"ok": True, "data": res.data}


@router.post("/menu")
def create_menu_item(payload: MenuCreate):
    res = supabase.table("menu_items").insert(payload.model_dump()).execute()
    return {"ok": True, "data": res.data}


@router.patch("/menu/{item_id}")
def update_menu_item(item_id: str, payload: MenuUpdate):
    updates = _only_set(payload)
    if not updates:
        raise HTTPException(status_code=400, detail="Dəyişiklik yoxdur")
    res = supabase.table("menu_items").update(updates).eq("id", item_id).execute()
    return {"ok": True, "data": res.data}


@router.delete("/menu/{item_id}")
def delete_menu_item(item_id: str):
    supabase.table("menu_items").delete().eq("id", item_id).execute()
    return {"ok": True}


@router.patch("/conversations/{conversation_id}/takeover")
def update_takeover(conversation_id: str, payload: TakeoverUpdate):
    conv = supabase.table("conversations").select("*").eq("id", conversation_id).limit(1).execute().data
    if not conv:
        raise HTTPException(status_code=404, detail="Söhbət tapılmadı")
    business = get_business(conv[0]["business_id"])
    bot.set_takeover(business, conv[0]["customer_telegram_id"], payload.is_human_takeover)
    return {"ok": True}


@router.post("/conversations/{conversation_id}/reply")
def reply_to_conversation(conversation_id: str, payload: AdminReply):
    """Admin paneldən müştəriyə canlı cavab göndərmək."""
    conv = supabase.table("conversations").select("*").eq("id", conversation_id).limit(1).execute().data
    if not conv:
        raise HTTPException(status_code=404, detail="Söhbət tapılmadı")
    business = get_business(conv[0]["business_id"])
    if not bot.send_admin_reply(business, conv[0]["customer_telegram_id"], payload.text):
        raise HTTPException(status_code=502, detail="Telegram mesajı göndərilmədi")
    return {"ok": True}


@router.patch("/business/{business_id}")
def update_business(business_id: str, payload: BusinessUpdate):
    updates = _only_set(payload)
    if not updates:
        raise HTTPException(status_code=400, detail="Dəyişiklik yoxdur")
    res = supabase.table("businesses").update(updates).eq("id", business_id).execute()
    data = [{k: v for k, v in r.items() if k != "telegram_bot_token"} for r in (res.data or [])]
    return {"ok": True, "data": data}
