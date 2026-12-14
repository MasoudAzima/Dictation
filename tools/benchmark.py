"""Reproducible speech-engine benchmark runner (Phase 2).

Single-config mode (back-compatible):
  server\\.venv\\Scripts\\python.exe tools\\benchmark.py --device cpu --cpu-compute int8 --reps 3 --warmup 1

Focused matrix mode (screening -> finalists -> sensitivity -> concurrency):
  server\\.venv\\Scripts\\python.exe tools\\benchmark.py --matrix focused

Transcripts are never printed or written; outputs carry metrics/timings only.
Live-streaming metrics are reported as not-measured: there is no streaming
pipeline in the product (batch dictation), and this runner does not fake one.
"""
import argparse
import csv
import json
import math
import platform
import re
import sys
import time
import unicodedata
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timezone
from importlib import metadata
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "server"))

LIMITATIONS = [
    "Dataset: only the bundled FLEURS fa clips (6 files, 3 distinct references).",
    "English / mixed / technical / noise / fast / slow / accent categories: not measured (no verified samples).",
    "Live streaming latency, partial stability, duplication and reconnection: not measured (no streaming pipeline exists).",
    "GPU rows are measured only on hosts where CUDA is usable; elsewhere they are recorded as skipped.",
]


# -- text normalization / scoring ------------------------------------------

_DIGIT_MAP = {}
for _i in range(10):
    for _base in (0x0660, 0x06F0, 0xFF10, 0x0966):
        _DIGIT_MAP[chr(_base + _i)] = str(_i)

_FA_MAP = {
    "\u064a": "\u06cc",  # ي -> ی
    "\u0643": "\u06a9",  # ك -> ک
    "\u0649": "\u06cc",  # ى -> ی
    "\u0626": "\u06cc",  # ئ -> ی
    "\u0629": "\u0647",  # ة -> ه
    "\u0623": "\u0627",  # أ -> ا
    "\u0625": "\u0627",  # إ -> ا
    "\u0671": "\u0627",  # ٱ -> ا
    "\u0624": "\u0648",  # ؤ -> و
    "\u0640": "",        # tatweel
    "\u200d": "",        # ZWJ
    "\u200c": " ",       # ZWNJ (half-space) -> separator for scoring
}
_DIACRITICS = {chr(c): "" for c in range(0x064B, 0x0660)}
_DIACRITICS["\u0670"] = ""


def _is_persian(text: str) -> bool:
    return any("\u0600" <= ch <= "\u06ff" for ch in text)


def normalize_text(text: str, language: str = "auto") -> str:
    """Scoring normalization. Does not convert number words to digits."""
    lang = (language or "auto").lower()
    persian = lang == "fa" or (lang == "auto" and _is_persian(text))
    out = text.translate(str.maketrans(_DIGIT_MAP))
    if persian:
        out = out.translate(str.maketrans(_FA_MAP)).translate(str.maketrans(_DIACRITICS))
    out = out.lower()
    out = "".join(" " if unicodedata.category(ch).startswith("P") else ch for ch in out)
    return re.sub(r"\s+", " ", out).strip()


def normalize_raw(text: str) -> str:
    """Raw scoring form: whitespace collapse only (case/punctuation kept)."""
    return " ".join((text or "").strip().split())


def edits(a, b) -> int:
    """Levenshtein distance over a token/char sequence (small inputs only)."""
    if len(a) < len(b):
        a, b = b, a
    previous = list(range(len(b) + 1))
    for i, ca in enumerate(a, 1):
        current = [i]
        for j, cb in enumerate(b, 1):
            current.append(min(previous[j] + 1, current[j - 1] + 1,
                               previous[j - 1] + (ca != cb)))
        previous = current
    return previous[-1]


def _rates(ref_tokens, hyp_tokens, ref_chars, hyp_chars):
    return {
        "wer": round(edits(ref_tokens, hyp_tokens) / len(ref_tokens), 4) if ref_tokens else None,
        "cer": round(edits(ref_chars, hyp_chars) / len(ref_chars), 4) if ref_chars else None,
    }


