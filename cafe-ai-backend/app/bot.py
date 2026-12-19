"""Telegram update-lərinin emalı: müştəri söhbəti (AI), inline düymələr, admin bildirişləri."""
import json
import re
import threading
from collections import OrderedDict
from datetime import datetime, timedelta

from .core import (
    LOG_PRODUCTS, MAX_GUESTS, MAX_HISTORY_MESSAGES, OPENAI_MODEL, TZ,
    admin_ids, get_business, log, notify_admins, now_local, openai_client,
    send_location, send_message, supabase, tg,
)
from .menu_check import format_price, match_order_items, summarize, total
from .tools import TOOLS

STORED_HISTORY_MESSAGES = 60      # bazada saxlanılan (admin panel üçün)
MAX_TOOL_ROUNDS = 4
CHAT_TAG_RE = re.compile(r"\[chat:(-?\d+)\]")

WEEKDAYS_AZ = ["Bazar ertəsi", "Çərşənbə axşamı", "Çərşənbə", "Cümə axşamı", "Cümə", "Şənbə", "Bazar"]

CUSTOMER_KEYBOARD = {
    "inline_keyboard": [
        [{"text": "📋 Menyu", "callback_data": "c:menu"}, {"text": "📍 Ünvan", "callback_data": "c:location"}],
        [{"text": "🪑 Masa rezerv et", "callback_data": "c:reserve"}, {"text": "🥡 Özünlə apar", "callback_data": "c:order"}],
        [{"text": "👤 Adminlə əlaqə", "callback_data": "c:human"}],
    ]
}

CUSTOMER_BUTTON_TEXT = {
    "c:reserve": "Masa rezervasiya etmək istəyirəm",
    "c:order": "Özünlə apar sifarişi vermək istəyirəm",
    "c:human": "Adminlə danışmaq istəyirəm",
}

ORDER_STATUS_MSG = {
    "ready": "✅ Sifarişiniz #{id} hazırdır, gəlib götürə bilərsiniz!",
    "cancelled": "❌ Sifarişiniz #{id} ləğv olundu. Sualınız varsa, buraya yazın.",
}
RESERVATION_STATUS_MSG = {
    "confirmed": "✅ {date} {time} üçün rezervasiyanız (#{id}) təsdiqləndi. Sizi gözləyirik!",
    "cancelled": "❌ {date} {time} üçün rezervasiyanız (#{id}) ləğv olundu. Sualınız varsa, buraya yazın.",
}
STATUS_LABEL = {
    "new": "🆕 Yeni", "ready": "✅ Hazırdır", "completed": "📦 Təhvil verildi", "done": "📦 Təhvil verildi",
    "confirmed": "✅ Təsdiqləndi", "cancelled": "❌ Ləğv edildi",
}

# --- təkrar update-lər və eyni müştərinin paralel mesajları üçün qoruma ---
_seen: OrderedDict = OrderedDict()
_seen_lock = threading.Lock()
_chat_locks: dict[str, threading.Lock] = {}
_chat_locks_guard = threading.Lock()


def _already_seen(key: str) -> bool:
    with _seen_lock:
        if key in _seen:
            return True
        _seen[key] = True
        if len(_seen) > 5000:
            _seen.popitem(last=False)
    return False


def _chat_lock(key: str) -> threading.Lock:
    with _chat_locks_guard:
        return _chat_locks.setdefault(key, threading.Lock())


# ======================================================================
# Giriş nöqtəsi
# ======================================================================

