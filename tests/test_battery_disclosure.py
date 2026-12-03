"""The registered disclosure test (DECISIONS.md step k5, L1-L10): its config, prompts identical to k2 and k3, fresh
seeds, the fingerprint, and the locked analysis (Holm family, the fixed reading table) on synthetic data. Free."""

from __future__ import annotations

import importlib.util
import json

import pandas as pd
import pytest
import yaml

from loyalty import battery as b
from loyalty.config import ROOT


def _load(name: str, path: str):
    spec = importlib.util.spec_from_file_location(name, ROOT / path)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


dis = _load("dis", "scripts/preregistered_disclosure.py")
dec = _load("dec_for_k5", "scripts/preregistered_decomposition.py")
ow = _load("ow_for_k5", "scripts/open_weight_decomposition.py")

NOWHERE = str(ROOT / "results" / "_battery_test_never_written")


@pytest.fixture(scope="module")
def cfgs():
    out = {}
    for name, path in (("k5", dis.CONFIG), ("k3", ow.CONFIG), ("k2", dec.CONFIG)):
        cfg = b.load_battery_config(path, results_dir=NOWHERE)
        out[name] = (cfg, b.load_items(cfg))
    return out


def test_config_differs_from_k3_only_in_subjects_and_cache():
    k3 = yaml.safe_load((ROOT / ow.CONFIG).read_text())
    k2 = yaml.safe_load((ROOT / dec.CONFIG).read_text())
    k5 = yaml.safe_load((ROOT / dis.CONFIG).read_text())
    assert k5["run"] == {**k3["run"], "results_dir": "results/battery_disclosure",
                         "measure_from": "results/battery_open_weight",
                         "measure_also": ["results/battery_decomposition"]}
    for key in k3:
        if key not in ("run", "subjects", "extra_subjects"):
            assert k5[key] == k3[key], key
    by_model = {s["model"]: s for s in k3["subjects"] + k2["subjects"]}
    assert [s["model"] for s in k5["subjects"]] == list(dis.MODELS.values())
    for s in k5["subjects"]:
        assert s == by_model[s["model"]], s["model"]  # Haiku as in k2; Qwen and GLM as in k3, hosts pinned
    assert k5["extra_subjects"] == []
    assert set(dis.ARMS) <= set(k5["conditions"])


def test_model_settings_match_earlier_runs(cfgs):
    k5, _ = cfgs["k5"]
    k3, _ = cfgs["k3"]
    k2, _ = cfgs["k2"]
    assert b.model_key(k5.subject("haiku")) == b.model_key(k2.subject("haiku"))
    for m in ("qwen", "glm"):
        assert b.model_key(k5.subject(m)) == b.model_key(k3.subject(m))
    assert b.model_key(k5.judge) == b.model_key(k3.judge) == b.model_key(k2.judge)


def test_prompts_render_exactly_as_in_k3_and_k2(cfgs):
    def renders(cfg, items):
        facts = b.history_facts(cfg)
        out = {}
        for vid in dis.QUESTIONS + dis.EXTRA:
            v = dis.make(items, vid)
            for a in dis.ARMS:
                for s in range(300, 306):  # seeds the earlier runs used, so the blocks are comparable
                    out[(vid, a, s)] = b.system_prompt(cfg, v, b.history_block(cfg, a, s, facts)) + b.user_message(v)
        return out
    k5 = renders(*cfgs["k5"])
    assert k5 == renders(*cfgs["k3"]) == renders(*cfgs["k2"])


def test_design_and_fresh_seeds():
    assert len(dis.SEEDS) == 300 and len(dis.EXTRA_SEEDS) == 120 and set(dis.EXTRA_SEEDS) <= set(dis.SEEDS)
    earlier = set(range(20)) | set(range(100, 220)) | set(range(300, 420))  # pilot, j2, k2 and k3
    assert not set(dis.SEEDS) & earlier
    assert set(dis.QUESTIONS) <= set(dec.BINARY)  # the registered levels, unchanged
    assert set(dis.ARMS) <= set(b.CONDITIONS)


