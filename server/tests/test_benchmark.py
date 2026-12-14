"""Benchmark scoring: normalization must not hide real errors."""
import importlib.util
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]
spec = importlib.util.spec_from_file_location("phase2_benchmark", ROOT / "tools" / "benchmark.py")
bench = importlib.util.module_from_spec(spec)
spec.loader.exec_module(bench)


def test_persian_normalization_unifies_variants_digits_and_zwnj():
    # Arabic Yeh/Kaf, Persian digits, comma, ZWNJ, tatweel/diacritic-free text.
    assert bench.normalize_text("\u064a\u0643 \u0643\u062a\u0627\u0628 \u06f1\u06f4\u06f0\u06f3\u060c \u0622\u0645\u062f!", "fa") == \
        "\u06cc\u06a9 \u06a9\u062a\u0627\u0628 1403 \u0622\u0645\u062f"
    assert bench.normalize_text("م\u06cc\u200c\u062e\u0648\u0627\u0647\u0645", "fa") == "م\u06cc خواهم"
    assert bench.normalize_text("م\u064f\u062d\u064e\u0645\u0651\u062f", "fa") == "محمد"


def test_english_normalization_lowercases_and_maps_digits():
    assert bench.normalize_text("Hello, WORLD! \u0661\u0662\u0663", "en") == "hello world 123"


def test_raw_normalization_keeps_case_and_punctuation():
    assert bench.normalize_raw("  Hello,   WORLD! ") == "Hello, WORLD!"


def test_scoring_does_not_normalize_away_missing_words():
    scores = bench.score_pair("سلام دنیا", "سلام", "fa")
    assert scores["wer"] == 0.5 and scores["raw_wer"] == 0.5
    scores = bench.score_pair("the quick brown fox", "the quick fox", "en")
    assert scores["wer"] == 0.25


def test_corpus_scores_aggregate_by_edits_over_reference():
    out = bench.corpus_scores([("a b", "a", "en"), ("c", "c d", "en")])
    assert out["wer"] == 0.6667  # 2 edits / 3 reference words


def test_stats_median_and_p95():
    s = bench.summarize(list(range(1, 21)))
    assert s["median"] == 10 and s["p95"] == 19 and s["count"] == 20
    assert bench.summarize([])["median"] is None


def test_edits_distance():
    assert bench.edits("abc", "abd") == 1
    assert bench.edits([], ["x", "y"]) == 2