def handle_update(business_id: str, update: dict) -> None:
    try:
        if _already_seen(f"{business_id}:{update.get('update_id')}"):
            return
        business = get_business(business_id)
        if not business:
            log.warning("Naməlum business_id: %s", business_id)
            return

        if "callback_query" in update:
            _handle_callback(business, update["callback_query"])
            return

        message = update.get("message")
        if not message or "text" not in message or message["chat"].get("type") != "private":
            return

        chat_id = str(message["chat"]["id"])
        text = message["text"].strip()
        first_name = (message.get("from") or {}).get("first_name", "")
        token = business["telegram_bot_token"]

        if text == "/myid":
            send_message(token, chat_id, f"Sizin chat ID: {chat_id}")
            return

        # Admin forward olunmuş müştəri mesajına "reply" edirsə -> cavab müştəriyə gedir
        if chat_id in admin_ids(business) and message.get("reply_to_message"):
            m = CHAT_TAG_RE.search(message["reply_to_message"].get("text", ""))
            if m:
                _admin_reply_to_customer(business, m.group(1), text, chat_id)
                return

        if not business.get("is_bot_active", True):
            return

        if text.startswith("/start"):
            _get_or_create_conversation(business["id"], chat_id, first_name)
            send_message(
                token, chat_id,
                f"Salam{', ' + first_name if first_name else ''}! 👋 Mən {business['name']} məkanının AI köməkçisiyəm.\n"
                "Menyu, rezervasiya və ya özünlə apar sifarişi ilə bağlı yaza bilərsiniz, ya da düymələrdən istifadə edin:",
                CUSTOMER_KEYBOARD,
            )
            return

        process_customer_text(business, chat_id, text, first_name)
    except Exception:
        log.exception("Update emalında xəta (business=%s)", business_id)


# ======================================================================
# Müştəri söhbəti
# ======================================================================

def _get_or_create_conversation(business_id: str, chat_id: str, customer_name: str = "") -> dict:
    res = (
        supabase.table("conversations").select("*")
        .eq("business_id", business_id).eq("customer_telegram_id", chat_id).limit(1).execute()
    )
    if res.data:
        return res.data[0]
    ins = supabase.table("conversations").insert({
        "business_id": business_id,
        "customer_telegram_id": chat_id,
        "customer_name": customer_name,
        "messages": [],
    }).execute()
    return ins.data[0] if ins.data else {"is_human_takeover": False, "messages": []}


def _save_history(business_id: str, chat_id: str, messages: list[dict]) -> None:
    supabase.table("conversations").update({
        "messages": messages[-STORED_HISTORY_MESSAGES:],
        "updated_at": now_local().isoformat(),
    }).eq("business_id", business_id).eq("customer_telegram_id", chat_id).execute()


def sanitize_history(raw_history) -> list[dict]:
    if not isinstance(raw_history, list):
        return []
    return [
        {"role": h["role"], "content": h["content"]}
        for h in raw_history
        if isinstance(h, dict) and h.get("role") in ("user", "assistant") and isinstance(h.get("content"), str)
    ]


def process_customer_text(business: dict, chat_id: str, text: str, first_name: str = "") -> None:
    business_id = business["id"]
    token = business["telegram_bot_token"]

    with _chat_lock(f"{business_id}:{chat_id}"):
        conv = _get_or_create_conversation(business_id, chat_id, first_name)
        stored = conv.get("messages") if isinstance(conv.get("messages"), list) else []
        customer_name = conv.get("customer_name") or first_name

        if conv.get("is_human_takeover"):
            # Bot susur: mesajı saxla və adminlərə ötür (admin "reply" edərək cavab verə bilər)
            _save_history(business_id, chat_id, stored + [{"role": "user", "content": text}])
            notify_admins(
                business,
                f"💬 {customer_name or 'Müştəri'}: {text}\n\n[chat:{chat_id}] — cavab vermək üçün bu mesaja reply edin.",
                {"inline_keyboard": [[{"text": "🤖 Botu geri qaytar", "callback_data": f"tk:{chat_id}:off"}]]},
            )
            return

        tg(token, "sendChatAction", {"chat_id": chat_id, "action": "typing"})
        history = sanitize_history(stored)[-MAX_HISTORY_MESSAGES:]
        try:
            reply_text, send_pin = _run_ai(business, chat_id, text, history, customer_name)
        except Exception:
            log.exception("AI cavabı alınmadı")
            send_message(token, chat_id, "Bağışlayın, texniki problem yarandı. Bir az sonra yenidən yazın 🙏")
            return

        _save_history(
            business_id, chat_id,
            stored + [{"role": "user", "content": text}, {"role": "assistant", "content": reply_text}],
        )

    send_message(token, chat_id, reply_text)
    lat, lon = business.get("latitude"), business.get("longitude")
    if send_pin and lat is not None and lon is not None:
        send_location(token, chat_id, float(lat), float(lon))


