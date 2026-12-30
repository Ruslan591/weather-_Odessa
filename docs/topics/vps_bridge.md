# Мост GitHub ↔ VPS (как Claude работает с сервером)

Прямого доступа с Claude к VPS нет (свои домены в allowlist недоступны на личных тарифах). Обходной канал: Claude пишет задачу в репозиторий, VPS по cron забирает, выполняет и пишет результат обратно. Исходный код: scripts/vps_github_bridge.py, установка: scripts/vps_github_bridge_install.sh, подробности и история: docs/topics/hosting_migration.md.

## Как пользоваться (Claude, через bash и api.github.com)
1. Записать data/vps_task.json через GitHub Contents API (PUT, нужен sha текущего файла): `{"task_id": "<уникальный>", "cmd": "<shell>", "timeout": <сек>}`.
2. Подождать: cron на VPS срабатывает раз в минуту (flock, один экземпляр). Опрашивать data/vps_result.json раз в ~15 с, пока `task_id` в результате не совпадёт с отправленным. Поля: returncode, stdout, stderr (последние 50 КБ), completed_at_utc.
3. Тот же task_id повторно не выполняется (хранится в /opt/vps-github-bridge/last_task_id.txt) — каждая задача с новым id.

## Правила
- В cmd только ASCII. Кириллица в cmd подвешивает задачу (результат не приходит). Русский текст держать в файлах.
- Мост запускает команду через sh (не bash): скрипты вызывать как `bash file` или `... | bash -s args`.
- Долгие команды: поставить timeout побольше; пока задача идёт, новые не стартуют.
- Токен GitHub на VPS лежит в /etc/vps-github-bridge/token; git-клон мост не использует.

## Классический бот на VPS
- Код: /opt/trading-bot/classic/, сервис classicbot (systemctl restart classicbot). Панели на сервере: 8091 (позиции классики, туннель -L 18091:localhost:8091), 18093 (графики с каналами классики, туннель -L 18093:localhost:18093; НЕ 8093: на 8093 другая, старая панель с самообновлением 30 с), 18094 (WF-сканер), 18095 (тест MACD). С самого VPS проверять через localhost:8091 / :8093.
- Клон репозитория на VPS: /opt/weather-pipeline/repo (git fetch работает, pull часто нет — «cannot lock ref»).
- Выкладка файлов: `cd /opt/weather-pipeline/repo && git show origin/main:scripts/deploy_classic_files.sh | bash -s classic_panel.py:<коммит_нового_файла> ...`. Скрипт берёт файл из объектов git, сверяет VPS с родительским коммитом (при расхождении пишет DIVERGED и файл не трогает), делает бэкап в /opt/trading-bot/classic/backup_*, компилирует, перезапускает classicbot и откатывается, если сервис не поднялся.
- Если DIVERGED: сравнить файл на VPS с версиями в git (diff), убедиться, что разница — только ещё не выложенные правки, затем вручную: бэкап, `git show <коммит>:bot/classic/<файл> > файл`, py_compile, затем запуск скрипта для остальных файлов (он перезапустит сервис).
- Проверка после выкладки: `curl -s localhost:8091/api/runs` (после рестарта первый расчёт идёт до минуты), для графика предложения: /api/prop_chart?run=&t_in=&side=.

## Пример (python, с локальной стороны Claude)
Функция run(task_id, cmd, timeout): PUT vps_task.json, затем опрос vps_result.json. Файл-помощник Claude создаёт заново каждую сессию (около 20 строк на urllib).

