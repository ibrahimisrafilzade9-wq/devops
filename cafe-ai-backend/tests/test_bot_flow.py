"""Bot axınının testi: Supabase, OpenAI və Telegram saxta (in-memory) obyektlərlə əvəz olunur."""
import json
from datetime import timedelta
from types import SimpleNamespace

import pytest
from fastapi.testclient import TestClient

from app import admin_api, bot, core, main

BIZ_ID = "biz-1"
ADMIN = "999"
CUSTOMER = "111"


class FakeQuery:
    def __init__(self, db, table):
        self.db, self.table, self.filters, self.op, self.payload, self._limit = db, table, [], "select", None, None

    def select(self, *_a, **_k): return self
    def order(self, *_a, **_k): return self
    def limit(self, n): self._limit = n; return self
    def eq(self, col, val): self.filters.append((col, str(val))); return self
    def insert(self, payload): self.op, self.payload = "insert", payload; return self
    def update(self, payload): self.op, self.payload = "update", payload; return self
    def delete(self): self.op = "delete"; return self

    def _match(self, row): return all(str(row.get(c)) == v for c, v in self.filters)

    def execute(self):
        rows = self.db.setdefault(self.table, [])
        if self.op == "insert":
            items = self.payload if isinstance(self.payload, list) else [self.payload]
            out = []
            for it in items:
                row = {"id": len(rows) + 1, **it}
                rows.append(row)
                out.append(row)
            return SimpleNamespace(data=out)
        hits = [r for r in rows if self._match(r)]
        if self.op == "update":
            for r in hits:
                r.update(self.payload)
        elif self.op == "delete":
            self.db[self.table] = [r for r in rows if not self._match(r)]
        return SimpleNamespace(data=hits[: self._limit] if self._limit else hits)


class FakeSupabase:
    def __init__(self):
        self.db = {
            "businesses": [{
                "id": BIZ_ID, "name": "BELGIAN", "telegram_bot_token": "TOKEN", "is_bot_active": True,
                "address": "Bakı", "admin_chat_ids": [ADMIN], "latitude": 40.4, "longitude": 49.8,
            }],
            "menu_items": [
                {"id": 1, "business_id": BIZ_ID, "item_name": "Latte", "price": 5, "is_available": True},
                {"id": 2, "business_id": BIZ_ID, "item_name": "Cheesecake", "price": 6, "is_available": False},
            ],
        }

    def table(self, name): return FakeQuery(self.db, name)


def tool_call_response(name, args):
    tc = SimpleNamespace(id="call_1", function=SimpleNamespace(name=name, arguments=json.dumps(args)))
    return SimpleNamespace(choices=[SimpleNamespace(message=SimpleNamespace(content=None, tool_calls=[tc]))])


def text_response(text):
    return SimpleNamespace(choices=[SimpleNamespace(message=SimpleNamespace(content=text, tool_calls=None))])


@pytest.fixture
def env(monkeypatch):
    fake_db = FakeSupabase()
    sent = []
    responses = []
    seen_tool_results = []

    def fake_tg(token, method, payload):
        sent.append((method, payload))
        return {"ok": True, "result": {}}

    def fake_create(**kwargs):
        for m in kwargs["messages"]:
            if isinstance(m, dict) and m.get("role") == "tool":
                seen_tool_results.append(m["content"])
        return responses.pop(0)

    for mod in (core, bot, admin_api):
        monkeypatch.setattr(mod, "supabase", fake_db, raising=False)
    monkeypatch.setattr(core, "tg", fake_tg)
    monkeypatch.setattr(bot, "tg", fake_tg)
    monkeypatch.setattr(bot.openai_client.chat.completions, "create", fake_create)
    bot._seen.clear()
    return SimpleNamespace(db=fake_db.db, sent=sent, responses=responses, tool_results=seen_tool_results)


def msg_update(uid, text, chat=CUSTOMER, **extra):
    m = {"chat": {"id": int(chat), "type": "private"}, "from": {"id": int(chat), "first_name": "Aysel"}, "text": text}
    m.update(extra)
    return {"update_id": uid, "message": m}


def texts_to(env, chat):
    return [p["text"] for m, p in env.sent if m in ("sendMessage", "editMessageText") and str(p["chat_id"]) == chat]


def test_webhook_rejects_without_secret():
    client = TestClient(main.app)
    assert client.post(f"/webhook/telegram/{BIZ_ID}", json={}).status_code == 403


