# Бэкап VPS

Начато: 2026-12-23. Статус: сделана инвентаризация, бэкапа пока нет.

## Открыто
- [ ] Выбрать место хранения (предложено: новый приватный репозиторий, архив шифрованный; вторая копия на Google Drive или телефон)
- [ ] Пароль шифрования: задаёт и хранит пользователь не на VPS
- [ ] Скрипт бэкапа и cron (раз в сутки)
- [ ] Инструкция восстановления и пробное восстановление

## Технические детали
- Диск: занято 17G из 45G.
- Что брать: код /opt/trading-bot, /opt/tg-notify, /opt/weather-tg, /opt/vps-agent, /opt/vps-github-bridge, /opt/dwd-fronts, weather-pipeline (без repo); юниты /etc/systemd/system; crontab root; /etc/vps-github-bridge; tg.env; базы sqlite; папки positions*.
- Не брать: venv, .git, cache, __pycache__, unified-monitoring-agent.
- Крупное: classic/book.db ~900 МБ, ob_wall7.db ~205 МБ, weather-pipeline cases ~560 МБ и testcases_synoptic ~530 МБ: решить, нужны ли.
- На VPS есть gpg; rclone нет. Базы копировать через sqlite backup API (python), сервисы не останавливая.
- В публичный репозиторий бэкап и секреты не класть.