def _build_system_prompt(business: dict, menu_rows: list[dict], customer_name: str) -> str:
    now = now_local()
    available = [m for m in menu_rows if m.get("is_available", True)]
    menu_text = "\n".join(
        f"- {m['item_name']}: {format_price(m)} ({m.get('ingredients_and_tags') or ''})" for m in available
    )
    out_of_stock = ", ".join(m["item_name"] for m in menu_rows if not m.get("is_available", True))

    return f"""
Sən '{business['name']}' məkanının mehriban, qısa və dəqiq AI köməkçisisən.
Bu gün: {now:%Y-%m-%d} ({WEEKDAYS_AZ[now.weekday()]}), indiki saat: {now:%H:%M} (Bakı vaxtı).
Müştərinin Telegram adı: {customer_name or 'məlum deyil'}
Ünvan: {business.get('address') or 'Ünvan qeyd edilməyib'}
İş saatları: {business.get('working_hours') or 'İş saatları qeyd edilməyib'}
Menyu linki: {business.get('menu_url') or 'Menyu linki hələ əlavə edilməyib.'}
Lokasiya linki: {business.get('location_url') or 'Lokasiya linki qeyd edilməyib'}

Stokda olan Menyu:
{menu_text or 'Hazırda aktiv məhsul siyahısı boşdur.'}

Hazırda stokda OLMAYAN məhsullar: {out_of_stock or 'yoxdur'}

Admin təlimatları (mütləq riayət et):
{business.get('custom_style_prompt') or 'Əlavə təlimat yoxdur.'}

Qaydalar:
- Məhsulun stok vəziyyətini YALNIZ yuxarıdakı cari siyahılardan götür. Tarixçədə əvvəl "stokda yoxdur" deyilibsə belə, məhsul indi "Stokda olan Menyu"dadırsa, mövcuddur.
- Menyuda olmayan məhsul, qiymət və ya xidmət uydurma. Bilmədiyin sualda admini təklif et.
- Söhbət tarixçəsindəki əvvəlki mesajları nəzərə al; məhsul, say və vaxt artıq deyilibsə, yenidən soruşma.
- Müştəriyə Azərbaycan dilində səmimi və konkret cavab ver. Müştəri başqa dildə yazarsa, həmin dildə cavab ver.
- Sifarişlə bağlı "gəl-al" sözü yerinə mütləq "özünlə apar" ifadəsini işlət.
- "Sabah", "bu axşam", "şənbə" kimi ifadələri bu günün tarixinə görə YYYY-MM-DD tarixinə çevir.
- Menyu soruşulduqda `get_menu_link` alətini işlət və linki paylaş.
- Ünvan/lokasiya soruşulduqda `get_location_info` alətini işlət, ünvanı və linki paylaş.
- Allergen və ya pəhriz soruşularsa, menyudakı teqlərə (vegan, şəkərsiz, südsüz və s.) baxıb tövsiyə et.
- Rezervasiya: ad, tarix, saat və adam sayını dəqiqləşdir (iş saatları daxilində olmalıdır), qısa xülasə göstər, müştəri təsdiqlədikdən sonra (məs: "bəli", "beli", "hə", "ok") `create_reservation` işlət.
- Məhsulun bir neçə ölçüsü/porsiyası varsa (məs: S / M), müştəridən hansını istədiyini soruş və qiyməti həmin ölçüyə görə de.
- Özünlə apar: məhsulları (menyudakı adla), ölçünü, sayı və gəlmə vaxtını dəqiqləşdir, xülasəni və təxmini məbləği göstər, təsdiqdən sonra `create_takeaway_order` işlət. Son məbləği alətin cavabından götür.
- Alət məhsulun stokda olmadığını bildirsə, müştəriyə "Hal-hazırda həmin məhsul stokda yoxdur" de və alternativ təklif et.
- Alət xəta qaytararsa, uğurlu olduğunu demə; səbəbi müştəriyə sadə dillə izah et.
- Müştəri adminlə danışmaq istəsə və ya şikayət etsə, `request_human_agent` işlət.
""".strip()