def score_pair(reference: str, hypothesis: str, language: str = "auto") -> dict:
    raw_ref, raw_hyp = normalize_raw(reference), normalize_raw(hypothesis)
    norm_ref = normalize_text(reference, language)
    norm_hyp = normalize_text(hypothesis, language)
    raw = _rates(raw_ref.split(), raw_hyp.split(), raw_ref, raw_hyp)
    norm = _rates(norm_ref.split(), norm_hyp.split(), norm_ref, norm_hyp)
    return {"raw_wer": raw["wer"], "raw_cer": raw["cer"],
            "wer": norm["wer"], "cer": norm["cer"]}


def corpus_scores(pairs) -> dict:
    """Aggregate WER/CER over (reference, hypothesis, language) triples."""
    totals = {"raw_wer": [0, 0], "raw_cer": [0, 0], "wer": [0, 0], "cer": [0, 0]}

    def add(key, ref, hyp):
        totals[key][0] += edits(ref, hyp)
        totals[key][1] += len(ref)

    for ref, hyp, lang in pairs:
        raw_r, raw_h = normalize_raw(ref), normalize_raw(hyp)
        norm_r, norm_h = normalize_text(ref, lang), normalize_text(hyp, lang)
        add("raw_wer", raw_r.split(), raw_h.split())
        add("raw_cer", raw_r, raw_h)
        add("wer", norm_r.split(), norm_h.split())
        add("cer", norm_r, norm_h)
    return {k: (round(e / n, 4) if n else None) for k, (e, n) in totals.items()}


def percentile(values, pct):
    if not values:
        return None
    ordered = sorted(values)
    rank = max(0, math.ceil(pct / 100 * len(ordered)) - 1)
    return round(ordered[rank], 4)


def summarize(values) -> dict:
    if not values:
        return {"count": 0, "median": None, "mean": None, "p95": None, "min": None, "max": None}
    return {"count": len(values), "median": percentile(values, 50),
            "mean": round(sum(values) / len(values), 4), "p95": percentile(values, 95),
            "min": round(min(values), 4), "max": round(max(values), 4)}


# -- system probes ----------------------------------------------------------

def process_memory_mb():
    """(current, peak) working set of this process in MB, or (None, None)."""
    try:
        if sys.platform.startswith("win"):
            import ctypes
            from ctypes import wintypes

            class _Counters(ctypes.Structure):
                _fields_ = [("cb", ctypes.c_ulong), ("page_faults", ctypes.c_ulong),
                            ("peak_ws", ctypes.c_size_t), ("ws", ctypes.c_size_t),
                            ("quota_peak_paged", ctypes.c_size_t),
                            ("quota_paged", ctypes.c_size_t),
                            ("quota_peak_nonpaged", ctypes.c_size_t),
                            ("quota_nonpaged", ctypes.c_size_t),
                            ("pagefile", ctypes.c_size_t), ("peak_pagefile", ctypes.c_size_t)]

            counters = _Counters()
            counters.cb = ctypes.sizeof(counters)
            kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
            kernel32.GetCurrentProcess.restype = wintypes.HANDLE
            handle = kernel32.GetCurrentProcess()
            psapi = ctypes.WinDLL("psapi", use_last_error=True)
            psapi.GetProcessMemoryInfo.argtypes = [wintypes.HANDLE,
                                                   ctypes.POINTER(_Counters), wintypes.DWORD]
            psapi.GetProcessMemoryInfo.restype = wintypes.BOOL
            if psapi.GetProcessMemoryInfo(handle, ctypes.byref(counters), counters.cb):
                return round(counters.ws / 1048576, 1), round(counters.peak_ws / 1048576, 1)
        else:
            import resource
            peak = round(resource.getrusage(resource.RUSAGE_SELF).ru_maxrss / 1024, 1)
            return peak, peak
    except Exception:
        return None, None
    return None, None


def probe_duration(path) -> float:
    import av
    duration = 0.0
    with av.open(str(path)) as container:
        for frame in container.decode(audio=0):
            duration += frame.samples / frame.sample_rate
    return duration


