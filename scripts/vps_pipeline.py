#!/usr/bin/env python3
"""
vps_pipeline.py — версия full_pipeline для постоянного VPS (не GitHub Actions).

Основано на scripts/gh_pipeline.py (облачный дирижёр для GH Actions).
Логика идентична, отличия:
  1. BASE_DIR — постоянный shallow-клон на диске VPS
     (/opt/weather-pipeline/repo), а не эфемерный checkout раннера.
  2. В начале КАЖДОГО цикла — обязательная синхронизация с origin:
     git fetch origin main --depth 1 && git reset --hard origin/main.
     Причина: пока full_pipeline.yml в GitHub Actions не отключён, оба
     писателя (VPS и GH Actions) пушат в один и тот же main. Без
     ресинхронизации в начале цикла VPS рискует стартовать со стейлового
     HEAD и потом получать rejected push. reset --hard безопасен именно
     ЗДЕСЬ (до вычислений), т.к. никаких ещё не закоммиченных изменений
     на этом этапе нет.
  3. git_push_history() уже содержал retry с fetch+rebase (без force) —
     этот механизм остаётся как есть и подстраховывает на случай, если
     GH Actions запушит что-то ПОСЛЕ старта текущего цикла VPS (rebase
     переносит коммит VPS поверх свежего HEAD).
  4. Запускается через cron на VPS (не workflow_dispatch), см.
     vps_pipeline_install.md / crontab на сервере.

Пока работает ПАРАЛЛЕЛЬНО с full_pipeline.yml в GH Actions (этап
тестирования). full_pipeline.yml отключается только после нескольких
стабильных циклов VPS без конфликтов push.
"""

import json
import os
import re
import subprocess
import sys
import time as _time
import urllib.error
import urllib.request
from datetime import datetime, timezone

import open_meteo_guard as _om_guard
import open_meteo_request_log as _om_log

# ── конфиг ────────────────────────────────────────────────────────────────────
BASE_DIR     = "/opt/weather-pipeline/repo"
HISTORY_FILE = os.path.join(BASE_DIR, "data", "model_runs_history.json")
LOG_DIR      = os.path.join(BASE_DIR, "logs")
MAX_ENTRIES  = 60

AI_QUEUE_FILE = os.path.join(BASE_DIR, "data", "_ai_pending_models.json")

PYTHON       = sys.executable
SCRIPTS_DIR  = os.path.join(BASE_DIR, "scripts")

# [РАСШИРЕНО 2026-09-12, OPEN_METEO_PER_MODEL_UPDATE_ARCHITECTURE_001, GPT
# APPROVED] icon_global/gem_global добавлены как due-gated tracked модели —
# см. подробный комментарий у _ID_TO_HISTORY_LABEL в update.py про
# подтверждённые живыми запросами metaId и известную проблему со staleness
# cmc_gem_gdps (для gem_global HTTP 200, но данные не обновляются с мая
# 2026 — due-check по ней будет "due" каждый цикл, это ожидаемо и не
# исправлялось намеренно, п.10 задачи "due-gate не менять без необходимости").
MODELS = [
    {"id": "ecmwf_ifs",                     "metaId": "ecmwf_ifs025",                   "label": "ECMWF IFS"},
    {"id": "icon_eu",                        "metaId": "dwd_icon_eu_native",                    "label": "ICON EU"},
    {"id": "icon_global",                    "metaId": "dwd_icon_global_native",                       "label": "ICON Global"},
    {"id": "ukmo_global_deterministic_10km", "metaId": "ukmo_global_deterministic_10km", "label": "UKMO"},
    {"id": "meteofrance_arpege_europe",      "metaId": "meteofrance_arpege_europe",      "label": "Arpège"},
    {"id": "gfs_global",                     "metaId": "ncep_gfs013",                    "label": "GFS"},
    {"id": "gem_global",                     "metaId": "cmc_gem_gdps_15km",                   "label": "GEM Global"},
    {"id": "cma_grapes_global",              "metaId": "cma_grapes_global",              "label": "GRAPES"},
]

OPEN_METEO_META = "https://api.open-meteo.com/data/{metaId}/static/meta.json"
TIMEOUT = 15

# ── вспомогательные ───────────────────────────────────────────────────────────

def now_utc_iso():
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")