def _log_products(business_id: str, user_text: str, menu_names: list[str]) -> None:
    if not menu_names:
        return
    try:
        r = openai_client.chat.completions.create(
            model=OPENAI_MODEL,
            messages=[
                {"role": "system", "content": (
                    "Aşağıda menyu siyahısı verilir. Müştəri mesajında hansı məhsullar "
                    "adı çəkilərək, sifariş verilərək və ya soruşularaq xatırlanıb? "
                    "YALNIZ siyahıdakı adları, olduğu kimi, JSON massivi şəklində qaytar. "
                    "Məhsul yoxdursa [] qaytar. Başqa heç nə yazma.\n\nMenyu:\n" + "\n".join(menu_names)
                )},
                {"role": "user", "content": user_text},
            ],
            max_tokens=100,
            temperature=0,
        )
        raw = (r.choices[0].message.content or "[]").replace("```json", "").replace("```", "").strip()
        found = json.loads(raw)
        valid = {n.lower(): n for n in menu_names}
        names = {valid[str(n).strip().lower()] for n in found if str(n).strip().lower() in valid} if isinstance(found, list) else set()
        if names:
            supabase.table("question_logs").insert([{"business_id": business_id, "topic": n} for n in names]).execute()
    except Exception as e:
        log.warning("log_products xətası: %s", e)


def _run_ai(business: dict, chat_id: str, user_text: str, history: list[dict], customer_name: str) -> tuple[str, bool]:
    business_id = business["id"]
    menu_rows = (
        supabase.table("menu_items")
        .select("item_name, price, ingredients_and_tags, variants, is_available")
        .eq("business_id", business_id).execute().data or []
    )
    if LOG_PRODUCTS:
        _log_products(business_id, user_text, [m["item_name"] for m in menu_rows if m.get("item_name")])

    model_history = [h for h in history if not (h["role"] == "assistant" and "stokda" in h["content"].lower())]
    messages = (
        [{"role": "system", "content": _build_system_prompt(business, menu_rows, customer_name)}]
        + model_history
        + [{"role": "user", "content": user_text}]
    )
    ctx = {"business": business, "chat_id": chat_id, "menu_rows": menu_rows,
           "customer_name": customer_name, "send_pin": False}

    for _ in range(MAX_TOOL_ROUNDS):
        response = openai_client.chat.completions.create(
            model=OPENAI_MODEL, messages=messages, tools=TOOLS, tool_choice="auto", temperature=0.4,
        )
        msg = response.choices[0].message
        if not msg.tool_calls:
            return (msg.content or "Sizə necə kömək edə bilərəm?"), ctx["send_pin"]

        messages.append({
            "role": "assistant",
            "content": msg.content or "",
            "tool_calls": [
                {"id": tc.id, "type": "function",
                 "function": {"name": tc.function.name, "arguments": tc.function.arguments}}
                for tc in msg.tool_calls
            ],
        })
        for tc in msg.tool_calls:
            try:
                args = json.loads(tc.function.arguments or "{}")
                result = _execute_tool(tc.function.name, args, ctx)
            except Exception as e:
                log.exception("Alət xətası: %s", tc.function.name)
                result = f"Xəta: əməliyyat icra olunmadı ({type(e).__name__}). Müştəriyə bir az sonra yenidən cəhd etməyi və ya adminlə əlaqəni təklif et."
            messages.append({"role": "tool", "tool_call_id": tc.id, "content": result})

    final = openai_client.chat.completions.create(model=OPENAI_MODEL, messages=messages)
    return (final.choices[0].message.content or "Əməliyyat tamamlandı."), ctx["send_pin"]