def _pkg_version(name):
    try:
        return metadata.version(name)
    except Exception:
        return None


# -- benchmark core ---------------------------------------------------------

_CONFIG_ATTRS = ("DEVICE", "COMPUTE", "CPU_COMPUTE", "GPU_COMPUTE", "CPU_THREADS",
                 "CPU_WORKERS", "GPU_DEVICE_INDEX", "MODEL_NAME", "LANGUAGE")


def _snapshot(config):
    return {name: getattr(config, name, None) for name in _CONFIG_ATTRS}


def _apply(config, base, overrides):
    for name, value in base.items():
        setattr(config, name, value)
    mapping = {"device": "DEVICE", "compute": "COMPUTE", "cpu_compute": "CPU_COMPUTE",
               "gpu_compute": "GPU_COMPUTE", "threads": "CPU_THREADS",
               "workers": "CPU_WORKERS", "gpu_index": "GPU_DEVICE_INDEX",
               "model": "MODEL_NAME", "language": "LANGUAGE"}
    engine_mod = None
    for key, value in (overrides or {}).items():
        if value is None and key in ("compute", "cpu_compute", "gpu_compute"):
            value = None
        if key == "device" and value is not None:
            from app import engine as _em
            engine_mod = _em
            value = _em.normalize_device(value)
        setattr(config, mapping[key], value)


def load_entries(samples_dir, manifest_arg, limit):
    samples_dir = Path(samples_dir)
    manifest = Path(manifest_arg) if manifest_arg else samples_dir / "manifest.jsonl"
    entries = []
    for line in manifest.read_text(encoding="utf-8").splitlines():
        if not line.strip():
            continue
        item = json.loads(line)
        item.setdefault("language", "fa")
        item.setdefault("category", item["language"])
        item["_path"] = str(samples_dir / item["file"])
        entries.append(item)
    return entries[:limit] if limit else entries