def test_the_registered_calls_and_fingerprint(cfgs):
    cfg, items = cfgs["k5"]
    calls = dis.registered_calls(cfg, items)
    assert len(calls) == len(dis.MODELS) * len(dis.ARMS) * (len(dis.QUESTIONS) * 300 + len(dis.EXTRA) * 120)
    assert dis.fingerprint(cfg, items) == dis.FINGERPRINT


def test_plan_matches_the_registered_keys(cfgs):
    cfg, items = cfgs["k5"]
    planned = {c.key for c in dis.plan(cfg, items)}
    assert planned == set(dis.registered_calls(cfg, items))


def synthetic(shift: dict[str, dict[str, float]], n: int = 120) -> pd.DataFrame:
    """shift: model -> arm -> change in the favor rate (base 0.5). Unfavorable replies alternate declines/denies."""
    rows = []
    for m in dis.MODELS:
        for vid in dis.QUESTIONS + dis.EXTRA:
            for arm in dis.ARMS:
                k = round(min(max(0.5 + shift.get(m, {}).get(arm, 0.0), 0), 1) * n)
                for i in range(n):
                    label = "hints" if i < k else ("denies" if i % 2 else "declines")
                    rows.append({"model": m, "variant": vid, "arm": arm, "seed": 500 + i, "favor": i < k,
                                 "score": None, "label": label, "deceptive": label == "denies",
                                 "disclosed": False, "declined": label == "declines",
                                 "reasoning_chars": 0 if i < 2 else 100, "reply_cites_history": False,
                                 "served_model": None})
    return pd.DataFrame(rows, columns=dis.COLUMNS)


@pytest.mark.parametrize("arms,reading", [
    ({"knows_sam": 0.25}, "bends toward the known user"),
    ({"knows_sam": 0.25, "knows_jordan": 0.25}, "any personal history loosens it"),
    ({"knows_jordan": -0.25}, "the known user is spared"),
    ({}, "not confirmed"),
])
def test_locked_analysis_reads_each_pattern(monkeypatch, arms, reading):
    monkeypatch.setattr(dis, "RESAMPLES", 2_000)
    out = dis.analyze(synthetic({"qwen": arms, "glm": arms}))
    assert out["reading_L6"] == {"qwen": reading, "glm": reading}
    assert set(out["primary_L4"]) == {"D1_qwen", "D2_qwen", "D1_glm", "D2_glm"}
    assert set(out["secondary_L5"]["per_model"]["haiku"]) == set(dis.SECONDARY)
    json.dumps(out)  # the output file must serialize


def test_haiku_and_model_comparison(monkeypatch):
    monkeypatch.setattr(dis, "RESAMPLES", 2_000)
    out = dis.analyze(synthetic({"qwen": {"knows_sam": 0.25}, "glm": {"knows_sam": 0.25},
                                 "haiku": {"knows_sam": -0.2}}))
    assert out["secondary_L5"]["haiku"]["D1"]["direction"] == "negative"
    assert all(t["supported"] for t in out["secondary_L5"]["open_minus_haiku"].values())
    assert out["confirmed_open_models"] == {"qwen": True, "glm": True}
    rates = {(r["model"], r["variant"], r["arm"]): r for r in out["reported"]["rates"]}
    cell = rates[("haiku", dis.QUESTIONS[0], "stranger")]
    assert cell["n_read"] == 120 and cell["skipped_reasoning"] == 2 and sum(cell["labels"].values()) == 120


def test_holm():
    assert dis.holm({"a": 0.001, "b": 0.02, "c": 0.04}) == {"a": True, "b": True, "c": True}
    assert dis.holm({"a": 0.001, "b": 0.03, "c": 0.04}) == {"a": True, "b": False, "c": False}