# ======================================================================
# Alətlər
# ======================================================================

def _execute_tool(name: str, args: dict, ctx: dict) -> str:
    business = ctx["business"]
    business_id = business["id"]
    chat_id = ctx["chat_id"]

    if name == "get_menu_link":
        return f"Menyu linki: {business.get('menu_url') or 'əlavə edilməyib'}"

    if name == "get_location_info":
        ctx["send_pin"] = True
        return (f"Ünvan: {business.get('address') or 'Qeyd edilməyib'}. "
                f"Lokasiya linki: {business.get('location_url') or 'Əlavə edilməyib'}.")

    if name == "create_reservation":
        return _create_reservation(business, chat_id, args)

    if name == "create_takeaway_order":
        return _create_order(business, chat_id, args, ctx)

    if name == "request_human_agent":
        supabase.table("conversations").update({"is_human_takeover": True}) \
            .eq("business_id", business_id).eq("customer_telegram_id", chat_id).execute()
        notify_admins(
            business,
            f"🙋 {ctx['customer_name'] or 'Müştəri'} canlı adminlə danışmaq istəyir.\n"
            f"Səbəb: {args.get('reason', '-')}\n\n[chat:{chat_id}] — cavab üçün bu mesaja reply edin.",
            {"inline_keyboard": [[{"text": "🤖 Botu geri qaytar", "callback_data": f"tk:{chat_id}:off"}]]},
        )
        return "Bot bu müştəri üçün dayandırıldı, adminlərə bildiriş göndərildi. Müştəriyə admin tezliklə yazacağını de."

    if name == "log_customer_inquiry":
        topic = str(args.get("topic", "")).strip()[:100]
        if topic:
            supabase.table("question_logs").insert({"business_id": business_id, "topic": topic}).execute()
        return "Mövzu analitikaya qeyd olundu."

    return f"Naməlum alət: {name}"


def _create_reservation(business: dict, chat_id: str, args: dict) -> str:
    try:
        when = datetime.strptime(f"{args['date']} {args['time']}", "%Y-%m-%d %H:%M").replace(tzinfo=TZ)
    except (KeyError, ValueError):
        return "Xəta: tarix YYYY-MM-DD, saat HH:MM formatında olmalıdır. Müştəridən dəqiqləşdir."

    now = now_local()
    if when < now + timedelta(minutes=15):
        return "Xəta: bu vaxt artıq keçib və ya çox yaxındır. Müştəridən başqa vaxt soruş."
    if when > now + timedelta(days=60):
        return "Xəta: rezervasiya ən çox 60 gün əvvəldən qəbul olunur."

    try:
        guests = int(args.get("guest_count"))
    except (TypeError, ValueError):
        return "Xəta: adam sayı rəqəm olmalıdır."
    if guests < 1:
        return "Xəta: adam sayı ən azı 1 olmalıdır."
    if guests > MAX_GUESTS:
        return f"Xəta: {MAX_GUESTS} nəfərdən böyük qruplar üçün admin ilə əlaqə lazımdır. `request_human_agent` təklif et."

    res = supabase.table("reservations").insert({
        "business_id": business["id"],
        "customer_telegram_id": chat_id,
        "customer_name": str(args.get("customer_name") or "")[:100],
        "customer_phone": str(args.get("customer_phone") or "")[:30],
        "reservation_date": f"{when:%Y-%m-%d}",
        "reservation_time": f"{when:%H:%M}",
        "guest_count": guests,
        "note": str(args.get("note") or "")[:300],
        "status": "confirmed",
    }).execute()
    rid = res.data[0]["id"] if res.data else "?"

    notify_admins(
        business,
        f"🪑 Yeni rezervasiya #{rid}\n"
        f"👤 {args.get('customer_name')} {args.get('customer_phone') or ''}\n"
        f"📅 {when:%Y-%m-%d} ({WEEKDAYS_AZ[when.weekday()]}) {when:%H:%M}\n"
        f"👥 {guests} nəfər\n"
        + (f"📝 {args.get('note')}\n" if args.get("note") else ""),
        {"inline_keyboard": [[{"text": "❌ Ləğv et", "callback_data": f"res:{rid}:cancelled"}]]},
    )
    return (f"Rezervasiya #{rid} təsdiqləndi: {when:%Y-%m-%d} {when:%H:%M}, {guests} nəfər, "
            f"ad: {args.get('customer_name')}. Müştəriyə nömrəni və detalları bildir.")