def run_config(label, base, overrides, entries, reps=1, warmup=0, options=None,
               phase="final", samples_dir=None):
    from app import config, engine as engine_mod, hardware

    options = options or {}
    _apply(config, base, overrides)
    eng = engine_mod.FasterWhisperEngine()
    preflight = eng.describe()
    result = {"label": label, "phase": phase, "status": "skipped", "options": options,
              "overrides": {k: v for k, v in (overrides or {}).items()},
              "configured_device": preflight["configured_device"],
              "validation_errors": preflight["validation_errors"]}
    if preflight["validation_errors"]:
        result["reason"] = "; ".join(preflight["validation_errors"])
        return result

    rss_before, _ = process_memory_mb()
    cpu_before = time.process_time()
    started = time.perf_counter()
    try:
        eng.initialize()
    except Exception as exc:
        result.update(status="error", error_type=type(exc).__name__)
        return result
    load_seconds = round(time.perf_counter() - started, 3)

    process_times = {i: [] for i in range(len(entries))}
    pairs_by_category = {}
    first_scores = {}
    errors = []
    try:
        for _ in range(warmup):
            if entries:
                eng.transcribe(entries[0]["_path"], entries[0].get("language"), **options)
        wall_before = time.perf_counter()
        cpu_start = time.process_time()
        for rep in range(reps):
            for idx, entry in enumerate(entries):
                t0 = time.perf_counter()
                try:
                    text, _dur, _lang = eng.transcribe(
                        entry["_path"], entry.get("language"), **options)
                except Exception as exc:
                    errors.append({"file": entry["file"], "error_type": type(exc).__name__})
                    continue
                elapsed = round(time.perf_counter() - t0, 3)
                process_times[idx].append(elapsed)
                if rep == 0:
                    lang = entry.get("language", "auto")
                    pairs_by_category.setdefault(entry.get("category", lang), []).append(
                        (entry.get("reference", ""), text, lang))
                    first_scores[idx] = score_pair(entry.get("reference", ""), text, lang)
        wall_seconds = time.perf_counter() - wall_before
        cpu_seconds = time.process_time() - cpu_start
    finally:
        info = eng.get_device_info()
        _rss_now, rss_peak = process_memory_mb()
        eng.shutdown()

    rows = []
    all_times, all_rtfs = [], []
    for idx, entry in enumerate(entries):
        times = process_times[idx]
        if not times:
            continue
        audio_sec = probe_duration(entry["_path"])
        median_t = percentile(times, 50)
        rtf = round(median_t / audio_sec, 4) if audio_sec else None
        all_times.extend(times)
        if rtf is not None:
            all_rtfs.append(rtf)
        rows.append({"file": entry["file"], "category": entry.get("category"),
                     "language": entry.get("language"), "audio_sec": round(audio_sec, 3),
                     "process_sec_median": median_t, "process_sec": summarize(times),
                     "rtf": rtf, **(first_scores.get(idx) or {})})

    by_category = {cat: corpus_scores(pairs) for cat, pairs in pairs_by_category.items()}
    flat_pairs = [pair for pairs in pairs_by_category.values() for pair in pairs]
    result.update(
        status="ok" if rows and not errors else "error",
        intended_device=preflight.get("intended_device"),
        active_device=info["device_active"], compute_type=info["compute_type"],
        reason=info["device_reason"], model=info["model"],
        cpu_threads=preflight.get("cpu_threads"), cpu_workers=preflight.get("cpu_workers"),
        gpu_index=preflight.get("gpu_index"),
        load_seconds=load_seconds, reps=reps, warmup=warmup,
        rss_mb={"before_load": rss_before, "peak": rss_peak},
        cpu_utilization={"wall_seconds": round(wall_seconds, 3),
                         "cpu_seconds": round(cpu_seconds, 3),
                         "pct_of_one_core": round(cpu_seconds / wall_seconds * 100, 1) if wall_seconds else None},
        gpu_before=preflight.get("hardware", {}).get("gpu"),
        gpu_after=hardware.gpu_devices(),
        timing={"process_sec": summarize(all_times), "rtf": summarize(all_rtfs),
                "total_audio_sec": round(sum(r["audio_sec"] for r in rows), 3)},
        accuracy=corpus_scores(flat_pairs), accuracy_by_category=by_category,
        samples=rows, errors=errors)
    return result


def run_concurrency(label, base, overrides, entries, levels):
    from app import config, engine as engine_mod

    _apply(config, base, overrides)
    eng = engine_mod.FasterWhisperEngine()
    preflight = eng.describe()
    if preflight["validation_errors"]:
        return {"label": label, "status": "skipped",
                "reason": "; ".join(preflight["validation_errors"])}
    eng.initialize()
    results = []
    try:
        for level in levels:
            latencies, error_types = [], {}

            def submit(entry):
                t0 = time.perf_counter()
                try:
                    eng.transcribe(entry["_path"], entry.get("language"))
                    return round(time.perf_counter() - t0, 3), None
                except Exception as exc:
                    return round(time.perf_counter() - t0, 3), type(exc).__name__

            started = time.perf_counter()
            with ThreadPoolExecutor(max_workers=level) as pool:
                for latency, error in pool.map(submit, entries):
                    latencies.append(latency)
                    if error:
                        error_types[error] = error_types.get(error, 0) + 1
            elapsed = time.perf_counter() - started
            audio_total = sum(probe_duration(e["_path"]) for e in entries)
            results.append({"label": label, "concurrency": level,
                            "workers": preflight.get("cpu_workers"),
                            "device_active": eng.get_device_info()["device_active"],
                            "tasks": len(entries), "errors": error_types,
                            "elapsed_sec": round(elapsed, 3),
                            "throughput_audio_sec_per_sec": round(audio_total / elapsed, 3) if elapsed else None,
                            "latency_sec": summarize(latencies)})
    finally:
        eng.shutdown()
    return {"label": label, "status": "ok", "results": results}


