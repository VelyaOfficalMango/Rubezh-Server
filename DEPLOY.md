# Деплой на app.onreza.ru — пошагово

Требуется любой VPS с Docker (Ubuntu 22.04/24.04, 2 vCPU / 2 ГБ RAM достаточно
для ~200–300 одновременных игроков; 1 ГБ — минимум для тестов).

## 1. DNS

В панели домена `onreza.ru` добавьте A-запись:

```
тип: A    имя: app    значение: <IP-вашего-VPS>    TTL: 3600
```

Проверьте: `nslookup app.onreza.ru` должен возвращать IP сервера.

## 2. Подготовка VPS

```bash
ssh root@<IP-вашего-VPS>

# docker + compose-плагин
curl -fsSL https://get.docker.com | sh
systemctl enable --now docker

# файрвол: только SSH + веб
ufw allow OpenSSH && ufw allow 80,443/tcp && ufw --force enable
```

## 3. Загрузка проекта

Скопируйте папку `rubezh-serve` на сервер (любой способ):

```bash
# с локальной машины:
scp -r rubezh-serve root@<IP-вашего-VPS>:/opt/
# либо: git clone <ваш-репозиторий> /opt/rubezh-serve
```

## 4. Запуск (вариант A — Caddy, рекомендую)

Caddy автоматически получает сертификат Let's Encrypt для `app.onreza.ru`
и проксирует WebSocket без ручных заголовков.

```bash
cd /opt/rubezh-serve
cp .env.example .env
docker compose up -d --build
```

Готово — игра доступна на **https://app.onreza.ru**.
Первый запуск подождёт выпуск сертификата (~30 секунд); следите:

```bash
docker compose logs -f caddy
```

## 4. Запуск (вариант B — nginx + certbot)

Если на хостинге уже стоит nginx:

```bash
apt install -y nginx certbot python3-certbot-nginx
cp nginx.conf.example /etc/nginx/sites-available/rubezh.conf
ln -s /etc/nginx/sites-available/rubezh.conf /etc/nginx/sites-enabled/
nginx -t && systemctl reload nginx
certbot --nginx -d app.onreza.ru

# сам сервер — без Caddy:
cd /opt/rubezh-serve
docker build -t rubezh-server .
docker run -d --name rubezh-server --restart unless-stopped \
  -p 127.0.0.1:8000:8000 -e RUBEZH_DOMAIN=app.onreza.ru rubezh-server
```

## 5. Проверка

```bash
curl https://app.onreza.ru/api/health    # {"ok":true,...}
curl https://app.onreza.ru/api/servers   # список комнат
```

Откройте `https://app.onreza.ru` в браузере → **«Паблики · Онлайн»** →
двойной клик по серверу. Чип с пингом в правом верхнем углу показывает RTT.

## 6. Эксплуатация

```bash
# логи
docker compose logs -f rubezh

# рестарт после правок
docker compose up -d --build

# статистика комнат/игроков
watch -n2 'curl -s https://app.onreza.ru/api/stats | python3 -m json.tool'
```

Мониторинг: `/api/health` для uptime-проверок (UptimeRobot и т.п.),
`/api/stats` — метрики комнат.

## Тонкая настройка

Все параметры — в `.env` (частота тиков, размер лобби, лимиты).
После изменения: `docker compose up -d` (пересоздаёт контейнер с новыми env).

## Возможные проблемы

| Симптом | Решение |
|---|---|
| Caddy: `timeout during ACME challenge` | DNS ещё не обновился / порты 80/443 закрыты — `ufw allow 80,443/tcp` |
| WS обрывается каждые ~20 с | Между клиентом и сервером прокси без WS-апгрейда; используйте приложенный nginx.conf.example (секция `/ws`) или Caddy |
| Высокий пинг в игре | Проверьте регион VPS; включите HTTP/3 (уже включён в Caddyfile) |
| `curl /api/health` молчит | `docker compose ps` + `docker compose logs rubezh` — контейнер должен быть `healthy` |
