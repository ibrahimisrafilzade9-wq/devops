# Cafe AI Chatbot (Telegram + GPT-4o-mini + Supabase)

Kofeşop və restoranlar üçün Telegram AI köməkçisi:

- menyu, ünvan, iş saatları, allergen/pəhriz suallarına cavab verir;
- **masa rezervasiyasını avtomatik yaradır** (keçmiş tarix, böyük qrup və s. yoxlanılır);
- **özünlə apar sifarişi** qəbul edir. Məhsullar menyu ilə tutuşdurulur, stok yoxlanılır, **qiyməti server hesablayır**;
- yeni sifariş/rezervasiya adminin Telegram-ına inline düymələrlə gəlir (✅ Hazırdır / ❌ Ləğv et), müştəriyə avtomatik bildiriş gedir;
- müştəri canlı admin istəyəndə bot susur, mesajlar adminə ötürülür. Admin Telegram-da **reply** edərək və ya C# paneldən cavab verir;
- bir server bir neçə məkanı (hər birinin öz botu) idarə edə bilir.

**Bot:** `@<BOT_ADI>` *(təhvildən əvvəl doldurun)*

**Problem:** kiçik kofeşop və restoranlarda işçilər gün ərzində eyni sualları dəfələrlə cavablandırır ("menyuda nə var?", "harda yerləşirsiniz?"), rezervasiya və özünlə apar sifarişlərini telefonla qəbul edir. Bot bu işin əsas hissəsini 24/7 avtomatik görür, işçiyə yalnız hazır sifariş/rezervasiya bildirişi gəlir.

**Texnologiyalar:** Python 3.12, FastAPI, OpenAI gpt-4o-mini (function calling), Supabase (PostgreSQL), Telegram Bot API, Docker + docker-compose, Caddy (HTTPS), GitHub Actions, C# WinForms (admin panel).

## Arxitektura

```mermaid
flowchart LR
    C[👤 Müştəri<br/>Telegram app] --> TG[Telegram Bot API]
    A[🧑‍💼 Admin<br/>Telegram app] --> TG

    subgraph VM[Ubuntu VM]
        direction TB
        SD[systemd → Docker daemon<br/>reboot-da avtomatik başlayır]
        subgraph DC[docker-compose · restart: unless-stopped]
            CADDY[caddy konteyneri<br/>:80 / :443 HTTPS<br/>Let's Encrypt]
            API[api konteyneri<br/>FastAPI + uvicorn :8000]
        end
        SD --> DC
        CADDY -->|reverse proxy| API
    end

    TG -->|webhook POST + secret token| CADDY
    API -->|cavab, bildiriş, düymələr<br/>sendMessage| TG
    API -->|chat completions + tools| OAI[OpenAI API<br/>gpt-4o-mini]
    API <-->|REST, service_role key| SB[(Supabase<br/>PostgreSQL)]
    PANEL[C# WinForms<br/>admin panel] -->|HTTPS + X-API-Key| CADDY

    GH[GitHub repo] -->|push → Actions:<br/>test, docker build, SSH deploy| VM
```

**Proqramı nə işə salır?** Proqram daim işləyir. Telegram hər yeni mesajı webhook ilə VM-ə göndərir (event-driven), əl ilə başlatmaq lazım deyil. VM yenidən başlayanda systemd Docker-i qaldırır, Docker isə `restart: unless-stopped` siyasəti ilə hər iki konteyneri qaldırır.

**Bir mesajın yolu:** müştəri yazır → Telegram → Caddy (HTTPS) → FastAPI secret token-i yoxlayır, Telegram-a dərhal 200 qaytarır → fonda: Supabase-dən menyu və söhbət tarixçəsi oxunur → OpenAI-a göndərilir → model lazım olsa alət çağırır (rezervasiya, sifariş...) → nəticə bazaya yazılır → cavab müştəriyə, bildiriş adminə gedir.

## Tələblərə uyğunluq

| Tələb | Harada həll olunub |
|---|---|
| Kod GitHub-da | bu repo |
| Dockerfile / docker-compose | `Dockerfile`, `docker-compose.yml` |
| Daim işləyir, əl ilə başlatmaq yoxdur | webhook + `restart: unless-stopped` |
| VM restartında özü qalxır | `deploy.sh` içində `systemctl enable docker` + restart siyasəti |
| Nəticə bot mesajı kimi gəlir | müştəriyə cavablar, adminə sifariş/rezervasiya bildirişləri |
| Arxitektura diaqramı | yuxarıdakı diaqram |
| Sirlər Git-də deyil | `.env` → `.gitignore`, repoda yalnız `.env.example`. Bot token-ləri bazadadır |
| Xətada bot down olmur | hər update `try/except` içindədir; OpenAI/Telegram xətası müştəriyə "texniki problem" mesajı kimi qayıdır; konteyner çöksə Docker yenidən qaldırır; `HEALTHCHECK` var |
| Yalnız icazəlilər | Müştəri botu ictimai olmalıdır (istənilən müştəri yaza bilər), amma hər müştəri yalnız öz söhbətini görür. Şəxsi məlumatla işləyən hər şey qorunur: admin düymələri və bildirişləri yalnız `admin_chat_ids`-dəki Telegram ID-lərə gedir, başqası düyməni bassa "İcazəniz yoxdur" alır. Admin API `X-API-Key` tələb edir. Webhook yalnız Telegram-ın secret token-i ilə qəbul edilir. Supabase-də RLS aktivdir |
| Əlavə: CI/CD | `.github/workflows/ci.yml`: test → docker build → SSH ilə avtomatik deploy |
| Əlavə: düyməli menyu | `/start` inline menyusu (Menyu, Ünvan, Rezervasiya, Özünlə apar, Admin), adminə status düymələri |