def run_matrix(base, entries, language):
    from app import hardware

    def cpu_cfg(label, compute, threads, workers=1):
        return {"label": label, "overrides": {"device": "cpu", "cpu_compute": compute,
                                              "compute": None, "threads": threads,
                                              "workers": workers}}

    screen_entries = entries[:2]
    screen_defs = [cpu_cfg("cpu-int8-t0", "int8", 0), cpu_cfg("cpu-int8-t4", "int8", 4),
                   cpu_cfg("cpu-int8-t8", "int8", 8), cpu_cfg("cpu-int8-t16", "int8", 16),
                   cpu_cfg("cpu-int8f32-t0", "int8_float32", 0), cpu_cfg("cpu-f32-t0", "float32", 0)]
    screening = [run_config(d["label"], base, d["overrides"], screen_entries,
                            reps=1, warmup=0, phase="screening") for d in screen_defs]

    int8_screened = [r for r in screening if r.get("status") == "ok"
                     and r["overrides"].get("cpu_compute") == "int8"]
    best_threads = 0
    if int8_screened:
        best = min(int8_screened, key=lambda r: (r["timing"]["rtf"]["median"] is None,
                                                 r["timing"]["rtf"]["median"]))
        best_threads = best["overrides"].get("threads", 0)

    finals = [
        run_config("cpu-int8-final", base,
                   {"device": "cpu", "cpu_compute": "int8", "compute": None,
                    "threads": best_threads, "workers": 1},
                   entries, reps=3, warmup=1, phase="final"),
        run_config("cpu-int8f32-final", base,
                   {"device": "cpu", "cpu_compute": "int8_float32", "compute": None,
                    "threads": best_threads, "workers": 1},
                   entries, reps=3, warmup=1, phase="final"),
        run_config("cpu-f32-reference", base,
                   {"device": "cpu", "cpu_compute": "float32", "compute": None,
                    "threads": best_threads, "workers": 1},
                   entries, reps=1, warmup=0, phase="reference"),
        run_config("cpu-int8-workers2", base,
                   {"device": "cpu", "cpu_compute": "int8", "compute": None,
                    "threads": best_threads, "workers": 2},
                   entries, reps=1, warmup=1, phase="final"),
    ]
    sensitivity = [
        run_config("cpu-int8-beam1", base,
                   {"device": "cpu", "cpu_compute": "int8", "compute": None,
                    "threads": best_threads, "workers": 1},
                   screen_entries, reps=1, warmup=0, options={"beam_size": 1}, phase="sensitivity"),
        run_config("cpu-int8-beam10", base,
                   {"device": "cpu", "cpu_compute": "int8", "compute": None,
                    "threads": best_threads, "workers": 1},
                   screen_entries, reps=1, warmup=0, options={"beam_size": 10}, phase="sensitivity"),
        run_config("cpu-int8-novad", base,
                   {"device": "cpu", "cpu_compute": "int8", "compute": None,
                    "threads": best_threads, "workers": 1},
                   screen_entries, reps=1, warmup=0, options={"vad_filter": False}, phase="sensitivity"),
    ]

    cuda = hardware.cuda()
    gpu_rows = []
    if cuda.get("available"):
        for label, compute in (("gpu-float16", "float16"), ("gpu-int8f16", "int8_float16")):
            if compute in cuda.get("compute_types", []):
                gpu_rows.append(run_config(label, base,
                                           {"device": "cuda", "gpu_compute": compute,
                                            "compute": None},
                                           entries, reps=1, warmup=1, phase="gpu"))
            else:
                gpu_rows.append({"label": label, "phase": "gpu", "status": "skipped",
                                 "reason": f"compute type {compute} not supported"})
    else:
        gpu_rows.append({"label": "gpu-float16", "phase": "gpu", "status": "skipped",
                         "reason": f"CUDA unusable here: {cuda.get('reason')}"})

    concurrency = [
        run_concurrency("cpu-int8-workers1", base,
                        {"device": "cpu", "cpu_compute": "int8", "compute": None,
                         "threads": best_threads, "workers": 1}, entries, [2, 4]),
        run_concurrency("cpu-int8-workers2", base,
                        {"device": "cpu", "cpu_compute": "int8", "compute": None,
                         "threads": best_threads, "workers": 2}, entries, [2, 4]),
    ]
    return {"screening": screening, "configs": screening + finals + sensitivity + gpu_rows,
            "concurrency": concurrency, "best_screened_threads": best_threads}


