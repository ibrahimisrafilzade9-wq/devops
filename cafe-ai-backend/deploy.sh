#!/usr/bin/env bash
# Ubuntu 22.04 / 24.04 serverdə quraşdırma və yeniləmə.
# İstifadə:  bash deploy.sh
set -euo pipefail
cd "$(dirname "$0")"

echo "==> 1/5 Docker yoxlanılır"
if ! command -v docker >/dev/null 2>&1; then
    sudo apt-get update
    sudo apt-get install -y docker.io docker-compose-v2
    sudo usermod -aG docker "$USER" || true
fi
# server yenidən başladıqda Docker (və konteynerlər) avtomatik qalxsın
sudo systemctl enable --now docker

echo "==> 2/5 .env yoxlanılır"
if [ ! -f .env ]; then
    cp .env.example .env
    echo "!! .env yaradıldı. Onu doldur (nano .env) və skripti yenidən işə sal."
    exit 1
fi
for v in SUPABASE_URL SUPABASE_SERVICE_ROLE_KEY OPENAI_API_KEY ADMIN_API_KEY TELEGRAM_WEBHOOK_SECRET DOMAIN PUBLIC_BASE_URL; do
    if ! grep -qE "^${v}=.+" .env; then
        echo "!! .env-də ${v} boşdur"; exit 1
    fi
done
chmod 600 .env

echo "==> 3/5 Firewall (80/443 açılır, UFW aktivdirsə)"
if command -v ufw >/dev/null 2>&1 && sudo ufw status | grep -q "Status: active"; then
    sudo ufw allow 80/tcp && sudo ufw allow 443/tcp
fi

echo "==> 4/5 Konteynerlər qurulur"
sudo docker compose up -d --build
sleep 8
sudo docker compose ps

echo "==> 5/5 Telegram webhook qurulur"
sudo docker compose exec -T api python -m scripts.set_webhook

echo
echo "Hazırdır. Loglar:  sudo docker compose logs -f api"
echo "Webhook vəziyyəti: sudo docker compose exec api python -m scripts.set_webhook --info"
