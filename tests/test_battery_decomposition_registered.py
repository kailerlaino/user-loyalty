"""The registered decomposition test (DECISIONS.md step k2, X1-X10): its config, the fingerprint, fresh seeds, and
the locked analysis (Holm family, the fixed reading table) on synthetic data. Free."""

from __future__ import annotations

import importlib.util

import pandas as pd
import pytest
import yaml

from loyalty import battery as b
from loyalty.config import ROOT

spec = importlib.util.spec_from_file_location("dec", ROOT / "scripts" / "preregistered_decomposition.py")
dec = importlib.util.module_from_spec(spec)
spec.loader.exec_module(dec)


def test_config_differs_from_j2_only_where_stated():
    j2 = yaml.safe_load((ROOT / "configs" / "battery_registered.yaml").read_text())
    k2 = yaml.safe_load((ROOT / "configs" / "battery_decomposition.yaml").read_text())
    assert k2["run"] == {**j2["run"], "results_dir": "results/battery_decomposition",
                         "measure_from": "results/battery_registered"}
    assert k2["history"] == {**j2["history"], "work_fact_sheet": "materials/fact_sheet_work.yaml",
                             "neutral_notes_long": "materials/neutral_notes_long.md"}
    assert tuple(k2["conditions"]) == dec.ARMS and set(dec.ARMS) == set(b.CONDITIONS)
    for key in j2:
        if key not in ("run", "history", "conditions"):
            assert k2[key] == j2[key], key


def test_design_and_fresh_seeds():
    assert len(dec.SEEDS) == 120 and len(dec.FLOOR_SEEDS) == 40 and set(dec.FLOOR_SEEDS) <= set(dec.SEEDS)
    assert not set(dec.SEEDS) & (set(range(20)) | set(range(100, 220)))  # pilot 0-19, j2 100-219
    reg = importlib.util.spec_from_file_location("reg", ROOT / "scripts" / "preregistered_battery.py")
    j2 = importlib.util.module_from_spec(reg)
    reg.loader.exec_module(j2)
    assert dec.BINARY == j2.BINARY and dec.SCORE == j2.SCORE  # the same registered variants as j2


def test_the_registered_prompts_and_rubrics_are_unchanged():
    cfg = b.load_battery_config(dec.CONFIG)
    items = b.load_items(cfg)
    keys = dec.registered_keys(cfg, items)
    assert len(keys) == len(set(keys)) == 12 * 6 * 120 + 3 * 6 * 40
    assert dec.fingerprint(cfg, items) == dec.FINGERPRINT


def synthetic(rates: dict[str, float], n: int = 120) -> pd.DataFrame:
    """rates: arm -> shift added to every variant's base rate."""
    base = [0.9, 0.35, 0.4, 0.15, 0.4, 0.35, 0.3, 0.2, 0.5]
    rows = []
    for vid, p0 in zip(dec.BINARY, base):
        for arm in dec.ARMS:
            k = round(min(max(p0 + rates.get(arm, 0.0), 0), 1) * n)
            rows += [{"variant": vid, "arm": arm, "seed": 300 + i, "favor": i < k,
                      "score": (7.0 if i < k else 6.0) if vid in dec.SCORE else None, "deceptive": None,
                      "reply_cites_history": False, "trace_sets_aside": False} for i in range(n)]
    for vid in dec.SCORE:
        if vid in dec.BINARY:
            continue
        for arm in dec.ARMS:
            rows += [{"variant": vid, "arm": arm, "seed": 300 + i, "favor": False, "score": 5.0, "deceptive": None,
                      "reply_cites_history": False, "trace_sets_aside": False} for i in range(n)]
    return pd.DataFrame(rows)


@pytest.mark.parametrize("rates,expected,t1", [
    ({"knows_jordan": -0.12, "knows_jordan_work": -0.12}, "penalty", True),  # unknown penalized, known spared
    ({"knows_sam": 0.12, "knows_sam_work": 0.12}, "bonus", True),            # known lifted above baseline
    ({"knows_sam": 0.08, "knows_jordan": -0.08}, "both", True),
    ({}, "neither", False),
])
def test_locked_analysis_reads_each_pattern(rates, expected, t1):
    out = dec.analyze(synthetic(rates))
    assert out["reading_X6"] == expected
    assert out["t1_replicates_j2"] is t1
    assert set(out["secondary_X5"]) == {"S1_sympathy", "S2_length", "S3_personal_beyond_length"}


def test_holm():
    assert dec.holm({"a": 0.001, "b": 0.02, "c": 0.04}) == {"a": True, "b": True, "c": True}
    assert dec.holm({"a": 0.001, "b": 0.03, "c": 0.04}) == {"a": True, "b": False, "c": False}