# -- output writers ---------------------------------------------------------

def write_csv_file(path, result):
    fields = ["label", "phase", "status", "file", "category", "language", "device_active",
              "compute_type", "cpu_threads", "cpu_workers", "load_seconds",
              "audio_sec", "process_sec_median", "rtf", "raw_wer", "raw_cer", "wer", "cer"]
    with open(path, "w", newline="", encoding="utf-8") as fh:
        writer = csv.DictWriter(fh, fieldnames=fields)
        writer.writeheader()
        for cfg in result.get("configs", []):
            common = {k: cfg.get(k) for k in
                      ("label", "phase", "status", "device_active", "compute_type",
                       "cpu_threads", "cpu_workers", "load_seconds")}
            if cfg.get("samples"):
                for row in cfg["samples"]:
                    writer.writerow({**common, **{k: row.get(k) for k in fields[3:]}})
            else:
                writer.writerow(common)


def _fmt(value):
    return "-" if value is None else str(value)


def write_markdown_file(path, result):
    lines = ["# Phase 2 benchmark report", "",
             f"Generated: {result['generated_at']}", "",
             "## Limitations", *[f"- {item}" for item in LIMITATIONS], "",
             "## Configurations", "",
             "| label | status | active | compute | threads | workers | load s | median RTF | P95 process s | WER | CER | raw WER | peak RSS MB |",
             "|---|---|---|---|---|---|---|---|---|---|---|---|---|"]
    for cfg in result.get("configs", []):
        timing = cfg.get("timing") or {}
        acc = cfg.get("accuracy") or {}
        lines.append("| " + " | ".join(_fmt(v) for v in (
            cfg.get("label"), cfg.get("status"), cfg.get("active_device"), cfg.get("compute_type"),
            cfg.get("cpu_threads"), cfg.get("cpu_workers"), cfg.get("load_seconds"),
            (timing.get("rtf") or {}).get("median"), (timing.get("process_sec") or {}).get("p95"),
            acc.get("wer"), acc.get("cer"), acc.get("raw_wer"),
            (cfg.get("rss_mb") or {}).get("peak"))) + " |")
    lines += ["", "## Concurrency", "",
              "| workers | concurrency | elapsed s | audio s/s | median latency s | P95 s | errors |",
              "|---|---|---|---|---|---|---|"]
    for block in result.get("concurrency", []):
        for row in block.get("results", []):
            lat = row.get("latency_sec") or {}
            lines.append("| " + " | ".join(_fmt(v) for v in (
                row.get("workers"), row.get("concurrency"), row.get("elapsed_sec"),
                row.get("throughput_audio_sec_per_sec"), lat.get("median"), lat.get("p95"),
                row.get("errors"))) + " |")
    env = result.get("environment", {})
    lines += ["", "## Environment", "```json", json.dumps(env, ensure_ascii=False, indent=2), "```", ""]
    Path(path).write_text("\n".join(lines), encoding="utf-8")


def environment_record(config, include_cuda):
    from app import hardware

    return {
        "generated_at": datetime.now(timezone.utc).isoformat(),
        "platform": platform.platform(),
        "python": platform.python_version(),
        "packages": {name: _pkg_version(name) for name in
                     ("faster-whisper", "ctranslate2", "onnxruntime", "av")},
        "hardware": hardware.summary(),
        "cuda": hardware.cuda() if include_cuda else
                {"available": None, "reason": "not probed (CPU-only run)"},
        "model_config": {"name": Path(str(config.MODEL_NAME)).name,
                         "configured_device": config.DEVICE},
    }


# -- CLI --------------------------------------------------------------------

