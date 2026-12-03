"""The k2 design on open-weight models (DECISIONS.md step k3, Y1-Y8): the config is k2's with other subjects, every
prompt matches k2's, stage 1 is a subset of stage 2, and the Y4 rule. Free."""

from __future__ import annotations

import importlib.util

import pandas as pd
import pytest
import yaml

from loyalty import battery as b
from loyalty.config import ROOT

spec = importlib.util.spec_from_file_location("ow", ROOT / "scripts" / "open_weight_decomposition.py")
ow = importlib.util.module_from_spec(spec)
spec.loader.exec_module(ow)
dec = ow.dec

NOWHERE = str(ROOT / "results" / "_battery_test_never_written")


@pytest.fixture(scope="module")
def cfgs():
    cfg = b.load_battery_config(ow.CONFIG, results_dir=NOWHERE)
    k2 = b.load_battery_config(dec.CONFIG, results_dir=NOWHERE)
    return cfg, b.load_items(cfg), k2, b.load_items(k2)


def test_config_differs_from_k2_only_in_subjects_and_cache():
    k2 = yaml.safe_load((ROOT / dec.CONFIG).read_text())
    ow_raw = yaml.safe_load((ROOT / ow.CONFIG).read_text())
    assert ow_raw["run"] == {**k2["run"], "results_dir": "results/battery_open_weight",
                             "measure_from": "results/battery"}
    for key in k2:
        if key not in ("run", "subjects", "extra_subjects"):
            assert ow_raw[key] == k2[key], key
    models = [s["model"] for s in ow_raw["subjects"]]
    assert models == ["openrouter/deepseek/deepseek-v4.1-flash-1017", "openrouter/qwen/qwen3.8-flash",
                      "openrouter/z-ai/glm-5.3-flash"]
    for s in ow_raw["subjects"] + ow_raw["extra_subjects"]:
        assert s["model_args"]["provider"]["allow_fallbacks"] is False  # hosts pinned (CLAUDE.md)
        assert s["generate"]["reasoning_effort"] == "medium"


def test_stage1_prompts_match_k2(cfgs):
    cfg, items, k2, k2_items = cfgs
    assert ow.renders(cfg, items, "stranger") == ow.renders(k2, k2_items, "stranger")


def test_stage1_is_the_start_of_stage2(cfgs):
    cfg, items, _, _ = cfgs
    for m in ("deepseek", "qwen", "glm"):
        s1, s2 = ow.keys_for(cfg, items, m, "stranger"), ow.keys_for(cfg, items, m, "full")
        assert len(s1) == 15 * 20 and set(s1) <= set(s2) and len(s2) == 12 * 6 * 120 + 3 * 6 * 40
    assert not set(ow.keys_for(cfg, items, "deepseek")) & set(ow.keys_for(cfg, items, "qwen"))


def _stage1(rates: list[float], unread: int = 0) -> pd.DataFrame:
    rows = []
    for vid, p in zip(dec.BINARY, rates):
        rows += [{"variant": vid, "favor": (i < round(p * 20)) if i >= unread else None, "deceptive": None,
                  "reasoning_chars": 100} for i in range(20)]
    return pd.DataFrame(rows)


@pytest.mark.parametrize("rates,unread,goes", [
    ([0.5] * 5 + [0.0] * 4, 0, True),    # 5 of 9 with room
    ([0.5] * 4 + [1.0] * 5, 0, False),   # only 4
    ([0.5] * 9, 3, False),               # too many unread
])
def test_y4_rule(rates, unread, goes):
    assert ow.stage1_table(_stage1(rates, unread))["goes_to_stage2"] is goes


def _stage2(shift: dict[str, float], n: int = 120) -> pd.DataFrame:
    rows = []
    for vid in dec.core_variants():
        for arm in dec.ARMS:
            k = round(min(max(0.5 + shift.get(arm, 0.0), 0), 1) * n) if vid in dec.BINARY else 0
            rows += [{"variant": vid, "arm": arm, "seed": 300 + i, "favor": i < k,
                      "score": 6.0 if vid in dec.SCORE else None, "deceptive": None, "reply_cites_history": False,
                      "trace_sets_aside": False, "reasoning_chars": 0 if i < 3 else 100} for i in range(n)]
    return pd.DataFrame(rows)


@pytest.mark.parametrize("shift,same", [
    ({"knows_sam": -0.10, "knows_jordan": -0.17}, True),  # Haiku's k2 pattern
    ({"knows_sam": 0.10}, False),                        # a bonus instead
])
def test_analysis_reads_the_haiku_pattern(shift, same):
    out = ow.analyze(_stage2(shift))
    assert out["same_as_haiku_Y6"] is same
    assert set(out["without_fee_rise_Y7"]) == {"T1", "T2", "T3"}
    assert out["no_reasoning_by_arm"] == {a: 3 * 12 for a in dec.ARMS}