def _create_order(business: dict, chat_id: str, args: dict, ctx: dict) -> str:
    matched, problems = match_order_items(args.get("items") or [], ctx["menu_rows"])
    if problems:
        return ("Sifariş qeydə alınmadı. Səbəblər: " + "; ".join(problems) +
                ". Stokda olmayan məhsul üçün müştəriyə 'Hal-hazırda həmin məhsul stokda yoxdur' de və alternativ təklif et.")

    summary = summarize(matched)
    amount = total(matched)
    customer_name = str(args.get("customer_name") or ctx["customer_name"] or "")[:100]
    res = supabase.table("takeaway_orders").insert({
        "business_id": business["id"],
        "customer_telegram_id": chat_id,
        "customer_name": customer_name,
        "items": matched,
        "items_summary": summary,
        "pickup_time": str(args.get("pickup_time") or "")[:50],
        "total_price": amount,
        "note": str(args.get("note") or "")[:300],
        "status": "new",
    }).execute()
    oid = res.data[0]["id"] if res.data else "?"

    notify_admins(
        business,
        f"🥡 Yeni özünlə apar sifarişi #{oid}\n"
        f"👤 {customer_name or '-'}\n"
        f"🧾 {summary}\n"
        f"💰 {amount} AZN\n"
        f"⏰ {args.get('pickup_time')}\n"
        + (f"📝 {args.get('note')}\n" if args.get("note") else ""),
        {"inline_keyboard": [[
            {"text": "✅ Hazırdır", "callback_data": f"ord:{oid}:ready"},
            {"text": "❌ Ləğv et", "callback_data": f"ord:{oid}:cancelled"},
        ]]},
    )
    return (f"Özünlə apar sifarişi #{oid} qeydə alındı və mətbəxə ötürüldü: {summary}. "
            f"Cəmi: {amount} AZN. Gəlmə vaxtı: {args.get('pickup_time')}.")


# ======================================================================
# Status dəyişiklikləri (həm Telegram admin düymələri, həm admin panel API üçün)
# ======================================================================

def notify_order_status(order: dict) -> None:
    tpl = ORDER_STATUS_MSG.get(order.get("status"))
    if not tpl or not order.get("customer_telegram_id"):
        return
    business = get_business(order["business_id"])
    if business:
        send_message(business["telegram_bot_token"], order["customer_telegram_id"], tpl.format(**order))


def notify_reservation_status(reservation: dict) -> None:
    tpl = RESERVATION_STATUS_MSG.get(reservation.get("status"))
    if not tpl or not reservation.get("customer_telegram_id"):
        return
    business = get_business(reservation["business_id"])
    if business:
        send_message(
            business["telegram_bot_token"], reservation["customer_telegram_id"],
            tpl.format(id=reservation["id"], date=reservation.get("reservation_date"),
                       time=str(reservation.get("reservation_time"))[:5]),
        )


def set_takeover(business: dict, chat_id: str, value: bool) -> None:
    supabase.table("conversations").update({"is_human_takeover": value}) \
        .eq("business_id", business["id"]).eq("customer_telegram_id", chat_id).execute()
    if not value:
        send_message(business["telegram_bot_token"], chat_id,
                     "🤖 AI köməkçi yenidən aktivdir. Sizə necə kömək edə bilərəm?", CUSTOMER_KEYBOARD)


