# Backup VPS

Начато: 2026-12-23. Статус: работает.

## Открыто
- [ ] Пользователь сохраняет у себя пароль: sudo cat /etc/vps-backup/pass
- [ ] Вторая копия на Google Drive: scripts/backup_to_drive.py в Termux (30.12; rclone со своим client ID, scope drive.file, папка VPS-backup; повторный запуск докачивает новое и убирает старое). Ждет настройки и первого запуска пользователем.
- [ ] Уведомление, если бэкап не прошёл
- [x] ~~При смене токена GitHub на VPS проверить, что бэкап проходит~~ (30.12: BACKUP OK 01:37 UTC с новым токеном)
- [x] ~~Место хранения, скрипт, cron, пробное восстановление, чистка~~

## Технические детали
- Приватный репозиторий ruslan591/vps-backup, файлы лежат в Releases.
- Скрипт: scripts/vps_backup.py, на VPS /opt/vps-backup/vps_backup.py (backup | verify). Cron root 01:30 UTC, журнал /var/log/vps-backup.log.
- Релиз daily-ДАТА: system (opt, etc, home, root), repo-local (файлы weather вне git), db (все базы и списки пакетов, cron). Хранится 7 последних.
- Релиз weather-full-ДАТА и ежедневные weather-inc-ДАТА: не удаляются, для восстановления нужны все по порядку.
- Шифрование gpg AES256, пароль в /etc/vps-backup/pass (в бэкап не входит).
- Не входят: venv, кэши, .git, unified-monitoring-agent, repo weather (он на GitHub).
- Токен берётся из /etc/vps-github-bridge/token: истёк токен, значит бэкап встал.

## Восстановление
1. Скачать файлы из Releases (daily последний, weather-full и все weather-inc).
2. gpg -d файл.tar.gz.gpg | tar xzf - -C /куда
3. Для weather-архивов: tar с ключом --listed-incremental=/dev/null, по порядку.
4. Базы лежат в db/opt/...; окружения ставятся заново по info/pip_*.txt.

## Проверено 2026-12-23
- Первый бэкап 1.8 ГБ загружен, скачан обратно и распакован; 12 баз прошли quick_check.
- Чистка: занято было 17 ГБ, стало 13 ГБ.
