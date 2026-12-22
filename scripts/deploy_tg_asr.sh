#!/bin/sh
# Распознавание для синхронизации роликов: venv + модель в /opt/weather-tg/asr, затем модуль и video.py. Повторный запуск безопасен.
set -e
W=/opt/weather-tg
A=$W/asr
M=sherpa-onnx-nemo-transducer-giga-am-v2-russian-2025-04-19
RAW=https://api.github.com/repos/ruslan591/weather-_Odessa/contents/scripts
mkdir -p $A
[ -x $A/venv/bin/python ] || python3 -m venv $A/venv
$A/venv/bin/python -c 'import sherpa_onnx, numpy' 2>/dev/null || $A/venv/bin/pip install -q sherpa-onnx numpy
if [ ! -f $A/$M/encoder.int8.onnx ]; then
  curl -sSfL -o $A/m.tar.bz2 https://github.com/k2-fsa/sherpa-onnx/releases/download/asr-models/$M.tar.bz2
  tar xjf $A/m.tar.bz2 -C $A
  rm -f $A/m.tar.bz2
fi
for f in weather_tg_asr.py weather_tg_video.py; do
  curl -sSfL -H 'Accept: application/vnd.github.raw' "$RAW/$f?ref=main" -o /tmp/$f
  python3 -m py_compile /tmp/$f
done
[ -f $W/weather_tg_video.py.bak_asr1222 ] || cp $W/weather_tg_video.py $W/weather_tg_video.py.bak_asr1222
cp /tmp/weather_tg_asr.py /tmp/weather_tg_video.py $W/
echo DEPLOYED
