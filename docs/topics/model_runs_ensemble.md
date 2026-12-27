# Прогоны моделей и ансамбль (прогноз, осадки)

## Диагноз 2026-12-02
- ICON EU / ICON Global «не обновлялись» с 30.11: Open-Meteo перевёл их на новые наборы `dwd_icon_eu_native` и `dwd_icon_global_native` (свежие, прогон 12-02 09Z/06Z), а старые meta.json `dwd_icon_eu` / `dwd_icon` застыли на 30.11. Живой API (`models=icon_eu`, `icon_global`) отдаёт свежие данные, поэтому на forecast.html всё работало. Due-gate пайплайна смотрит в meta по metaId -> не видел новых прогонов -> кэш `data/model_forecast_cache.json` и история прогонов не обновлялись. Токен тут ни при чём (отдельная проблема 30.11 про .git-credentials решена раньше).
- Исправление: metaId заменены в scripts/update.py, vps_pipeline.py, gh_pipeline.py, check_model_runs.py, models.js, ensemble_pws.html.
- Backoff: у ICON EU/GL и GEM в model_next_expected.json (только на VPS) стоял stale-backoff 6 ч (след. проверка 15:10-16:50), поэтому смена metaId сама не сработала; записи удалены вручную 02.12 12:32 UTC, прогоны подхватились (история: ICON EU 11:54Z, ICON GL 11:31Z, GEM 05:06Z).
- GEM: metaId заменён на `cmc_gem_gdps_15km` (init 12-02 00Z; кандидат, соответствие gem_global не подтверждено); `cmc_gem_gdps` meta застыл с мая (последний init 26.05); живой `gem_global` в API отдаёт свежие данные, но корректный metaId не найден (cmc_gem_hrdps свежий, но это другая модель). GEM остаётся due каждый цикл.
- Осадки в ансамбле пустые: `getConsensusTop3` (js/fc-ensemble.js) брал веса из monthly `2026-12` и seasonal `2027-DJF`, где у precip n=1 и mae=0 -> 1/0 -> веса NaN. Исправлено (коммит caddc6e5): пропуск n<10, нижний предел MAE 0.01.

## Открытое
- Подобрать metaId для gem_global (или оставить как есть).
- Проверить, что кэш icon_eu/icon_global обновился после правки metaId.
- ~~precip-метрики в model_weights.json нереалистичны~~ (27.12: веса по осадкам равные, рейтинг отключён).

## Аудит 2026-12-27 (после утреннего «сухо» при мороси)
Проверено:
- Бот: все weather_tg_*.py в /opt/weather-tg совпадают с main; правило мороси есть только в weather_tg_ensemble.py.
- Сайт: веса по осадкам равные (precip в model_weights.json пуст), правила мороси в js/fc-ensemble.js нет.

Открыто (код не менялся, ждёт решения):
- [ ] fill_modeldata_local.py: давление = int(4PPPP)/10 без +1000 (40175 -> 17.5 вместо 1017.5). В modeldata так с 202605012100. Следствия: MAE давления в model_weights.json порядка 75-1000; calc_model_bias.py такие сроки отбрасывает (фильтр 900-1060). Править парсер и записи.
- [ ] Тот же парсер и rebuild_modeldata.py: осадки без проверки iR, RRR 991-999 -> 0.1 (а не 0.1-0.9).
- [ ] iR=3 (осадков не было) пишется как None, а не 0 (update.py тоже): точность осадков считается только по мокрым периодам.
- [ ] Сайт (forecast.js, js/fc-forecast.js, js/fc-alerts.js): rain=precipitation, потом rain+showers; в Open-Meteo precipitation уже включает showers -> ливни считаются дважды.
- [ ] Сайт: добавить правило мороси, как в боте.
- [ ] Не проверено: поправка видимости в model_bias.json (+5...+17 км вычитается из прогноза на сайте); тексты ИИ-прогнозов по осадкам.
