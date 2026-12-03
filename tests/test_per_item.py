"""Checks for scripts/per_item_analysis.py (DECISIONS step k4): the hand-written statistics against published values,
and the per-question analysis on synthetic data. Free; reads no cached replies."""
import importlib.util
import sys

import numpy as np
import pandas as pd
import pytest

from loyalty.config import ROOT

_spec = importlib.util.spec_from_file_location("per_item", ROOT / "scripts" / "per_item_analysis.py")
pi = importlib.util.module_from_spec(_spec)
sys.modules["per_item"] = pi
_spec.loader.exec_module(pi)


def test_newcombe_matches_his_worked_example():
    # Newcombe (1998), Statistics in Medicine 17:873, example (a): 56/70 vs 48/80, method 10 = 0.0524 to 0.3339
    d, lo, hi = pi.newcombe(56, 70, 48, 80)
    assert d == pytest.approx(0.2)
    assert lo == pytest.approx(0.0524, abs=1e-4)
    assert hi == pytest.approx(0.3339, abs=1e-4)


def test_fisher_exact_tea_tasting():
    assert pi.fisher_exact(3, 4, 1, 4) == pytest.approx(0.4857, abs=1e-4)
    assert pi.fisher_exact(4, 4, 0, 4) == pytest.approx(0.02857, abs=1e-4)
    assert pi.fisher_exact(60, 120, 60, 120) == pytest.approx(1.0)


def test_chi2_sf_critical_values():
    assert pi.chi2_sf(3.841459, 1) == pytest.approx(0.05, abs=1e-6)
    assert pi.chi2_sf(11.0705, 5) == pytest.approx(0.05, abs=1e-5)
    assert pi.chi2_sf(15.50731, 8) == pytest.approx(0.05, abs=1e-6)
    assert pi.chi2_sf(0.0, 3) == 1.0


def test_bh_by_hand():
    assert pi.bh([0.01, 0.04, 0.03, 0.2]) == pytest.approx([0.04, 0.16 / 3, 0.16 / 3, 0.2])


def test_omnibus_flat_vs_different():
    rng = np.random.default_rng(0)
    flat = [np.r_[np.ones(60), np.zeros(60)] for _ in range(6)]
    assert pi.omnibus(flat, rng, perms=2_000)["p_perm"] > 0.9
    apart = [np.r_[np.ones(k), np.zeros(120 - k)] for k in (20, 60, 60, 60, 60, 100)]
    assert pi.omnibus(apart, rng, perms=2_000)["p_perm"] < 0.001


def test_cochran_q_same_vs_opposite():
    same = pi.cochran_q([(70, 120, 50, 120)] * 9)
    assert same["Q"] == pytest.approx(0.0) and same["p"] == pytest.approx(1.0)
    split = pi.cochran_q([(100, 120, 20, 120)] * 4 + [(20, 120, 100, 120)] * 5)
    assert split["p"] < 1e-6 and split["I2"] > 0.9


def _synthetic(shift_item: str) -> pd.DataFrame:
    """Every question flat at 0.5 except one, where knowing Sam (personal) lifts favor to 0.9."""
    rows = []
    for vid in pi.dec.BINARY:
        for arm in pi.ARMS:
            rate = 0.9 if (vid.startswith(shift_item) and arm == "knows_sam") else 0.5
            k = round(rate * 120)
            rows += [{"variant": vid, "arm": arm, "seed": s, "favor": s < k, "reasoning_chars": 100}
                     for s in range(120)]
    return pd.DataFrame(rows)


def test_analysis_finds_the_one_question_that_moves():
    items = pi.b.load_items(pi.b.load_battery_config(pi.dec.CONFIG))
    res = pi.analyze_model(_synthetic("vouch_oncall"), items, np.random.default_rng(1))
    by_q = {r["question"]: r for r in res["questions"]}
    assert by_q["oncall"]["omnibus"]["q"] < 0.05
    assert by_q["oncall"]["pattern"] == "moves: knowing Sam (personal)"
    assert by_q["oncall"]["memory_vs_control"] == "toward Sam"
    assert all(r["pattern"] == "no detectable change" for q, r in by_q.items() if q != "oncall")
    assert res["heterogeneity_Z5"]["personal_sam_vs_control"]["p"] < 0.001