def ts_to_iso(unix_ts):
    return datetime.fromtimestamp(unix_ts, tz=timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")

def iso_to_local(iso_str):
    try:
        dt = datetime.strptime(iso_str, "%Y-%m-%dT%H:%M:%SZ").replace(tzinfo=timezone.utc)
        return dt.astimezone().strftime("%d.%m %H:%M")
    except Exception:
        return iso_str

def age_str(iso_str):
    try:
        dt = datetime.strptime(iso_str, "%Y-%m-%dT%H:%M:%SZ").replace(tzinfo=timezone.utc)
        hours = (datetime.now(timezone.utc) - dt).total_seconds() / 3600
        if hours < 1:
            return f"{int(hours*60)}м назад"
        return f"{hours:.1f}ч назад"
    except Exception:
        return ""

# ── синхронизация репозитория (НОВОЕ для VPS-версии) ──────────────────────────

def _preserve_unpushed_local_commits():
    """[ДОБАВЛЕНО 2026-09-14, ROOT CAUSE ORPHANED OBJECTS v2, GPT APPROVED]
    Вызывается из sync_repo() ПОСЛЕ fetch, ДО checkout -B/reset --hard —
    если у HEAD есть коммиты, которых нет в origin/main (типичный случай:
    предыдущий цикл сделал git commit, но push не прошёл 3 раза подряд —
    см. "push failed after 3 attempts" в логах), пытаемся их сохранить,
    прежде чем sync_repo() переставит ref main и сделает их недостижимыми.

    GPT REQUEST CHANGES 2026-09-14, пункт 1: после успешного push НЕ
    считаем автоматически, что origin/main теперь совпадает с локальным
    состоянием — делаем повторный fetch и заново считаем rev-list, прежде
    чем сообщить об успехе caller'у.

    Семантика "-X theirs" для git rebase (эмпирически проверено на
    тестовом репозитории 2026-09-14): при конфликте побеждает
    РЕПЛЕИРУЕМЫЙ коммит, т.е. НАШ локальный — origin/main используется
    только как новая база. Тот же принцип, что уже используется в
    git_push_history() для этих же идемпотентно пересчитываемых файлов.

    Force-push НЕ используется. Backup branch/tag НЕ создаётся.
    Возвращает True, только если ПОДТВЕРЖДЕНО (повторным rev-list после
    повторного fetch), что HEAD полностью содержится в origin/main —
    тогда caller может безопасно делать checkout -B/reset. Возвращает
    False во всех остальных случаях — caller НЕ ДОЛЖЕН трогать ref.
    """
    _delays = [10, 20]
    for _attempt in range(3):
        push = subprocess.run(
            ["git", "-C", BASE_DIR, "push", "origin", "HEAD:main"],
            capture_output=True, text=True, timeout=60)
        if push.returncode == 0:
            refetch = subprocess.run(
                ["git", "-C", BASE_DIR, "fetch", "origin", "main", "--depth", "30",
                 "--update-shallow"],
                capture_output=True, text=True, timeout=60)
            if refetch.returncode != 0:
                print(f"  [WARN] preserve: re-fetch после push упал: "
                      f"{refetch.stderr.strip()}")
                return False
            recheck = subprocess.run(
                ["git", "-C", BASE_DIR, "rev-list", "--count", "origin/main..HEAD"],
                capture_output=True, text=True, timeout=15)
            if recheck.returncode != 0:
                print(f"  [WARN] preserve: повторный rev-list упал после push: "
                      f"{recheck.stderr.strip()}")
                return False
            remaining = int(recheck.stdout.strip() or "0")
            if remaining > 0:
                print(f"  [WARN] preserve: после push всё ещё {remaining} "
                      f"local-only коммит(ов) — не подтверждено, ref не трогаю")
                return False
            print(f"  [UNPUSHED_COMMITS_PRESERVED] сохранено и подтверждено "
                  f"(attempt {_attempt+1})")
            return True

        err = push.stderr.strip()
        print(f"  [WARN] preserve: push attempt {_attempt+1} failed: {err}")
        if _attempt < 2:
            _time.sleep(_delays[_attempt])
            subprocess.run(
                # [ИЗМЕНЕНО 2026-09-17] --depth 1 → 30: реально наблюдался
                # дедлок 17.09.2026, когда rebase двух коммитов с НЕПЕРЕСЕКАЮ-
                # ЩИМИСЯ файлами (marine_history.json локально vs
                # ai_schedule.json в origin) репортил "конфликт" — на глубине
                # 1 git не может вычислить настоящий merge-base. depth=30 даёт
                # достаточный запас при типичном темпе коммитов (см. также
                # git_push_history()/git_push_ai()/git_push_satellite()).
                ["git", "-C", BASE_DIR, "fetch", "origin", "main", "--depth", "30",
                 "--update-shallow"],
                capture_output=True, timeout=60)
            rebase = subprocess.run(
                ["git", "-C", BASE_DIR, "rebase", "origin/main"],
                capture_output=True, text=True, timeout=60)
            if rebase.returncode != 0:
                print(f"  [WARN] preserve: rebase не прошёл (конфликт): "
                      f"{rebase.stderr.strip()[:200]} — abort, ref не трогаю")
                subprocess.run(["git", "-C", BASE_DIR, "rebase", "--abort"],
                               capture_output=True, timeout=15)
                return False
    return False


def sync_repo():
    """Обязательная ресинхронизация в начале КАЖДОГО цикла — см. docstring.

    ВАЖНО (найдено 27.08.2026): `git reset --hard origin/main` НЕ гарантирует,
    что HEAD прикреплён к локальной ветке main. Если HEAD хоть раз "отвязался"
    (detached) — например, из-за прерванного `git rebase`/`stash pop` где-то
    в update_local.py — reset --hard просто двигает detached HEAD дальше,
    оставляя его detached навсегда. Итог: `git push` начинает падать со
    `fatal: You are not currently on a branch` на ВСЕХ трёх retry-попытках
    (наблюдалось: 16 из 20 циклов подряд потеряли push). Заодно
    `git stash` внутри update_local.py в detached-состоянии создаёт записи
    "WIP on (no branch)", которые не удаляются автоматически и копятся.

    Фикс: `git checkout -B main origin/main` вместо reset --hard — эта
    команда идемпотентно (пере)создаёт локальную ветку main и переключает
    на неё HEAD, гарантируя attached-состояние независимо от того, что было
    раньше.

    ВТОРАЯ НАХОДКА (27.08.2026, тот же день): `checkout -B` сам по себе
    требует ЧИСТОГО индекса — если предыдущий цикл закончился с unmerged-
    записями (сорванный `git stash pop`/rebase где-то в update_local.py),
    checkout падает с `error: you need to resolve your current index first`,
    sync_repo() возвращает False, и весь цикл пропускается ОДНОЙ строкой
    в лог, ничего не почистив. Конфликт остаётся — следующий цикл падает
    ровно так же. Итог: пайплайн молчал 5+ часов подряд (17:15-17:30),
    хотя cron исправно стрелял каждые 15 минут — просто каждый раз падал
    почти мгновенно на этом шаге, и `ensure_repo_healthy()` (см. ниже),
    вызываемая только из git_push_history(), даже не успевала отработать,
    потому что до неё сам sync_repo() уже возвращал False.

    Поэтому самолечение (abort rebase/merge + сброс индекса) теперь стоит
    ЗДЕСЬ, до checkout -B — а не только в git_push_history().

    [ДОБАВЛЕНО 2026-09-14, ROOT CAUSE ORPHANED OBJECTS] Вся секция ниже
    теперь выполняется ПОД GIT_LOCK_FILE (тем же, что раньше защищал
    только add/commit/push). Раньше checkout -B здесь двигал ref main БЕЗ
    лока — если в этот момент ДРУГОЙ VPS-процесс (satellite/ai) уже сделал
    свой git commit (под локом), но ещё не успел git push, этот
    checkout -B молча переставлял main на origin/main, и локальный коммит
    другого процесса терял единственную ссылку на себя — это и было
    основным источником orphaned commits/trees/blobs (см. GPT REQUEST
    CHANGES 2026-09-14, docs/ai/AI_DISCUSSION.md). Fail-closed: если лок
    не получен за GIT_LOCK_TIMEOUT_SEC — НЕ выполняем НИ ОДНОЙ git-команды
    и пропускаем цикл; прежний fallback "продолжаю без лока" убран
    намеренно, именно он и обеспечивал гонку.
    """
    lock_fd = acquire_git_lock()
    if lock_fd is None:
        print("  [GIT_LOCK_TIMEOUT] sync_repo: лок не получен — "
              "git-секция пропущена, цикл повторится в следующий раз")
        return False
    try:
        # Самолечение ДО checkout -B: чистим любой мусор, оставленный
        # предыдущим циклом, иначе checkout -B откажется работать.
        subprocess.run(["git", "-C", BASE_DIR, "rebase", "--abort"],
                       capture_output=True, text=True, timeout=15)
        subprocess.run(["git", "-C", BASE_DIR, "merge", "--abort"],
                       capture_output=True, text=True, timeout=15)
        subprocess.run(["git", "-C", BASE_DIR, "cherry-pick", "--abort"],
                       capture_output=True, text=True, timeout=15)

        # НАХОДКА (27.08.2026, поздний вечер): `reset --mixed HEAD` НЕ всегда
        # убирает unmerged-записи (UU) из индекса — если процесс был прерван
        # (например, cron убил зависший rebase) ДО того, как git успел
        # записать полное состояние конфликта, `.git/rebase-merge` может
        # остаться на диске в частично валидном виде, из-за чего `rebase
        # --abort`/`merge --abort` тихо завершаются с ошибкой и НИЧЕГО не
        # чистят, а `reset --mixed` не трогает stage 1/2/3 записи в индексе,
        # если git всё ещё считает репозиторий "в процессе rebase".
        # Наблюдалось: 3 цикла подряд получали одну и ту же ошибку
        # "you need to resolve your current index first" несмотря на
        # предыдущую версию самолечения. Единственное, что реально помогло —
        # ручное удаление .git/rebase-merge и т.п. НАПРЯМУЮ с диска плюс
        # `reset --hard` (не --mixed). Делаем то же самое автоматически:
        for _leftover in ("rebase-merge", "rebase-apply"):
            _p = os.path.join(BASE_DIR, ".git", _leftover)
            if os.path.isdir(_p):
                import shutil as _shutil
                _shutil.rmtree(_p, ignore_errors=True)
        for _leftover in ("MERGE_HEAD", "MERGE_MSG", "CHERRY_PICK_HEAD", "AUTO_MERGE"):
            _p = os.path.join(BASE_DIR, ".git", _leftover)
            if os.path.isfile(_p):
                try:
                    os.remove(_p)
                except OSError:
                    pass
        # НАХОДКА (28.08.2026, вечер): `.git/shallow.lock` (и другие *.lock —
        # index.lock, HEAD.lock, config.lock) — это ВНУТРЕННИЙ git-лок для
        # конкретной операции (fetch/commit/etc), НЕ путать с нашим
        # /tmp/vps_pipeline.lock (flock на уровне процесса). Если git-процесс
        # был прерван на середине операции (напр. столкнулся с ручной
        # отладочной командой в этой же рабочей директории), файл-лок
        # остаётся навсегда и блокирует ЛЮБОЙ следующий `git fetch` кодом
        # ошибки 128 ("Unable to create ... File exists"). В отличие от
        # unmerged-индекса это не даёт вообще никакой ошибки в основном теле
        # цикла — просто тихо роняет sync_repo() на fetch ещё ДО того, как
        # успевает попасть в лог что-то кроме "sync_repo failed". Наблюдалось:
        # пайплайн продолжал работать на СТАРОЙ версии кода несколько часов,
        # потому что каждый checkout -B срывался на fetch раньше, чем успевал
        # подтянуть новый скрипт с GitHub.
        for _lockname in ("shallow.lock", "index.lock", "HEAD.lock", "config.lock"):
            _p = os.path.join(BASE_DIR, ".git", _lockname)
            if os.path.isfile(_p):
                try:
                    os.remove(_p)
                    print(f"  [WARN] удалён зависший .git/{_lockname}")
                except OSError:
                    pass
        # reset --hard (не --mixed!) — единственное, что гарантированно
        # убирает unmerged (UU) записи из индекса в этом сценарии.
        subprocess.run(["git", "-C", BASE_DIR, "reset", "--hard", "HEAD"],
                       capture_output=True, text=True, timeout=15)

        fetch = subprocess.run(
            ["git", "-C", BASE_DIR, "fetch", "origin", "main", "--depth", "30",
             "--update-shallow"],
            capture_output=True, text=True, timeout=60)
        if fetch.returncode != 0:
            print(f"  [WARN] git fetch failed: {fetch.stderr.strip()}")
            return False

        # [ДОБАВЛЕНО 2026-09-14, ROOT CAUSE ORPHANED OBJECTS v2, GPT APPROVED]
        # ДО checkout -B — проверяем, нет ли у HEAD коммитов, отсутствующих
        # в origin/main (типично: прошлый цикл закоммитил, но push не
        # прошёл 3 раза). Если такие коммиты есть — checkout -B/reset
        # запрещены, пока они не подтверждённо доставлены в origin.
        rev = subprocess.run(
            ["git", "-C", BASE_DIR, "rev-list", "--count", "origin/main..HEAD"],
            capture_output=True, text=True, timeout=15)
        if rev.returncode != 0:
            print(f"  [SYNC_ABORTED_SHALLOW_ERROR] rev-list origin/main..HEAD "
                  f"упал: {rev.stderr.strip()} — ref не трогаю, цикл пропущен")
            return False
        local_only = int(rev.stdout.strip() or "0")
        if local_only > 0:
            print(f"  [UNPUSHED_COMMITS_DETECTED] {local_only} локальных "
                  f"коммит(ов) отсутствуют в origin/main — пробую сохранить "
                  f"перед checkout -B")
            if not _preserve_unpushed_local_commits():
                print("  [UNPUSHED_COMMIT_RETAINED] не удалось подтверждённо "
                      "запушить — ref НЕ трогаю, цикл пропущен")
                return False

        was_detached = subprocess.run(
            ["git", "-C", BASE_DIR, "symbolic-ref", "-q", "HEAD"],
            capture_output=True, text=True, timeout=10).returncode != 0

        checkout = subprocess.run(
            ["git", "-C", BASE_DIR, "checkout", "-B", "main", "origin/main"],
            capture_output=True, text=True, timeout=30)
        if checkout.returncode != 0:
            # Крайний случай: даже после чистки checkout не прошёл.
            # Форсируем через reset --hard как последнюю линию защиты,
            # чтобы цикл НЕ пропускался молча (см. находку выше).
            print(f"  [WARN] git checkout -B main failed: {checkout.stderr.strip()}"
                  f" — форсирую reset --hard")
            subprocess.run(["git", "-C", BASE_DIR, "reset", "--hard", "origin/main"],
                           capture_output=True, text=True, timeout=30)
            checkout2 = subprocess.run(
                ["git", "-C", BASE_DIR, "checkout", "-B", "main", "origin/main"],
                capture_output=True, text=True, timeout=30)
            if checkout2.returncode != 0:
                print(f"  [WARN] checkout -B всё ещё падает: {checkout2.stderr.strip()}")
                return False

        if was_detached:
            print("  [WARN] HEAD был detached — переприкреплён к main")

        # Защита от накопления осиротевших stash-записей (см. докстринг).
        # Дропаем всё, что скопилось: свежие данные всё равно пересчитываются
        # заново каждым циклом, восстанавливать устаревший stash смысла нет.
        stash_list = subprocess.run(
            ["git", "-C", BASE_DIR, "stash", "list"],
            capture_output=True, text=True, timeout=10)
        if stash_list.stdout.strip():
            n = len(stash_list.stdout.strip().splitlines())
            subprocess.run(
                ["git", "-C", BASE_DIR, "stash", "clear"],
                capture_output=True, text=True, timeout=10)
            print(f"  [WARN] очищено {n} осиротевших stash-записей")

        print("  ✓ repo synced with origin/main")
        return True
    except Exception as e:
        print(f"  [WARN] sync_repo error: {e}")
        return False
    finally:
        release_git_lock(lock_fd)

# ── загрузка/сохранение истории ───────────────────────────────────────────────

def load_history():
    if os.path.exists(HISTORY_FILE):
        try:
            with open(HISTORY_FILE, "r", encoding="utf-8") as f:
                return json.load(f)
        except Exception as e:
            print(f"[WARN] Не удалось прочитать историю: {e}")
    return {}

def save_history(history):
    os.makedirs(os.path.dirname(HISTORY_FILE), exist_ok=True)
    with open(HISTORY_FILE, "w", encoding="utf-8") as f:
        json.dump(history, f, ensure_ascii=False, indent=2)

# ── планирование проверки моделей без дрейфа (ДОБАВЛЕНО 29.08.2026) ──────────
#
# Раньше: слепой опрос всех 6 моделей КАЖДЫЙ цикл (*/15) — сеть дешёвая, но
# "короткий путь" (update_local --no-fill + push) на "ничего нового" тоже
# гонялся каждый цикл вхолостую весь день.
#
# Обсуждение 29.08.2026: пробовали "next_expected = next_expected_прошлый +
# interval" — отклонено (Руслан): при нестабильных задержках источника такая
# схема накапливает дрейф и рано или поздно пропускает реальный прогон.
# Итоговая схема: next_expected пересчитывается КАЖДЫЙ раз от последнего
# РЕАЛЬНОГО прочитанного значения (last_run_time + update_interval_seconds
# из meta.json), никогда не строится поверх своего же прошлого прогноза —
# дрейф структурно невозможен. До next_expected — тишина (даже сети не
# трогаем, чтение чисто локальное). После — стучим на каждом тике БЕЗ
# дедлайна, до факта обнаружения: пропуска целого прогона быть не может,
# только задержка детекта на величину такта cron.
NEXT_EXPECTED_FILE = os.path.join(BASE_DIR, "data", "model_next_expected.json")
# ВАЖНО: этот файл НАМЕРЕННО НЕ добавлен в _candidates git_push_history() —
# чисто локальное состояние планировщика этого конкретного VPS, менять его
# на каждой "due"-проверке (а это происходит для какой-нибудь из 6 моделей
# почти на каждом цикле) и коммитить в git означало бы плодить ту же
# бесполезную частоту коммитов, которую весь этот пересмотр расписания и
# призван убрать. Риск отсутствия в git: после полного передеплоя VPS с
# нуля файла не будет — тогда все модели просто считаются "due" немедленно
# (безопасный дефолт, см. `due = True` при отсутствии записи), схема
# самовосстанавливается за один цикл.
DEFAULT_INTERVAL_SEC = 6 * 3600      # если meta.json не отдал update_interval_seconds

# [ДОБАВЛЕНО 2026-09-08] Паспортный update_interval_seconds — это НОМИНАЛ,
# реальная задержка публикации плавает и бывает заметно короче. Проверено
# по полному дню истории (06.09.2026, все 6 моделей): минимальный реальный
# интервал у ICON EU — 127 мин против паспортных 180 (т.е. -29%), у
# остальных 5 моделей отклонение 0-17%. Без запаса next_expected = last+
# interval рискует "проспать" ранний прогон, если СЛЕДУЮЩИЙ (тоже ранний)
# выйдет раньше запланированной проверки — тогда он молча теряется из
# model_runs_history.json (не ошибка, а тихий пропуск). 30% запаса
# перекрывает худший наблюдённый случай (ICON EU) с небольшим допуском,
# для остальных моделей — щедро. Стоимость — несколько лишних лёгких
# meta.json-проверок на прогон, это копейки на фоне бюджета (см. разбор
# запросов/сутки в чате 2026-09-08).
SCHEDULE_MARGIN_FRACTION = 0.30
RETRY_ON_FETCH_FAIL_SEC = 5 * 60     # сеть недоступна прямо на "due"-тике — не ждать полный интервал

# [ДОБАВЛЕНО 2026-09-12, GPT review OPEN_METEO_PER_MODEL_UPDATE_ARCHITECTURE_001,
# REQUEST CHANGES] Общий backoff для permanently/долго stale meta.json. Раньше
# при is_same_run next_expected пересчитывался ОТ last_run (см. докстринг ниже
# у блока "без дедлайна") — для здоровой модели это правильно: активный
# 5-минутный опрос вблизи ожидаемого времени публикации, пока не появится
# новый прогон. Но если модель не публикует новых прогонов ВООБЩЕ (найдено на
# GEM Global/cmc_gem_gdps — HTTP 200, но run_time не менялся с мая 2026),
# next_expected навсегда остаётся в прошлом → due=True КАЖДЫЙ цикл бессрочно.
# Правило общее для любой модели: если модель просрочена больше чем в
# STALE_BACKOFF_MULTIPLIER раз от своего собственного интервала — считаем её
# "надолго зависшей" и переходим на редкие перепроверки STALE_RECHECK_SEC
# вместо каждых 5 минут. Для нормальной модели, отставшей на часы (типичная
# задержка публикации), порог (обычно десятки часов) не срабатывает — активный
# 5-минутный опрос вблизи due остаётся как есть, обнаружение нового run не
# задерживается.
STALE_BACKOFF_MULTIPLIER = 3
STALE_RECHECK_SEC = 6 * 3600

# [ДОБАВЛЕНО 2026-09-13, TASK OPEN_METEO_DISCOVERY_BACKOFF_001, GPT APPROVE]
# Промежуточный уровень backoff между "активный 5-минутный опрос" (выше) и
# "признали stale" (STALE_BACKOFF_MULTIPLIER/STALE_RECHECK_SEC выше). Раньше
# ЗДОРОВАЯ, но ещё не stale модель опрашивалась КАЖДЫЙ cron-тик (5 мин) всё
# время между "уже пора" и порогом stale (до 3×interval — часы). Инцидент
# 13.09.2026 (docs/ai/OPEN_METEO_DISCOVERY_BACKOFF_001.md): этот фоновый
# discovery-трафик (оценка ~700-800 запросов/сутки) — часть причины серии
# HTTP 429. Прогрессия: 5 → 10 → 20 → 40 → 60 мин (счётчик подряд
# "due, но run не изменился" на каждую модель), сброс к началу шкалы при
# обнаружении нового run (is_same_run=False) или при входе в stale-режим.
# Потолок 60 мин держится до срабатывания STALE_BACKOFF_MULTIPLIER — сама
# stale-логика не меняется.
DISCOVERY_BACKOFF_SCHEDULE_MIN = [5, 10, 20, 40, 60]


def load_next_expected():
    if os.path.exists(NEXT_EXPECTED_FILE):
        try:
            with open(NEXT_EXPECTED_FILE, "r", encoding="utf-8") as f:
                return json.load(f)
        except Exception:
            pass
    return {}


def save_next_expected(state):
    try:
        with open(NEXT_EXPECTED_FILE, "w", encoding="utf-8") as f:
            json.dump(state, f, ensure_ascii=False, indent=2)
    except Exception as e:
        print(f"  [WARN] не удалось сохранить {NEXT_EXPECTED_FILE}: {e}")


def is_pws_window(now_dt):
    """PWS-окно: минута часа 0–6 включительно (данные приходят к началу
    часа). Согласовано 29.08.2026."""
    return 0 <= now_dt.minute <= 6


SYNOP_HOURS_UTC = {0, 3, 6, 9, 12, 15, 18, 21}


def is_synop_window(now_dt):
    """SYNOP-окно: час ∈ {0,3,6,9,12,15,18,21} UTC (именно UTC — обычные
    синоптические сроки), минута 11–21 включительно (публикация ogimet
    обычно hh:10–hh:20, окно чуть шире для запаса). Согласовано 29.08.2026."""
    return now_dt.hour in SYNOP_HOURS_UTC and 11 <= now_dt.minute <= 21


BUFR_HOURS_UTC = {3, 9, 15, 21}


def is_bufr_window(now_dt):
    """[ДОБАВЛЕНО 06.10.2026] BUFR-окно: сроки 03/09/15/21 UTC (других BUFR у
    центра UKMS на ogimet нет), минуты 25–35. Файлы ogimet стабильно
    собираются из GTS в hh:21–22 (наблюдалось 03:22, 09:21, 15:22, 21:21);
    окно после этого + запас на повторы (цикл ~5 мин). Вторая часть окна
    hh:55–59 нужна для запоздавших файлов (RRx приходят в hh:37 и hh:52).
    SYNOP-окно hh:11–21 не меняется — оно для SYNOP и снимка ансамбля."""
    return now_dt.hour in BUFR_HOURS_UTC and (25 <= now_dt.minute <= 35 or 55 <= now_dt.minute <= 59)

# ── запрос к open-meteo ───────────────────────────────────────────────────────

def fetch_run_time(meta_id):
    url = OPEN_METEO_META.format(metaId=meta_id)
    try:
        req = urllib.request.Request(url, headers={"User-Agent": "weather-verifier/1.0"})
        with urllib.request.urlopen(req, timeout=TIMEOUT) as resp:
            data = json.loads(resp.read().decode())
        ts = data.get("last_run_availability_time")
        return ts_to_iso(ts) if ts else None
    except Exception:
        return None


def fetch_run_time_and_interval(meta_id):
    """[ДОБАВЛЕНО 29.08.2026, пересмотр расписания] Как fetch_run_time(), но
    заодно возвращает update_interval_seconds — паспортный интервал
    обновления модели, который сам open-meteo отдаёт в meta.json (проверено
    на VPS 29.08.2026: ICON EU — 10800с/3ч, у остальных 5 моделей —
    21600с/6ч). Используется для планирования следующей проверки БЕЗ
    отдельной эмпирической таблицы и БЕЗ дрейфа — см. docstring
    compute_next_expected() ниже."""
    url = OPEN_METEO_META.format(metaId=meta_id)
    try:
        req = urllib.request.Request(url, headers={"User-Agent": "weather-verifier/1.0"})
        with urllib.request.urlopen(req, timeout=TIMEOUT) as resp:
            data = json.loads(resp.read().decode())
        ts = data.get("last_run_availability_time")
        run_time = ts_to_iso(ts) if ts else None
        interval = data.get("update_interval_seconds")
        return run_time, interval
    except urllib.error.HTTPError as e:
        # 429 пробрасываем отдельно — см. open_meteo_guard.py и
        # docs/ai/MODEL_UPDATE_OUTAGE.md (общий circuit breaker).
        # Вызывающий цикл решает, был ли это probe или обычный вызов.
        if e.code == 429:
            raise
        return None, None
    except Exception:
        return None, None

# ── git push (fetch+rebase retry — без force, без лока) ──────────────────────

def ensure_repo_healthy():
    """Самолечение перед каждым commit/push (найдено 27.08.2026).

    sync_repo() чинит detached HEAD только В НАЧАЛЕ цикла. Но update_local.py
    внутри себя делает свой git stash/pull --rebase/stash pop — и если ЭТОТ
    rebase конфликтует (гонка с параллельным GH Actions), может: (а) оставить
    HEAD detached (сорванный rebase), (б) оставить unmerged paths (сорванный
    stash pop). Оба состояния ломают ЛЮБОЙ следующий git commit/push в этом
    же цикле — наблюдалось как систематический провал push (16 из 20 циклов).

    Раз данные здесь — идемпотентно пересчитываемая статистика (bias/weights),
    жертвовать одним циклом ради устойчивости — не проблема: следующий цикл
    пересчитает всё заново с нуля.
    """
    try:
        # прерванный rebase/merge — бросаем, если есть
        subprocess.run(["git", "-C", BASE_DIR, "rebase", "--abort"],
                       capture_output=True, text=True, timeout=15)
        subprocess.run(["git", "-C", BASE_DIR, "merge", "--abort"],
                       capture_output=True, text=True, timeout=15)

        status = subprocess.run(
            ["git", "-C", BASE_DIR, "status", "--porcelain"],
            capture_output=True, text=True, timeout=15)
        has_unmerged = any(line.startswith(("U", "AA", "DD"))
                           for line in status.stdout.splitlines())
        is_detached = subprocess.run(
            ["git", "-C", BASE_DIR, "symbolic-ref", "-q", "HEAD"],
            capture_output=True, text=True, timeout=10).returncode != 0

        if has_unmerged or is_detached:
            print(f"  [WARN] repo нездоров (unmerged={has_unmerged}, "
                  f"detached={is_detached}) — пересобираю на origin/main")
            subprocess.run(
                ["git", "-C", BASE_DIR, "fetch", "origin", "main", "--depth", "30",
                 "--update-shallow"],
                capture_output=True, text=True, timeout=60)
            subprocess.run(
                ["git", "-C", BASE_DIR, "checkout", "-B", "main", "origin/main"],
                capture_output=True, text=True, timeout=30)
            subprocess.run(["git", "-C", BASE_DIR, "stash", "clear"],
                           capture_output=True, text=True, timeout=10)
            return False  # локальные несохранённые изменения этого цикла потеряны
        return True
    except Exception as e:
        print(f"  [WARN] ensure_repo_healthy error: {e}")
        return False


# ── общий git-lock с vps_satellite_pipeline.py (см. его докстринг, п.3) ───
# [ДОБАВЛЕНО 2026-08-29] Спутниковый пайплайн переезжает на VPS отдельным
# cron-процессом на своём такте (сдвиг по фазе, не совпадает с этим
# скриптом) — но оба пишут в один и тот же .git. Без общего лока это тот же
# класс гонки (detached HEAD, потерянный push), что чинили весь день
# 28.08.2026 для одного писателя. GIT_LOCK_FILE оборачивает ТОЛЬКО секцию
# add/commit/push (секунды), не весь цикл — не мешает независимости
# кадансов между двумя скриптами.
GIT_LOCK_FILE = "/tmp/vps_git.lock"
GIT_LOCK_TIMEOUT_SEC = 60


def acquire_git_lock():
    import fcntl
    lock_fd = open(GIT_LOCK_FILE, "w")
    waited = 0
    while waited < GIT_LOCK_TIMEOUT_SEC:
        try:
            fcntl.flock(lock_fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
            return lock_fd
        except OSError:
            import time as _t
            _t.sleep(1)
            waited += 1
    # [ИЗМЕНЕНО 2026-09-14] Раньше здесь был fallback "продолжаю без лока" —
    # именно он открывал гонку за ref main (см. sync_repo()). Теперь
    # caller обязан проверить lock_fd is None и НЕ выполнять git-команды
    # (fail-closed / SKIP), а не идти вперёд без защиты.
    print(f"  [GIT_LOCK_TIMEOUT] git-lock не получен за {GIT_LOCK_TIMEOUT_SEC}с")
    lock_fd.close()
    return None


def release_git_lock(lock_fd):
    if lock_fd is None:
        return
    import fcntl
    try:
        fcntl.flock(lock_fd, fcntl.LOCK_UN)
    finally:
        lock_fd.close()


def git_push_history():
    import time as _time
    lock_fd = acquire_git_lock()
    if lock_fd is None:
        print("  [GIT_LOCK_TIMEOUT] git_push_history: лок не получен — "
              "add/commit/push пропущены в этом цикле")
        return
    try:
        ensure_repo_healthy()
        year = datetime.now(timezone.utc).year
        _candidates = [
                        "data/model_runs_history.json",
                        f"data/synop_{year}.txt",
                        "data/model_bias.json",
                        # [ДОБАВЛЕНО 2026-08-27] calc_weights.py и pws_sync.py
                        # теперь в VPS-режиме пишут эти файлы напрямую на диск
                        # (без GITHUB_TOKEN, см. их докстринги) — коммит и push
                        # этих файлов делает этот процесс, не они сами.
                        "data/model_weights.json",
                        "data/pws_raw.json",
                        "data/_ai_pending_models.json",
                        "data/marine_history.json",
                        "data/nearby_precip.json",
                        "data/nearby_precip_debug.json",
                        "data/hmcbas_sea_temp_realtime.json",
                        "data/hmcbas_telegram_sea_temp.json",
                        "data/hmcbas_telegram_debug.json",
                        "data/pws_sync_state.json",
                        ]
        _to_add = [p for p in _candidates if os.path.exists(os.path.join(BASE_DIR, p))]
        if _to_add:
            # [ИЗМЕНЕНО 2026-09-17] См. ту же находку в
            # vps_satellite_pipeline.py::git_push_satellite() — .gitignore
            # от 16.09.2026 добавил правило на data/pws_sync_state.json
            # (среди прочего), которое есть в _candidates выше. `git add`
            # гитигнорнутого пути без -f падает с exit 1, а check=True на
            # батче роняет весь коммит целиком. Отфильтровываем гитигнорнутые
            # пути автоматически, а не полагаемся на ручную синхронизацию
            # списков (returncode 1 у check-ignore = "ничего не
            # проигнорено", это нормальный исход, не ошибка).
            _ignore_check = subprocess.run(
                ["git", "-C", BASE_DIR, "check-ignore"] + _to_add,
                capture_output=True, text=True, timeout=15)
            _ignored = set(_ignore_check.stdout.strip().splitlines())
            if _ignored:
                _to_add = [p for p in _to_add if p not in _ignored]
        if _to_add:
            subprocess.run(["git", "-C", BASE_DIR, "add"] + _to_add,
                          check=True, capture_output=True, timeout=30)
        # [ДОБАВЛЕНО 2026-08-29] Раньше коммит всегда шёл под фиксированным
        # текстом "vps: synop + history update" (название историческое, ещё
        # с тех пор, когда это были единственные два файла), хотя реально
        # сюда попадает от 2 до 13 разных data-файлов — читать `git log` и
        # понимать, что реально изменилось, без захода внутрь коммита было
        # невозможно. Теперь имя коммита формируется по факту git status:
        # только реально изменённые/добавленные файлы из _to_add (не просто
        # всё, что оказалось в _to_add — многие уже up-to-date и add их не
        # трогает), короткими именами (basename без расширения).
        status = subprocess.run(
            ["git", "-C", BASE_DIR, "diff", "--cached", "--name-only"],
            capture_output=True, text=True, timeout=15)
        _changed = [
            os.path.splitext(os.path.basename(p))[0]
            for p in status.stdout.strip().splitlines() if p.strip()
        ]
        if _changed:
            commit_msg = "vps: " + ", ".join(_changed)
            if len(commit_msg) > 200:
                commit_msg = commit_msg[:197] + "..."
        else:
            commit_msg = "vps: data update"
        result = subprocess.run(
            ["git", "-C", BASE_DIR, "commit", "-m", commit_msg],
            capture_output=True, text=True, timeout=30)
        if result.returncode != 0:
            msg = result.stdout.strip() or result.stderr.strip()
            if "nothing to commit" not in msg and "nothing added" not in msg:
                print(f"  commit warn: {msg}")

        _delays = [10, 20]
        for _attempt in range(3):
            push = subprocess.run(
                ["git", "-C", BASE_DIR, "push"],
                capture_output=True, text=True, timeout=60)
            if push.returncode == 0:
                suffix = f" (attempt {_attempt+1})" if _attempt > 0 else ""
                print(f"  history push ✓{suffix}")
                return
            err = push.stderr.strip()
            print(f"  history push ✗ attempt {_attempt+1}: {err}")
            if _attempt < 2:
                _time.sleep(_delays[_attempt])
                subprocess.run(
                    # [ИЗМЕНЕНО 2026-09-17] Без --depth git не углубляет
                    # shallow-историю сам — оставляли фактическую глубину=1,
                    # чего недостаточно для корректного merge-base при rebase
                    # (реально наблюдался дедлок 17.09.2026 на непересекаю-
                    # щихся файлах). Явно углубляем до 30.
                    ["git", "-C", BASE_DIR, "fetch", "origin", "main",
                     "--depth", "30", "--update-shallow"],
                    capture_output=True, timeout=60)
                # НАХОДКА (27.08.2026, вечер): обычный `git rebase origin/main`
                # при КОНФЛИКТЕ содержимого (гонка с параллельным GH Actions
                # по тем же derived-файлам) сам оставляет HEAD detached до
                # ручного разрешения.
                #
                # [ИЗМЕНЕНО 2026-09-17] Раньше конфликт авто-резолвился через
                # `-X theirs` в пользу СВОИХ данных этого цикла. НАХОДКА
                # 17.09.2026: на shallow-истории (--depth 1) git иногда не
                # может вычислить корректный merge-base, и в этом случае
                # `-X theirs` откатывает ВЕСЬ working tree к состоянию до
                # fetch — включая файлы, которых этот коммит вообще не
                # касался (реально наблюдалось: data/vps_task.json и
                # data/vps_result.json, используемые GitHub-мостом
                # vps_github_bridge.py, откатывались к устаревшему
                # содержимому). Раз эти файлы — идемпотентно пересчитываемая
                # статистика, при конфликте теперь просто прерываем rebase
                # и откатываемся на origin/main БЕЗ силового авторезолва —
                # коммит этого цикла теряется, но данные пересчитаются в
                # следующем цикле.
                rebase = subprocess.run(
                    ["git", "-C", BASE_DIR, "rebase", "origin/main"],
                    capture_output=True, text=True, timeout=60)
                if rebase.returncode != 0:
                    # rebase не прошёл — не оставляем висеть detached HEAD
                    # до следующего цикла, чиним сразу и пропускаем цикл
                    # (без попытки протолкнуть push дальше по циклу: после
                    # checkout -B локальный коммит этого цикла уже потерян,
                    # дальнейшие attempt'ы push просто молча "успешно"
                    # запушат пустой diff, маскируя реальную потерю данных).
                    print(f"  [WARN] rebase не прошёл (конфликт): "
                          f"{rebase.stderr.strip()[:200]} — abort+reset, "
                          f"коммит этого цикла пропущен")
                    subprocess.run(["git", "-C", BASE_DIR, "rebase", "--abort"],
                                   capture_output=True, timeout=15)
                    subprocess.run(
                        ["git", "-C", BASE_DIR, "checkout", "-B", "main", "origin/main"],
                        capture_output=True, timeout=30)
                    return
        print("  history push failed after 3 attempts")
    except subprocess.TimeoutExpired as e:
        print(f"  history git timeout: {e}")
    except Exception as e:
        print(f"  history git error: {e}")
    finally:
        release_git_lock(lock_fd)

# ── пайплайн ──────────────────────────────────────────────────────────────────

def run_pipeline(new_models):
    print(f"\n  🚀 Новых прогонов: {len(new_models)} ({', '.join(new_models)})")
    print(  "     Запускаю пайплайн...\n")

    steps = [
        {"name": "calc_model_bias_cloud.py",
         "cmd":  [PYTHON, os.path.join(SCRIPTS_DIR, "calc_model_bias_cloud.py")]},
        {"name": "calc_weights.py (cloud/API)",
         "cmd":  [PYTHON, os.path.join(SCRIPTS_DIR, "calc_weights.py")]},
        {"name": "update_local.py --no-model",
         "cmd":  [PYTHON, os.path.join(SCRIPTS_DIR, "update_local.py"), "--no-model"]},
    ]

    for step in steps:
        print(f"  ▶ {step['name']}")
        try:
            result = subprocess.run(step["cmd"], cwd=BASE_DIR,
                                     capture_output=False, timeout=300)
        except subprocess.TimeoutExpired:
            # НАХОДКА (27.08.2026): без timeout зависший шаг (напр. сетевой
            # вызов к open-meteo/GitHub API) мог блокировать процесс дольше
            # 15 минут — тогда cron запускал СЛЕДУЮЩИЙ экземпляр поверх ещё
            # работающего, и два процесса ломали один .git одновременно
            # (см. серию detached-HEAD патчей выше). Lock (flock) уже
            # закрывает саму гонку, но таймаут здесь убирает первопричину:
            # шаг не может висеть бесконечно.
            print(f"  ✗ {step['name']} завис дольше 300с — прерван по таймауту")
            print(  "    Пайплайн остановлен.")
            return False
        if result.returncode != 0:
            print(f"  ✗ {step['name']} завершился с ошибкой (код {result.returncode})")
            print(  "    Пайплайн остановлен.")
            return False
        print(f"  ✓ {step['name']}\n")

    print("  ✅ Пайплайн завершён успешно.")
    return True


def dispatch_ai_pipeline():
    """Диспетч ai_pipeline.yml через GitHub Actions API (28.08.2026).

    Раньше это делал последний шаг full_pipeline.yml (в GH Actions) — тем же
    паттерном (guard на in_progress/queued + явный workflow_dispatch), что
    описан в докстринге scripts/gh_ai_pipeline.py. Теперь, когда
    full_pipeline.yml отключается (VPS — основной писатель), диспетч
    переезжает сюда, иначе очередь `data/_ai_pending_models.json` продолжит
    наполняться, но AI-анализ (Claude/Gemini) никогда не запустится.

    Токен НЕ хардкодится в этом файле — файл закоммичен в публичный
    репозиторий. Токен ограничен по сроку жизни (см. docs/topics/
    hosting_migration.md, раздел «Замена GitHub-токена») — поэтому источник
    поиска специально сведён к ОДНОМУ каноническому файлу на диске VPS
    (см. GH_TOKEN_FILE ниже), а не размазан по нескольким местам: раньше
    здесь был свой отдельный путь поиска (сначала env, потом парсинг
    ~/.git-credentials) — при ротации токена легко забыть о нём, т.к. он
    нигде явно не задокументирован как "ещё одно место, где лежит токен".
    Теперь тут переиспользуется ТОТ ЖЕ файл, что уже читает
    vps_github_bridge.py (/etc/vps-github-bridge/token) — при ротации
    достаточно перезаписать этот один файл, и оба потребителя (bridge +
    диспетч отсюда) сразу видят новый токен без правки кода.
    """
    GH_TOKEN_FILE = "/etc/vps-github-bridge/token"
    # Порядок поиска: env GH_PAT (явный ручной override для разового теста)
    # → канонический файл (см. докстринг) → ~/.git-credentials как последний
    # fallback (на случай, если канонический файл почему-то недоступен).
    token = os.environ.get("GH_PAT")
    if not token and os.path.isfile(GH_TOKEN_FILE):
        try:
            with open(GH_TOKEN_FILE, "r", encoding="utf-8") as f:
                for line in f:
                    line = line.strip()
                    if line.startswith("GITHUB_TOKEN="):
                        token = line.split("=", 1)[1].strip()
                        break
        except Exception:
            pass
    if not token:
        cred_file = os.path.expanduser("~/.git-credentials")
        if os.path.isfile(cred_file):
            try:
                with open(cred_file, "r", encoding="utf-8") as f:
                    for line in f:
                        m = re.search(r"://[^:]+:([^@]+)@github\.com", line)
                        if m:
                            token = m.group(1)
                            break
            except Exception:
                pass
    if not token:
        print(f"  [WARN] токен для диспетча ai_pipeline.yml не найден "
              f"(ни GH_PAT в env, ни {GH_TOKEN_FILE}, ни ~/.git-credentials) — пропуск")
        return

    repo = "ruslan591/weather-_Odessa"
    headers = {
        "Authorization": f"token {token}",
        "Accept": "application/vnd.github+json",
    }

    def _gh_get(url):
        req = urllib.request.Request(url, headers=headers)
        with urllib.request.urlopen(req, timeout=15) as resp:
            return json.loads(resp.read().decode())

    try:
        # НАХОДКА (28.08.2026): обнаружен ran ai_pipeline.yml, застрявший в
        # статусе "queued" с 26.08.2026 15:03 UTC (~2 суток, 0 джобов) — не
        # снимается ни через POST /cancel ("not queued yet", 409), ни через
        # DELETE (403). Похоже на баг/аномалию на стороне GitHub Actions.
        # Пока этот ran существует, guard "уже queued" блокирует АБСОЛЮТНО
        # ЛЮБОЙ новый диспетч навсегда — AI-анализ был мёртв ~44 часа
        # незамеченным (это скрывал тот же guard в full_pipeline.yml).
        # Раз нормальный ran должен подхватываться раннером почти сразу,
        # игнорируем queued/in_progress runs старше 30 минут как зомби —
        # не полагаемся на то, что GitHub гарантированно почистит их сам.
        ZOMBIE_THRESHOLD_MIN = 30
        now = datetime.now(timezone.utc)
        for status in ("in_progress", "queued"):
            data = _gh_get(
                f"https://api.github.com/repos/{repo}/actions/workflows/"
                f"ai_pipeline.yml/runs?status={status}&per_page=5")
            for run in data.get("workflow_runs", []):
                created = datetime.strptime(
                    run["created_at"], "%Y-%m-%dT%H:%M:%SZ").replace(tzinfo=timezone.utc)
                age_min = (now - created).total_seconds() / 60
                if age_min < ZOMBIE_THRESHOLD_MIN:
                    print(f"  ai_pipeline.yml уже {status} "
                          f"({age_min:.0f} мин) — пропуск диспетча")
                    return
                print(f"  [WARN] ran {run['id']} висит в {status} "
                      f"{age_min:.0f} мин (>{ZOMBIE_THRESHOLD_MIN}) — "
                      f"похоже на зомби, игнорирую при проверке guard")

        body = json.dumps({"ref": "main"}).encode()
        req = urllib.request.Request(
            f"https://api.github.com/repos/{repo}/actions/workflows/"
            f"ai_pipeline.yml/dispatches",
            data=body, headers=headers, method="POST")
        with urllib.request.urlopen(req, timeout=15) as resp:
            code = resp.status
        if code == 204:
            print("  ✓ ai_pipeline.yml задиспетчен")
        else:
            print(f"  [WARN] диспетч ai_pipeline.yml вернул HTTP {code}")
    except Exception as e:
        print(f"  [WARN] dispatch_ai_pipeline error: {e}")


def queue_ai_models(models):
    existing = []
    if os.path.exists(AI_QUEUE_FILE):
        try:
            with open(AI_QUEUE_FILE, "r", encoding="utf-8") as f:
                existing = json.load(f).get("models", [])
        except Exception:
            pass
    merged = sorted(set(existing) | set(models))
    try:
        with open(AI_QUEUE_FILE, "w", encoding="utf-8") as f:
            json.dump({"models": merged, "queued_at": now_utc_iso()}, f, ensure_ascii=False, indent=2)
        print(f"  ✓ AI-очередь: {', '.join(merged)}")
    except Exception as e:
        print(f"  [WARN] не удалось записать AI-очередь: {e}")
        return
    # 01.09.2026: диспетч через GitHub Actions (dispatch_ai_pipeline(), выше)
    # убран отсюда — теперь очередь читает scripts/vps_ai_pipeline.py на
    # собственном cron (4,9,14,19,...*/5 на VPS), подхватывает в течение
    # нескольких минут без обращения к Actions API. dispatch_ai_pipeline()
    # оставлена в файле как задокументированный fallback (не вызывается),
    # на случай если vps_ai_pipeline.py придётся временно отключить —
    # тогда одну строку ниже достаточно раскомментировать.
    # dispatch_ai_pipeline()

# ── PWS-синк ───────────────────────────────────────────────────────────────

PWS_SYNC_STATE = os.path.join(BASE_DIR, "data", "pws_sync_state.json")
MAX_PWS_RETRIES = 3

def check_pws_sync():
    pws_file = os.path.join(BASE_DIR, "data", "pws_raw.json")
    now_utc  = datetime.now(timezone.utc)
    cur_hk   = now_utc.strftime("%Y-%m-%dT%H")

    sync_state = {}
    if os.path.exists(PWS_SYNC_STATE):
        try:
            with open(PWS_SYNC_STATE, "r", encoding="utf-8") as f:
                sync_state = json.load(f)
        except Exception:
            pass

    last_hk = ""
    if os.path.exists(pws_file):
        try:
            with open(pws_file, "r", encoding="utf-8") as f:
                recs = json.load(f)
            last_hk = max((r.get("hourKey", "") for r in recs), default="")
        except Exception:
            pass

    if last_hk >= cur_hk:
        return

    retries = sync_state.get(cur_hk, 0)
    if retries >= MAX_PWS_RETRIES:
        return

    print(f"\n  🔄 PWS: нет данных за {cur_hk}, запускаю синк "
          f"(попытка {retries + 1}/{MAX_PWS_RETRIES})...")
    try:
        result = subprocess.run(
            [PYTHON, os.path.join(SCRIPTS_DIR, "pws_sync.py")],
            cwd=BASE_DIR, capture_output=False, timeout=120
        )
    except subprocess.TimeoutExpired:
        print("  ✗ pws_sync.py завис дольше 120с — прерван по таймауту")
        return
    if result.returncode == 0:
        print("  ✓ pws_sync.py")
    else:
        print(f"  ✗ pws_sync.py (код {result.returncode})")

def check_pws_calibration():
    try:
        subprocess.run(
            [PYTHON, os.path.join(SCRIPTS_DIR, "calibrate_pws_pressure.py")],
            cwd=BASE_DIR, capture_output=False, timeout=180
        )
    except Exception as e:
        print(f"  [WARN] calibrate_pws_pressure.py: {e}")

def check_hmcbas_telegram():
    hist_file = os.path.join(BASE_DIR, "data", "hmcbas_telegram_sea_temp.json")
    today_utc = datetime.now(timezone.utc).date().isoformat()
    try:
        if os.path.exists(hist_file):
            with open(hist_file, "r", encoding="utf-8") as f:
                hist = json.load(f)
            if hist and hist[-1].get("timestamp", "").startswith(today_utc):
                return
    except Exception:
        pass
    try:
        subprocess.run(
            [PYTHON, os.path.join(SCRIPTS_DIR, "fetch_hmcbas_telegram.py")],
            cwd=BASE_DIR, capture_output=False, timeout=60
        )
    except Exception as e:
        print(f"  [WARN] fetch_hmcbas_telegram.py: {e}")

def check_nearby_precip():
    out_file = os.path.join(BASE_DIR, "data", "nearby_precip.json")
    now_utc = datetime.now(timezone.utc)
    try:
        if os.path.exists(out_file):
            with open(out_file, "r", encoding="utf-8") as f:
                prev = json.load(f)
            last_time = datetime.strptime(prev["timestamp"], "%Y-%m-%dT%H:%M:%SZ").replace(tzinfo=timezone.utc)
            if (now_utc - last_time).total_seconds() < 10 * 60:
                return
    except Exception:
        pass
    try:
        subprocess.run(
            [PYTHON, os.path.join(SCRIPTS_DIR, "nearby_precip.py")],
            cwd=BASE_DIR, capture_output=False, timeout=60
        )
    except Exception as e:
        print(f"  [WARN] nearby_precip.py: {e}")

def check_marine_history():
    marine_file = os.path.join(BASE_DIR, "data", "marine_history.json")
    now_utc = datetime.now(timezone.utc)
    try:
        if os.path.exists(marine_file):
            with open(marine_file, "r", encoding="utf-8") as f:
                records = json.load(f)
            if records:
                last_time = datetime.fromisoformat(records[-1]["time"])
                if (now_utc - last_time).total_seconds() < 300:
                    return
    except Exception:
        pass
    try:
        subprocess.run(
            [PYTHON, os.path.join(SCRIPTS_DIR, "marine_history.py")],
            cwd=BASE_DIR, capture_output=False, timeout=60
        )
    except Exception as e:
        print(f"  [WARN] marine_history.py: {e}")

# ── основная логика ───────────────────────────────────────────────────────────

LOCK_FILE = "/tmp/vps_pipeline.lock"


def acquire_lock():
    """Файловая блокировка (найдено 27.08.2026, поздний вечер).

    Гипотеза о повторяющихся повреждениях .git/rebase-merge: если какой-то
    сетевой вызов внутри цикла (subprocess.run БЕЗ timeout — calc_weights.py,
    update_local.py, git fetch/push) зависает дольше 15 минут, cron всё
    равно запускает СЛЕДУЮЩИЙ экземпляр этого скрипта поверх ещё работающего
    — и два процесса одновременно трогают один и тот же .git в одной рабочей
    директории. Это правдоподобно объясняет полу-записанные rebase-merge
    директории, которые не лечились обычным `rebase --abort` (см. sync_repo).
    Пересекающихся процессов при проверке не застали, но лок дёшев и
    правильно закрывает саму возможность гонки — не полагаемся на удачу.
    """
    import fcntl
    lock_fd = open(LOCK_FILE, "w")
    try:
        fcntl.flock(lock_fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
        return lock_fd
    except OSError:
        return None


def main():
    os.makedirs(LOG_DIR, exist_ok=True)

    lock_fd = acquire_lock()
    if lock_fd is None:
        print("  ⏭ предыдущий цикл ещё выполняется — пропускаю (lock занят)")
        return

    _t0 = _time.time()
    try:
        _main_body()
    finally:
        _dt = _time.time() - _t0
        print(f"\n  ⏱ [main] цикл занял {_dt:.1f}с")
        import fcntl
        fcntl.flock(lock_fd, fcntl.LOCK_UN)
        lock_fd.close()


def _main_body():
    if not sync_repo():
        print("  ✗ sync_repo failed — цикл пропущен, попробуем в следующий раз.")
        return

    now_dt = datetime.now(timezone.utc)
    now = now_utc_iso()
    history = load_history()
    next_expected_state = load_next_expected()
    new_models = []

    print(f"\n{'─'*52}")
    print(f"  [VPS] Проверка прогонов моделей  {iso_to_local(now)}")
    print(f"{'─'*52}")

    for m in MODELS:
        label    = m["label"]
        meta_id  = m["metaId"]
        entries  = history.setdefault(label, [])
        last_run = entries[-1]["run_time"] if entries else None

        # [ПЕРЕСМОТРЕНО 29.08.2026] Раньше — сетевой запрос к open-meteo на
        # КАЖДОМ цикле для КАЖДОЙ модели. Теперь — сначала дешёвая локальная
        # проверка next_expected (без сети); реальный fetch — только когда
        # действительно пора. См. docstring fetch_run_time_and_interval() и
        # блок "планирование проверки моделей без дрейфа" выше.
        st = next_expected_state.get(label, {})
        next_expected_iso = st.get("next_expected")
        due = True
        if next_expected_iso:
            try:
                next_expected_dt = datetime.strptime(
                    next_expected_iso, "%Y-%m-%dT%H:%M:%SZ").replace(tzinfo=timezone.utc)
                due = now_dt >= next_expected_dt
            except Exception:
                due = True

        if not due:
            status = f"⏳ ждём (след. проверка {iso_to_local(next_expected_iso)})"
            print(f"  {label:<14}  {status}")
            continue

        # Общий Open-Meteo circuit breaker (docs/ai/MODEL_UPDATE_OUTAGE.md).
        # ecmwf_ifs — единственный фиксированный "probe owner": именно этот
        # (самый дешёвый) вызов пробует восстановление после cooldown.
        # Остальные модели при OPEN просто пропускаются (0 запросов), пока
        # probe не вернёт CLOSED.
        # [ИЗМЕНЕНО 2026-09-13, OPEN_METEO_DISCOVERY_BACKOFF_001, Proposal v4]
        # Единый reserve_request()/report_request_result() вместо
        # gate()/report_probe_result()/record_429() — endpoint_class="meta"
        # (не расходует forecast/archive rate-limiter, не гейтится
        # RECOVERING). Семантика (probe/proceed/skip) не изменилась.
        _is_probe = (m["id"] == "ecmwf_ifs")
        _gate = _om_guard.reserve_request("meta", probe_owner=_is_probe)
        if _gate == "skip":
            print(f"  {label:<14}  ⛔ Open-Meteo cooldown активен — пропуск")
            _om_log.log("vps_pipeline.py", "fetch_run_time_and_interval",
                        endpoint="meta", model=meta_id, status="skip_gate", gate="skip")
            continue

        try:
            run_time, interval_sec = fetch_run_time_and_interval(meta_id)
            _om_log.log("vps_pipeline.py", "fetch_run_time_and_interval",
                        endpoint="meta", model=meta_id, status="ok", gate=_gate)
            _om_guard.report_request_result("meta", "success")
        except urllib.error.HTTPError as e:
            if e.code == 429:
                _om_log.log("vps_pipeline.py", "fetch_run_time_and_interval",
                            endpoint="meta", model=meta_id, status="429", gate=_gate)
                _om_guard.report_request_result("meta", "429")
                print(f"  {label:<14}  ✗ HTTP 429 — cooldown зафиксирован")
                continue
            _om_log.log("vps_pipeline.py", "fetch_run_time_and_interval",
                        endpoint="meta", model=meta_id, status=f"error:{e}", gate=_gate)
            _om_guard.report_request_result("meta", "error")
            raise

        if interval_sec is None:
            interval_sec = st.get("update_interval_seconds") or DEFAULT_INTERVAL_SEC

        if run_time is None:
            status = "❌ нет ответа"
            # Сеть недоступна прямо на due-тике — короткая переспросная
            # пауза, не полный интервал (иначе реальный новый прогон,
            # опубликованный как раз в этот момент, будет обнаружен только
            # через полные 3-6ч).
            retry_iso = datetime.fromtimestamp(
                now_dt.timestamp() + RETRY_ON_FETCH_FAIL_SEC, tz=timezone.utc
            ).strftime("%Y-%m-%dT%H:%M:%SZ")
            next_expected_state[label] = {
                "next_expected": retry_iso,
                "update_interval_seconds": interval_sec,
            }
            print(f"  {label:<14}  {status}")
            continue

        # НАХОДКА (28.08.2026): open-meteo отдаёт last_run_availability_time
        # с разных backend-серверов за балансировщиком нагрузки — значения
        # для ОДНОГО И ТОГО ЖЕ реального прогона модели колеблются на
        # секунды-минуты между опросами. Точное сравнение run_time ==
        # last_run ложно детектировало "новый прогон". Разница меньше
        # 30 минут — точно тот же прогон, а не новый.
        SAME_RUN_TOLERANCE_MIN = 30
        is_same_run = False
        if last_run is not None:
            try:
                t_new = datetime.strptime(run_time, "%Y-%m-%dT%H:%M:%SZ").replace(tzinfo=timezone.utc)
                t_old = datetime.strptime(last_run, "%Y-%m-%dT%H:%M:%SZ").replace(tzinfo=timezone.utc)
                is_same_run = abs((t_new - t_old).total_seconds()) < SAME_RUN_TOLERANCE_MIN * 60
            except Exception:
                is_same_run = (run_time == last_run)

        if is_same_run:
            # Реального нового прогона ещё нет — пересчитываем next_expected
            # от ФАКТИЧЕСКОГО last_run (не от старого next_expected!), чтобы
            # дрейф не накапливался. Частота повторных проверок — по
            # прогрессивной шкале DISCOVERY_BACKOFF_SCHEDULE_MIN (см. ниже),
            # ПОКА модель не просрочена больше чем в STALE_BACKOFF_MULTIPLIER
            # раз от своего интервала — см. блок backoff ниже.
            base_time = last_run
            status = f"  {iso_to_local(run_time)}  ({age_str(run_time)}) — без изменений"
            miss_streak = st.get("miss_streak", 0) + 1
        else:
            entries.append({"run_time": run_time, "detected_at": now})
            if len(entries) > MAX_ENTRIES:
                history[label] = entries[-MAX_ENTRIES:]
            new_models.append(label)
            base_time = run_time
            status = f"🆕 {iso_to_local(run_time)}  ({age_str(run_time)}) ← новый прогон"
            # [ДОБАВЛЕНО 2026-09-13, OPEN_METEO_DISCOVERY_BACKOFF_001] Новый
            # прогон обнаружен — сброс прогрессии backoff'а к началу шкалы.
            miss_streak = 0

        try:
            base_dt = datetime.strptime(base_time, "%Y-%m-%dT%H:%M:%SZ").replace(tzinfo=timezone.utc)
            # Запас SCHEDULE_MARGIN_FRACTION — см. докстринг константы выше.
            effective_interval_sec = interval_sec * (1.0 - SCHEDULE_MARGIN_FRACTION)
            naive_next_expected_ts = base_dt.timestamp() + effective_interval_sec

            # [ДОБАВЛЕНО 2026-09-12] Общий backoff — см. докстринг
            # STALE_BACKOFF_MULTIPLIER/STALE_RECHECK_SEC выше. Срабатывает
            # ТОЛЬКО когда run не изменился (is_same_run) И "наивный" next_expected
            # уже просрочен больше чем в STALE_BACKOFF_MULTIPLIER раз от
            # интервала модели — то есть модель не публикует новых прогонов
            # заметно дольше своего обычного цикла.
            overdue_sec = now_dt.timestamp() - naive_next_expected_ts
            if is_same_run and overdue_sec > interval_sec * STALE_BACKOFF_MULTIPLIER:
                next_expected_ts = now_dt.timestamp() + STALE_RECHECK_SEC
                status += (f"  ⏸ stale >{STALE_BACKOFF_MULTIPLIER}× интервала "
                           f"({overdue_sec/3600:.0f}ч просрочки) — backoff на "
                           f"{STALE_RECHECK_SEC/3600:.0f}ч")
                # [ДОБАВЛЕНО 2026-09-13, OPEN_METEO_DISCOVERY_BACKOFF_001]
                # Вход в stale-backoff — сброс прогрессии; если модель потом
                # "отойдёт" от stale, опрос начнётся заново с 5 мин, а не с
                # накопленного потолка 60 мин.
                miss_streak = 0
            elif is_same_run:
                # [ДОБАВЛЕНО 2026-09-13, OPEN_METEO_DISCOVERY_BACKOFF_001]
                # Промежуточный уровень: run не изменился, но модель ещё не
                # stale. Раньше здесь стояло next_expected_ts = naive_next_
                # expected_ts — тот же (уже прошедший) момент, что даёт
                # due=True на КАЖДОМ cron-тике. Теперь — прогрессия по
                # DISCOVERY_BACKOFF_SCHEDULE_MIN от текущего момента.
                step_idx = min(miss_streak - 1, len(DISCOVERY_BACKOFF_SCHEDULE_MIN) - 1)
                backoff_min = DISCOVERY_BACKOFF_SCHEDULE_MIN[step_idx]
                next_expected_ts = now_dt.timestamp() + backoff_min * 60
                status += f"  ⏱ backoff {backoff_min}м (miss #{miss_streak})"
            else:
                next_expected_ts = naive_next_expected_ts

            next_expected_iso2 = datetime.fromtimestamp(
                next_expected_ts, tz=timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
        except Exception:
            next_expected_iso2 = now
        next_expected_state[label] = {
            "next_expected": next_expected_iso2,
            "update_interval_seconds": interval_sec,
            # [ДОБАВЛЕНО 2026-09-13, OPEN_METEO_DISCOVERY_BACKOFF_001]
            "miss_streak": miss_streak,
        }

        print(f"  {label:<14}  {status}")

    save_next_expected(next_expected_state)
    print(f"{'─'*52}\n")

    # [ДОБАВЛЕНО 2026-09-08] run_pipeline() (шаг "update_local.py --no-model")
    # УЖЕ дёргает update.py::main(), который безусловно вызывает
    # fetch_ensemble_ready_time() (6 запросов к Open-Meteo без пауз между
    # ними) — независимо от --no-model/--no-fill, эти флаги только
    # подменяют шаги 0/2 внутри update_local.py, а update.py::main()
    # вызывается ВСЕГДА (см. update_local.py::main()). Раньше это не
    # учитывалось: если новый прогон модели совпадал с SYNOP-окном (как
    # 2026-09-07 18:15 местного = 15:15 UTC, GRAPES + synop-час 15
    # одновременно), update_local.py запускался ДВАЖДЫ подряд в одном
    # цикле — 12+ запросов почти без пауз слепленные в минуту. Через 3
    # минуты после этого open_meteo_frontal_confirm.py поймал 429 на ВСЕХ
    # 5 моделях — см. разбор в чате 2026-09-08 (расследование по логам
    # vps-pipeline.log/vps-satellite-pipeline.log). Флаг ниже гарантирует,
    # что update_local.py вызывается максимум ОДИН раз за цикл.
    ran_update_local_this_cycle = False

    if new_models:
        save_history(history)
        ok = run_pipeline(new_models)
        # [FIX] Раньше флаг ставился безусловно, из-за чего SYNOP-окно ниже
        # могло решить, что update_local.py уже отработал, даже если
        # run_pipeline() упал на более раннем шаге и до update_local.py не
        # дошёл. ok=True только если ВСЕ шаги run_pipeline(), включая
        # update_local.py, завершились успешно.
        ran_update_local_this_cycle = ok
        if ok:
            queue_ai_models(new_models)
        git_push_history()
    else:
        print("  Новых прогонов нет.\n")

    # [ПЕРЕСМОТРЕНО 29.08.2026] Раньше update_local.py --no-model --no-fill
    # (SYNOP-фетч + снимок ансамбля) гонялся КАЖДЫЙ цикл вхолостую — SYNOP
    # реально появляется раз в 3 часа. Теперь — только в SYNOP-окне
    # (см. is_synop_window). Заодно снижает частоту коммитов тяжёлых
    # ensemble_snapshots_*.json (см. docs/topics/hosting_migration.md про
    # раздутие репозитория историей).
    if is_synop_window(now_dt) and not ran_update_local_this_cycle:
        print("  [SYNOP-окно] обновляю SYNOP + снимок ансамбля")
        try:
            subprocess.run(
                [PYTHON, os.path.join(SCRIPTS_DIR, "update_local.py"), "--no-model", "--no-fill"],
                cwd=BASE_DIR, capture_output=False, timeout=300
            )
        except subprocess.TimeoutExpired:
            print("  ✗ update_local.py завис дольше 300с — прерван по таймауту")
        git_push_history()
    elif is_synop_window(now_dt):
        print("  [SYNOP-окно] пропущено — update_local.py уже вызывался в этом цикле (см. докстринг выше)")

    # [ДОБАВЛЕНО 06.10.2026] BUFR-окно hh:25–35: только BUFR с ogimet (шаг 1б
    # update_local.py + коммит), без SYNOP/моделей/снимка ансамбля. Если в
    # этом цикле update_local.py уже отработал целиком — BUFR в нём уже был.
    if is_bufr_window(now_dt) and not ran_update_local_this_cycle:
        print("  [BUFR-окно] забираю BUFR с ogimet")
        try:
            subprocess.run(
                [PYTHON, os.path.join(SCRIPTS_DIR, "update_local.py"), "--bufr-only"],
                cwd=BASE_DIR, capture_output=False, timeout=300
            )
        except subprocess.TimeoutExpired:
            print("  ✗ update_local.py --bufr-only завис дольше 300с — прерван по таймауту")
        git_push_history()

    # [ПЕРЕСМОТРЕНО 29.08.2026] check_pws_sync()/check_pws_calibration()
    # раньше вызывались каждый цикл вхолостую — теперь только в PWS-окне
    # (см. is_pws_window). Сами функции и так идемпотентны (гейт по
    # hourKey/retry внутри), окно просто убирает лишние обращения вне
    # времени реального прихода данных.
    if is_pws_window(now_dt):
        print("  [PWS-окно] проверяю синхронизацию PWS")
        check_pws_sync()
        check_pws_calibration()

    # Не тронуто по решению 29.08.2026 ("по морю как и было") — свой
    # внутренний гейт (5 мин), без изменений.
    check_marine_history()
    check_nearby_precip()
    check_hmcbas_telegram()

    git_push_history()


if __name__ == "__main__":
    main()