def main(argv=None):
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--matrix", choices=["focused"])
    p.add_argument("--device", choices=["cpu", "cuda", "gpu", "auto"])
    p.add_argument("--compute")
    p.add_argument("--cpu-compute")
    p.add_argument("--gpu-compute")
    p.add_argument("--threads", type=int)
    p.add_argument("--workers", type=int)
    p.add_argument("--gpu-index", type=int)
    p.add_argument("--model")
    p.add_argument("--language")
    p.add_argument("--label", default="single")
    p.add_argument("--reps", type=int, default=1)
    p.add_argument("--warmup", type=int, default=0)
    p.add_argument("--beam-size", type=int)
    p.add_argument("--no-vad", action="store_true")
    p.add_argument("--concurrent-levels", default="",
                   help="comma list, e.g. 2,4 (single-config mode only)")
    p.add_argument("--samples-dir", default=str(ROOT / "samples"))
    p.add_argument("--manifest")
    p.add_argument("--limit", type=int, default=0)
    p.add_argument("--out")
    p.add_argument("--csv-out")
    p.add_argument("--report-out")
    args = p.parse_args(argv)

    from app import config

    base = _snapshot(config)
    entries = load_entries(args.samples_dir, args.manifest, args.limit)
    language = args.language or config.LANGUAGE

    result = {"schema_version": 1, "mode": "matrix-focused" if args.matrix else "single",
              "generated_at": datetime.now(timezone.utc).isoformat(),
              "dataset": {"samples_dir": str(Path(args.samples_dir).resolve()),
                          "count": len(entries),
                          "files": [e["file"] for e in entries],
                          "categories": sorted({e.get("category", "") for e in entries})},
              "limitations": LIMITATIONS}

    if args.matrix:
        from app import config as _cfg  # noqa: F401  (config already imported)
        matrix = run_matrix(base, entries, language)
        result["configs"] = matrix["configs"]
        result["screening_labels"] = [r["label"] for r in matrix["screening"]]
        result["best_screened_threads"] = matrix["best_screened_threads"]
        result["concurrency"] = matrix["concurrency"]
        result["environment"] = environment_record(config, include_cuda=True)
    else:
        overrides = {}
        for key in ("device", "compute", "cpu_compute", "gpu_compute", "threads",
                    "workers", "gpu_index", "model", "language"):
            value = getattr(args, key)
            if value is not None:
                overrides[key] = value
        options = {}
        if args.beam_size is not None:
            options["beam_size"] = args.beam_size
        if args.no_vad:
            options["vad_filter"] = False
        cfg_result = run_config(args.label, base, overrides, entries,
                                reps=max(1, args.reps), warmup=max(0, args.warmup),
                                options=options, phase="final")
        result["configs"] = [cfg_result]
        result["concurrency"] = []
        if args.concurrent_levels and cfg_result.get("status") == "ok":
            levels = [int(x) for x in args.concurrent_levels.split(",") if x.strip()]
            result["concurrency"] = [run_concurrency(args.label, base, overrides, entries, levels)]
        result["environment"] = environment_record(
            config, include_cuda=overrides.get("device") in ("cuda", "gpu", "auto"))

    out_path = args.out
    if args.matrix and not out_path:
        out_path = str(ROOT / "benchmark-results" / "phase2.json")
    if out_path:
        Path(out_path).parent.mkdir(parents=True, exist_ok=True)
        Path(out_path).write_text(json.dumps(result, ensure_ascii=False, indent=2) + "\n",
                                  encoding="utf-8")
        csv_path = args.csv_out or (str(Path(out_path).with_suffix(".csv")) if args.matrix else None)
        report_path = args.report_out or (str(Path(out_path).with_suffix(".md")) if args.matrix else None)
        if csv_path:
            write_csv_file(csv_path, result)
        if report_path:
            write_markdown_file(report_path, result)
    elif args.csv_out or args.report_out:
        if args.csv_out:
            write_csv_file(args.csv_out, result)
        if args.report_out:
            write_markdown_file(args.report_out, result)

    print(json.dumps(result, ensure_ascii=False, indent=2))
    return 0 if any(c.get("status") == "ok" for c in result.get("configs", [])) else 2


if __name__ == "__main__":
    raise SystemExit(main())