## Токен моста на VPS (заметка 2026-10-31)
- Файл /etc/vps-github-bridge/token читается построчно, нужна строка вида GITHUB_TOKEN=ghp_... (с префиксом). Голый токен без префикса мост не находит: в /var/log/vps-github-bridge.log RuntimeError «GITHUB_TOKEN не найден». Права файла 600, владелец root.
- Когда токен GitHub истекает, мост молча перестаёт отвечать (последний результат остаётся старым). Обновление делает пользователь из Termux на VPS: printf 'GITHUB_TOKEN=%s\n' 'НОВЫЙ' | sudo tee /etc/vps-github-bridge/token; проверка: ручной запуск sudo /opt/vps-github-bridge/venv/bin/python3 /opt/vps-github-bridge/vps_github_bridge.py (exit=0), затем свежий результат в data/vps_result.json. Запрос к публичному репозиторию без токена тоже даёт 200, для проверки токена брать api.github.com/user.
- Подключение: из Termux ssh -i ~/.ssh/oracle.key ubuntu@130.61.25.212 (на самом VPS этот ключ отсутствует, ssh на сервере с сервера не нужен).
- Долгие скрипты запускать в фоне (nohup ... &) и опрашивать файл результата; команда дольше ~300 секунд обрывается.

## Инцидент 2026-11-05: мост завис из-за невалидного UTF-8 в выводе
- Причина: в cmd команда `cut -c1-N` резала русский текст посреди буквы -> stdout невалидный UTF-8 -> в vps_github_bridge.py падал subprocess.run(...) с UnicodeDecodeError на КАЖДОМ запуске cron, результат не публиковался, задача не помечалась выполненной. Лечение: записать в vps_task.json НОВУЮ задачу (другой task_id) с чистым выводом, мост оживает сам.
- Правило: вывод команд пропускать через `| LC_ALL=C tr -cd '\11\12\40-\176'` (оставляет только ASCII), не использовать `cut -c`/`head -c` по строкам с кириллицей. Помощник Claude в сессии добавляет этот фильтр к каждой команде. Длинные команды в фоне, команды дольше ~300 с обрываются.

## Заметки 2026-11-09
- Мост запускает cmd через sh: конструкция `<(...)` (process substitution) не работает, задача падает с «Syntax error: "(" unexpected». Использовать временные файлы или `bash -c`.
- Дрейф: classic_panel.py на VPS содержал обработчик api_claude (прокси /api/claude к acct-api счетов afd/regr/combo, порты 18101-18103, и pos.snapshot) и маршрут /api/claude, которых не было в git, из-за чего deploy_classic_files.sh писал DIVERGED. Версия синхронизирована в git (коммит 516c409). Перед выкладкой файла всегда сравнивать VPS с родительским коммитом: `git show <commit>^:bot/classic/classic_panel.py | diff - /opt/trading-bot/classic/classic_panel.py`; если есть чужие правки, брать файл с VPS (кириллицу вытаскивать через `sed -n 'A,Bp' файл | base64 -w0`), накладывать правку и коммитить объединённый результат.
- Ручная выкладка при DIVERGED: бэкап в /opt/trading-bot/classic/backup_*, `git show <коммит>:bot/classic/<файл> > файл`, py_compile, systemctl restart classicbot, проверка is-active, откат из бэкапа при неудаче.

## Заметка 2026-11-16: задача может выполниться дважды
- Если после выполнения не удаётся записать data/vps_result.json (409: файл изменился между чтением и записью), задача не помечается выполненной и cron запускает её ещё раз. Выкладка scripts/deploy_ord_manage.sh так и сработала дважды (второй раз правки уже были, идемпотентный патч сказал ALREADY). Скрипты через мост писать идемпотентными.
- Фильтр ASCII ставить на ВЕСЬ вывод: `{ команды; } 2>&1 | LC_ALL=C tr -cd '\\11\\12\\40-\\176'`. Фильтр только на последней команде цепочки и `cut -c` по кириллице снова подвесили мост (результат пришёл после новой задачи). Heredoc внутри команды моста в одну строку не работает (синтаксическая ошибка, задача молча падает): использовать `python3 -c` или файл из репозитория.

## Заметка 2026-11-22: чтение данных с VPS и кэш raw
- Скрипт анализа класть в scripts/ и запускать через мост: `curl -s https://raw.githubusercontent.com/ruslan591/weather-_Odessa/main/scripts/<имя>.py | python3 -`. raw кэширует файл по пути минут на 5, параметр ?x= не помогает: после правки скрипта брать НОВОЕ имя файла.
- `git fetch` на VPS в клоне /opt/weather-pipeline/repo падает с «cannot lock ref», цепочку с && не строить на нём.
- shadow.json: items[] (168 на 22.11), статусы closed/filtered/taken/void/open; у новых теней позиция в it.p (entry, R_pct, r_mult, net_pct, reason, mfe_pct, mae_pct, fee_in/fee_tp, sw_hist, ext_hist), копия без правил it.pb, холостой прогон отфильтрованных it.cf, вариант it.var (A/B), показываемый номер it.sn.