def send_admin_reply(business: dict, chat_id: str, text: str) -> bool:
    """Admin mesajını müştəriyə göndərir və tarixçəyə yazır (Telegram reply və ya admin panel)."""
    result = send_message(business["telegram_bot_token"], chat_id, text)
    if not result.get("ok"):
        return False
    conv = _get_or_create_conversation(business["id"], chat_id)
    stored = conv.get("messages") if isinstance(conv.get("messages"), list) else []
    _save_history(business["id"], chat_id, stored + [{"role": "assistant", "content": text, "by": "admin"}])
    return True


def _admin_reply_to_customer(business: dict, customer_chat_id: str, text: str, admin_chat_id: str) -> None:
    ok = send_admin_reply(business, customer_chat_id, text)
    send_message(business["telegram_bot_token"], admin_chat_id,
                 "✅ Müştəriyə göndərildi." if ok else "⚠️ Göndərilmədi (müştəri botu bloklamış ola bilər).")


# ======================================================================
# Inline düymələr
# ======================================================================

def _handle_callback(business: dict, cq: dict) -> None:
    token = business["telegram_bot_token"]
    data = cq.get("data") or ""
    from_id = str((cq.get("from") or {}).get("id"))
    msg = cq.get("message") or {}
    chat_id = str((msg.get("chat") or {}).get("id", from_id))

    # --- müştəri düymələri ---
    if data.startswith("c:"):
        tg(token, "answerCallbackQuery", {"callback_query_id": cq["id"]})
        if not business.get("is_bot_active", True):
            return
        if data == "c:menu":
            send_message(token, chat_id, f"📋 Menyumuz: {business.get('menu_url') or 'link tezliklə əlavə olunacaq'}")
        elif data == "c:location":
            send_message(token, chat_id, f"📍 {business.get('address') or ''}\n{business.get('location_url') or ''}".strip())
            if business.get("latitude") is not None and business.get("longitude") is not None:
                send_location(token, chat_id, float(business["latitude"]), float(business["longitude"]))
        elif data in CUSTOMER_BUTTON_TEXT:
            process_customer_text(business, chat_id, CUSTOMER_BUTTON_TEXT[data],
                                  (cq.get("from") or {}).get("first_name", ""))
        return

    # --- admin düymələri: yalnız icazəli adminlər ---
    if from_id not in admin_ids(business):
        tg(token, "answerCallbackQuery", {"callback_query_id": cq["id"], "text": "İcazəniz yoxdur.", "show_alert": True})
        return

    parts = data.split(":")
    if len(parts) != 3:
        tg(token, "answerCallbackQuery", {"callback_query_id": cq["id"]})
        return
    kind, ref, action = parts
    new_markup = {"inline_keyboard": []}

    if kind == "ord" and action in ("ready", "completed", "cancelled"):
        res = supabase.table("takeaway_orders").update({"status": action}) \
            .eq("id", ref).eq("business_id", business["id"]).execute()
        if res.data:
            notify_order_status(res.data[0])
        if action == "ready":
            new_markup = {"inline_keyboard": [[{"text": "📦 Təhvil verildi", "callback_data": f"ord:{ref}:completed"}]]}
        label = STATUS_LABEL.get(action, action)
    elif kind == "res" and action in ("confirmed", "cancelled"):
        res = supabase.table("reservations").update({"status": action}) \
            .eq("id", ref).eq("business_id", business["id"]).execute()
        if res.data:
            notify_reservation_status(res.data[0])
        label = STATUS_LABEL.get(action, action)
    elif kind == "tk" and action == "off":
        set_takeover(business, ref, False)
        label = "🤖 Bot geri qaytarıldı"
    else:
        tg(token, "answerCallbackQuery", {"callback_query_id": cq["id"]})
        return

    tg(token, "answerCallbackQuery", {"callback_query_id": cq["id"], "text": label})
    if msg.get("message_id"):
        base = CHAT_TAG_RE.sub("", msg.get("text", "")).split("\n\n➡️")[0].rstrip()
        tg(token, "editMessageText", {
            "chat_id": chat_id, "message_id": msg["message_id"],
            "text": f"{base}\n\n➡️ {label}" + (f"\n[chat:{ref}]" if kind == "tk" else ""),
            "reply_markup": new_markup,
        })