def test_order_flow_and_admin_button(env):
    env.responses += [
        tool_call_response("create_takeaway_order", {"items": [{"name": "latte", "quantity": 2}], "pickup_time": "15 dəqiqəyə"}),
        text_response("Sifarişiniz qəbul olundu!"),
    ]
    bot.handle_update(BIZ_ID, msg_update(1, "bəli"))

    order = env.db["takeaway_orders"][0]
    assert order["total_price"] == 10.0 and order["items_summary"] == "2x Latte" and order["status"] == "new"
    assert "Sifarişiniz qəbul olundu!" in texts_to(env, CUSTOMER)
    assert any("Yeni özünlə apar" in t for t in texts_to(env, ADMIN))

    # Admin "Hazırdır" düyməsini basır -> müştəriyə bildiriş
    cq = {"id": "cq1", "from": {"id": int(ADMIN)}, "data": f"ord:{order['id']}:ready",
          "message": {"message_id": 5, "chat": {"id": int(ADMIN)}, "text": "🥡 Yeni sifariş"}}
    bot.handle_update(BIZ_ID, {"update_id": 2, "callback_query": cq})
    assert order["status"] == "ready"
    assert any("hazırdır" in t for t in texts_to(env, CUSTOMER))


def test_out_of_stock_order_rejected(env):
    env.responses += [
        tool_call_response("create_takeaway_order", {"items": [{"name": "Cheesecake"}], "pickup_time": "12:00"}),
        text_response("Hal-hazırda həmin məhsul stokda yoxdur"),
    ]
    bot.handle_update(BIZ_ID, msg_update(3, "bəli"))
    assert not env.db.get("takeaway_orders")
    assert "stokda yoxdur" in env.tool_results[0]


def test_non_admin_cannot_press_admin_button(env):
    env.db["takeaway_orders"] = [{"id": 1, "business_id": BIZ_ID, "status": "new", "customer_telegram_id": CUSTOMER}]
    cq = {"id": "cq2", "from": {"id": int(CUSTOMER)}, "data": "ord:1:cancelled", "message": {"chat": {"id": int(CUSTOMER)}}}
    bot.handle_update(BIZ_ID, {"update_id": 4, "callback_query": cq})
    assert env.db["takeaway_orders"][0]["status"] == "new"


def test_reservation_in_past_rejected_and_future_saved(env):
    past = core.now_local() - timedelta(days=1)
    future = core.now_local() + timedelta(days=2)
    env.responses += [
        tool_call_response("create_reservation", {"customer_name": "Aysel", "date": f"{past:%Y-%m-%d}", "time": "19:00", "guest_count": 2}),
        text_response("Bu vaxt keçib"),
        tool_call_response("create_reservation", {"customer_name": "Aysel", "date": f"{future:%Y-%m-%d}", "time": "19:00", "guest_count": 2}),
        text_response("Rezervasiya edildi"),
    ]
    bot.handle_update(BIZ_ID, msg_update(5, "bəli"))
    assert not env.db.get("reservations")
    bot.handle_update(BIZ_ID, msg_update(6, "bəli"))
    assert env.db["reservations"][0]["status"] == "confirmed"


def test_duplicate_update_processed_once(env):
    env.responses += [text_response("Salam!")]
    bot.handle_update(BIZ_ID, msg_update(7, "salam"))
    bot.handle_update(BIZ_ID, msg_update(7, "salam"))  # Telegram təkrar göndərib
    assert texts_to(env, CUSTOMER).count("Salam!") == 1


def test_human_takeover_and_admin_reply(env):
    env.responses += [
        tool_call_response("request_human_agent", {"reason": "şikayət"}),
        text_response("Admin tezliklə yazacaq"),
    ]
    bot.handle_update(BIZ_ID, msg_update(8, "adminlə danışmaq istəyirəm"))
    conv = env.db["conversations"][0]
    assert conv["is_human_takeover"] is True

    # Bot susur, mesaj adminə ötürülür (OpenAI çağırılmır — responses boşdur)
    bot.handle_update(BIZ_ID, msg_update(9, "kofe soyuq idi"))
    forwarded = [t for t in texts_to(env, ADMIN) if "kofe soyuq idi" in t][0]

    # Admin reply edir -> müştəriyə gedir
    bot.handle_update(BIZ_ID, msg_update(10, "Üzr istəyirik!", chat=ADMIN, reply_to_message={"text": forwarded}))
    assert "Üzr istəyirik!" in texts_to(env, CUSTOMER)
    assert conv["messages"][-1]["content"] == "Üzr istəyirik!"


def test_admin_api_requires_key(env):
    client = TestClient(main.app)
    assert client.get(f"/api/dashboard/{BIZ_ID}").status_code == 401
    r = client.get(f"/api/dashboard/{BIZ_ID}", headers={"X-API-Key": "test-admin-key"})
    assert r.status_code == 200 and "telegram_bot_token" not in r.json()["business"]
