#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Время слов озвучки по распознаванию речи (sherpa-onnx + GigaAM v2, лицензия MIT).

Картинка в ролике идёт за голосом по реальным отметкам слов, а не по оценке из числа знаков и пауз (22.12: в сводке 21.12 20:00
на длинных паузах Gemini картинка убегала вперёд до 2 с). Распознанное сопоставляется с известным текстом озвучки по буквам.
Распознавание идёт отдельным процессом в своём venv. Любой сбой -> None, вызывающий остаётся на прежней оценке.
Установка: scripts/deploy_tg_asr.sh"""
import difflib
import glob
import json
import os
import re
import subprocess
import sys
import time

ASR_DIR = os.environ.get("WTG_ASR_DIR") or os.path.join(os.path.dirname(os.path.abspath(__file__)), "asr")
CHUNK_MAX = 22.0      # с: модель обучена на коротких фрагментах, длинную дорожку режем по паузам
MIN_MATCH = 0.75      # доля букв озвучки, найденных в распознанном; меньше: не доверяем
MIN_PARA_MATCH = 0.5
TIMEOUT = 240
_CACHE = {}


_FOLD = str.maketrans("ёіїєґы", "еииеги")   # озвучка может быть украинской, распознавание русское


def _norm(w):
    return re.sub(r"[^а-яa-z]", "", w.lower().translate(_FOLD))


def _duration(path):
    r = subprocess.run(["ffprobe", "-v", "error", "-show_entries", "format=duration", "-of", "default=nw=1:nk=1", path], capture_output=True, text=True)
    return float(r.stdout.strip())


# ---------------------------------------------------------------- распознавание (процесс venv)
def _cuts(path, total):
    """Границы фрагментов не длиннее CHUNK_MAX, по серединам пауз."""
    r = subprocess.run(["ffmpeg", "-i", path, "-af", "silencedetect=noise=-32dB:d=0.2", "-f", "null", "-"], capture_output=True, text=True)
    st = [float(x) for x in re.findall(r"silence_start: (-?[\d.]+)", r.stderr)]
    en = [float(x) for x in re.findall(r"silence_end: ([\d.]+)", r.stderr)]
    mids = [(a + b) / 2 for a, b in zip(st, en)]
    cuts = [0.0]
    while total - cuts[-1] > CHUNK_MAX:
        c = [m for m in mids if cuts[-1] + 5.0 < m <= cuts[-1] + CHUNK_MAX]
        cuts.append(c[-1] if c else cuts[-1] + CHUNK_MAX)
    return cuts + [total]


def _worker(path):
    import numpy as np
    import sherpa_onnx
    md = glob.glob(os.path.join(ASR_DIR, "sherpa-onnx-nemo*"))
    md = [d for d in md if os.path.isdir(d)][0]
    rec = sherpa_onnx.OfflineRecognizer.from_transducer(
        encoder=os.path.join(md, "encoder.int8.onnx"), decoder=os.path.join(md, "decoder.onnx"), joiner=os.path.join(md, "joiner.onnx"),
        tokens=os.path.join(md, "tokens.txt"), model_type="nemo_transducer", num_threads=max(1, os.cpu_count() or 1))
    raw = subprocess.run(["ffmpeg", "-loglevel", "error", "-i", path, "-ac", "1", "-ar", "16000", "-f", "f32le", "-"], capture_output=True, check=True).stdout
    a = np.frombuffer(raw, np.float32)
    words = []   # [слово, начало, начало последнего токена]
    cuts = _cuts(path, len(a) / 16000.0)
    for t0, t1 in zip(cuts, cuts[1:]):
        s = rec.create_stream()
        s.accept_waveform(16000, a[int(t0 * 16000):int(t1 * 16000)])
        rec.decode_stream(s)
        new = True
        for tok, t in zip(s.result.tokens, s.result.timestamps):
            if tok.startswith((" ", "\u2581")):
                new = True
            txt = tok.strip(" \u2581")
            if not txt:
                continue
            if new:
                words.append([txt, t0 + t, t0 + t])
                new = False
            else:
                words[-1][0] += txt
                words[-1][2] = t0 + t
    print(json.dumps(words, ensure_ascii=False))


def recognize(path):
    py = os.path.join(ASR_DIR, "venv", "bin", "python")
    r = subprocess.run([py, os.path.abspath(__file__), "--worker", path], capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=TIMEOUT)
    if r.returncode != 0:
        raise RuntimeError(r.stderr.strip()[-200:])
    return json.loads(r.stdout.strip().splitlines()[-1])


# ---------------------------------------------------------------- сопоставление с текстом озвучки
def align(paras, words, total):
    """-> (по абзацам [[позиция в тексте, ключ, начало, конец]], длительности абзацев, доля совпавших букв) или None."""
    hyp, htime = [], []
    for k, (w, a, b) in enumerate(words):
        w = _norm(w)
        end = b + 0.25
        if k + 1 < len(words):
            end = min(end, words[k + 1][1])
        for j, c in enumerate(w):
            hyp.append(c)
            htime.append(a + max(0.0, end - a) * j / len(w))
    toks, ref, owner = [], [], []   # toks: [абзац, позиция, ключ]
    for i, sp in enumerate(paras):
        sp = re.sub(r"\.{2,}|…", lambda m: " " * len(m.group(0)), sp)   # как в video.Speech: позиции знаков сохраняются
        for m in re.finditer(r"\S+", sp):
            key = _norm(m.group(0))
            for j, c in enumerate(key):
                ref.append(c)
                owner.append((len(toks), j))
            toks.append([i, m.start(), key])
    if not ref or not hyp:
        return None
    sm = difflib.SequenceMatcher(None, ref, hyp, autojunk=False)
    start, last, hit = [None] * len(toks), [None] * len(toks), [0] * len(toks)
    for bl in sm.get_matching_blocks():
        if bl.size < 3:
            continue
        for q in range(bl.size):
            n, off = owner[bl.a + q]
            t = htime[bl.b + q]
            if start[n] is None:
                start[n] = max(0.0, t - 0.06 * off)
            last[n] = t
            hit[n] += 1
    share = sum(hit) / float(len(ref))
    if share < MIN_MATCH:
        return None
    for i in range(len(paras)):
        n_all = sum(len(x[2]) for x in toks if x[0] == i)
        if n_all and sum(h for x, h in zip(toks, hit) if x[0] == i) / float(n_all) < MIN_PARA_MATCH:
            return None
    # ненайденные слова: равномерно по длине между соседними найденными
    n = 0
    while n < len(toks):
        if start[n] is not None:
            n += 1
            continue
        m = n
        while m < len(toks) and start[m] is None:
            m += 1
        t0 = (last[n - 1] + 0.15) if n else 0.0
        t1 = start[m] if m < len(toks) else total
        t1 = max(t0, t1)
        wt = [max(1, len(toks[k][2])) for k in range(n, m)]
        acc = 0.0
        for k, x in zip(range(n, m), wt):
            start[k] = t0 + (t1 - t0) * acc / sum(wt)
            acc += x
            last[k] = t0 + (t1 - t0) * acc / sum(wt)
        n = m
    for k in range(1, len(start)):
        start[k] = max(start[k], start[k - 1])
    out = [[] for _ in paras]
    for k, (i, pos, key) in enumerate(toks):
        end = last[k] + 0.2
        if k + 1 < len(toks):
            end = min(end, start[k + 1])
        out[i].append([pos, key, start[k], max(end, start[k] + 0.05)])
    bounds = [0.0]
    for i in range(1, len(paras)):
        if not out[i] or not out[i - 1]:
            return None
        bounds.append(max(bounds[-1] + 0.2, out[i - 1][-1][2] + 0.05, out[i][0][2] - 0.15))
    bounds.append(total)
    durs = [bounds[i + 1] - bounds[i] for i in range(len(paras))]
    if min(durs) <= 0:
        return None
    return out, durs, share


def word_times(audio, paras, log=print):
    """(слова по абзацам, длительности абзацев) по реальной озвучке или None. Результат кэшируется на время процесса."""
    try:
        if not os.path.exists(os.path.join(ASR_DIR, "venv", "bin", "python")):
            return None
        total = _duration(audio)
        key = (tuple(paras), int(round(total)))   # склейка в wav и mp3 одной озвучки: одно распознавание
        if key not in _CACHE:
            t0 = time.time()
            res = align(paras, recognize(audio), total)
            if res:
                log("видео: время слов по распознаванию: совпало %.0f%% букв, %.0f с" % (res[2] * 100, time.time() - t0))
                _CACHE[key] = (res[0], res[1])
            else:
                log("видео: распознанное плохо сходится с текстом, оценка по паузам")
                _CACHE[key] = None
        return _CACHE[key]
    except Exception as e:
        log("видео: распознавание не сработало (%s: %s), оценка по паузам" % (type(e).__name__, str(e)[:140]))
        return None


if __name__ == "__main__":
    if len(sys.argv) == 3 and sys.argv[1] == "--worker":
        _worker(sys.argv[2])
    else:
        print(__doc__)
