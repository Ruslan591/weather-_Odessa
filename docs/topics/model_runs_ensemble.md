# Прогоны моделей и ансамбль (прогноз, осадки)

## Диагноз 2026-12-02
- ICON EU / ICON Global не обновляются с 30.11: на стороне Open-Meteo (`dwd_icon_eu`, `dwd_icon` meta.json) last_run_initialisation_time = 30.11 12Z, на VPS проверено через мост. Наш пайплайн работает, коммиты идут; красная строка на странице «Точность» корректна. Ждать восстановления DWD-ингеста у Open-Meteo.
- GEM (`gem_global`): в meta.json `cmc_gem_gdps` последний init 26.05, в `data/model_forecast_cache.json` прогон от 19.10. Модель мертва upstream; в ансамбль всё ещё входит (старые часы), в «Последние прогоны» не показывается.
- Осадки в ансамбле пустые («нет данных для модели ensemble»): `getConsensusTop3` в js/fc-ensemble.js брал веса из monthly `2026-12` и seasonal `2027-DJF`, где у precip n=1 и mae=0.0 -> 1/0 = Infinity -> веса NaN -> rain/showers/precip_prob/snowfall = null. Исправлено (коммит caddc6e5): пропуск записей с n<10 и нижний предел среднего MAE 0.01.

## Открытое
- Решить, убирать ли gem_global из ансамбля, пока он мёртв upstream.
- Проверить, что ICON возобновились у Open-Meteo (meta.json dwd_icon_eu).
- В model_weights.json precip-метрики выглядят нереалистично (bias -12 мм в DJF) — проверить расчёт весов осадков.