## Инцидент 2026-11-30: пайплайны VPS не пушили сутки (токен)
- Симптом: сайт без обновлений SYNOP, BUFR, моделей Open-Meteo более суток; последний коммит weather-odessa-vps в 2026-11-30 00:00 UTC. Мост при этом работал (у него свой файл токена /etc/vps-github-bridge/token).
- Причина: /root/.git-credentials (credential.helper store в /root/.gitconfig, под root крутятся все cron-пайплайны) стал пустым, 0 байт, mtime 2026-11-30 00:02, при замене токена. В /var/log/vps-pipeline.log: `push attempt failed: could not read Username for 'https://github.com'`, коммиты копились локально (ahead N).
- Лечение: восстановить файл строкой `https://Ruslan591:<ТОКЕН>@github.com` (права 600) прямо на VPS из /etc/vps-github-bridge/token, без передачи токена через репозиторий. Проверка: `git ls-remote origin refs/heads/main` под root, затем свежие коммиты weather-odessa-vps (пошли через ~2 мин).
- При следующей замене токена обновлять ОБА места: /etc/vps-github-bridge/token (строка GITHUB_TOKEN=...) и /root/.git-credentials. /home/ubuntu/.git-credentials со старым токеном (30.09) не используется.
- Диагностика: `ls -la /root/.git-credentials` (размер 0 = проблема), `grep -c "could not read Username" /var/log/vps-pipeline.log`, `git log origin/main..HEAD`.

## Мост больше не падает на битом UTF-8 (2026-12-04)
- Корень проблемы с «кириллицей»: vps_github_bridge.py запускал команду через subprocess.run(..., text=True) со строгим декодированием вывода. Любой обрезанный посреди буквы русский текст (cut -c, tr -cd с октальными диапазонами) давал UnicodeDecodeError на каждом запуске cron, результат не публиковался, мост «молчал». Было дважды: раньше с cut, 04.12 с моим фильтром tr (простой ~10 минут).
- Исправлено: в вызов добавлены encoding="utf-8", errors="replace" (коммит ea148066). Битый байт теперь превращается в «�», задача выполняется. На VPS перед заменой сравнили рабочий файл /opt/vps-github-bridge/vps_github_bridge.py с репозиторием (отличалась только эта строка), бэкап vps_github_bridge.py.bak_1204. Проверено через сам мост задачей, печатающей `printf 'before-\320-after'`: returncode 0, вывод с «�».
- Остальные правила остаются: команду с кириллицей передавать через base64; вывод для чтения по-прежнему лучше пропускать через `| iconv -c -f UTF-8 -t UTF-8`, чтобы в результате не было «�».
- Если мост всё же замолчит: сначала проверить токен (api.github.com/user), затем записать новую задачу с другим task_id и чистым выводом.

## Две сессии одновременно (27.12)
- vps_task.json один на всех: задача другой сессии может затереть не выполненную свою. Перед записью проверять, что task_id в vps_task.json и vps_result.json совпадают (мост свободен), иначе ждать.

## Смена токена GitHub (проверено 30.12)
- Новый токен кладется в `/etc/vps-github-bridge/token` (мост, бэкап, dwd-fronts). Погодные конвейеры берут его из `/root/.git-credentials`: при отказе старого токена git стирает этот файл, и push молча встает («could not read Username» в /var/log/vps-*pipeline.log). Восстанавливать из файла моста, не передавая токен в задаче (репозиторий открытый).
- 30.12 восстановлено, коммиты конвейеров идут с 01:04 UTC (перерыв с ~22:50 UTC 29.12). Текущий токен действует до 28.01.2027.