## Komanda: kim nə edib

| Üzv | Etdiyi iş |
|---|---|
| *Ad Soyad* | *məs: backend, AI alətləri (`app/bot.py`, `app/tools.py`)* |
| *Ad Soyad* | *məs: Supabase sxemi, admin API (`sql/`, `app/admin_api.py`)* |
| *Ad Soyad* | *məs: Docker, VM, CI/CD (`Dockerfile`, `deploy.sh`, `.github/`)* |
| *Ad Soyad* | *məs: C# admin panel, təqdimat* |

| Fayl | Nə edir |
|---|---|
| `app/main.py` | Webhook (secret yoxlanışı, emal fonda) + `/health` |
| `app/bot.py` | AI söhbəti, alətlərin icrası, inline düymələr, admin takeover |
| `app/tools.py` | OpenAI function-calling alətləri |
| `app/menu_check.py` | Sifarişi menyu/stokla tutuşdurma, məbləğ hesabı |
| `app/admin_api.py` | C# panel üçün REST API (`X-API-Key`) |
| `sql/schema.sql` | Supabase cədvəlləri (təkrar işlədilə bilər) |
| `scripts/set_webhook.py` | Bütün botlar üçün webhook qurur |

## Lazım olan açarlar

| Açar | Haradan |
|---|---|
| `SUPABASE_URL`, `SUPABASE_SERVICE_ROLE_KEY` | Supabase → Project Settings → API |
| `OPENAI_API_KEY` | platform.openai.com → API keys |
| Bot token (hər məkan üçün) | Telegram → @BotFather → `/newbot`. `businesses.telegram_bot_token` sütununa yazılır, `.env`-ə yox |
| `ADMIN_API_KEY`, `TELEGRAM_WEBHOOK_SECRET` | Özün yarat: `openssl rand -hex 32` |
| `DOMAIN` | Serverə yönəlmiş domen, yoxdursa `IP-tirelə.sslip.io` |

Postgres connection string (şifrə ilə) bot üçün **lazım deyil**.

## Quraşdırma

1. **Supabase:** SQL Editor → `sql/schema.sql` → Run. Sonra məkanı əlavə et (faylın sonundakı nümunə `insert`) və menyu məhsullarını daxil et.
2. **Server (Ubuntu 22.04/24.04):**
   ```bash
   git clone <repo> cafe-ai-backend && cd cafe-ai-backend
   cp .env.example .env && nano .env      # açarları yaz
   bash deploy.sh
   ```
   Skript Docker-i qurur, konteynerləri qaldırır və webhook-u təyin edir. `restart: unless-stopped` və `systemctl enable docker` sayəsində server reboot olanda bot özü qalxır.
3. **Admin təyini:** admin bota `/myid` yazır, çıxan ID-ni `businesses.admin_chat_ids` massivinə əlavə et (və ya `PATCH /api/business/{id}` ilə `{"admin_chat_ids": ["123"]}`). Admin düymələri yalnız bu ID-lərə işləyir.
4. Bota `/start` yaz və yoxla.

## Admin API (C# panel üçün)

Hər sorğuya header əlavə et: `X-API-Key: <ADMIN_API_KEY>`

```csharp
http.DefaultRequestHeaders.Add("X-API-Key", apiKey);   // HttpClient yaradılan yerdə
```

| Metod | Yol | Qeyd |
|---|---|---|
| GET | `/api/dashboard/{business_id}` | hamısı bir sorğuda (bot token qaytarılmır) |
| PATCH | `/api/orders/{id}/status` | `ready` / `cancelled` müştəriyə bildiriş göndərir; `completed` səssizdir |
| PATCH | `/api/reservations/{id}/status` | `confirmed` / `cancelled` müştəriyə bildiriş göndərir |
| POST / PATCH / DELETE | `/api/menu`, `/api/menu/{id}` | menyu idarəsi |
| PATCH | `/api/conversations/{id}/takeover` | `false` olanda müştəriyə "bot yenidən aktivdir" gedir |
| POST | `/api/conversations/{id}/reply` | **yeni:** `{"text": "..."}` müştəriyə canlı cavab |
| PATCH | `/api/business/{id}` | parametrlər + `admin_chat_ids` |

## Faydalı əmrlər

```bash
sudo docker compose logs -f api                               # canlı loglar
sudo docker compose exec api python -m scripts.set_webhook --info
sudo docker compose up -d --build                              # kod yeniləndikdən sonra
```

## Testlər və CI/CD

`pytest -q` ilə Supabase/OpenAI/Telegram saxta obyektlərlə əvəz olunub. Sifariş, stok, rezervasiya, admin düymələri, takeover və API auth axınları test edilir.
`.github/workflows/ci.yml` hər push-da test və Docker build edir. `main`-ə push-da (SSH secrets varsa) serverə avtomatik deploy edir.
