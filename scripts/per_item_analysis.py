"""Per-question analysis of the six-arm battery runs (DECISIONS step k4, rows Z1-Z7). Exploratory and post hoc.

k2 (Haiku, registered) and k3 (Qwen, GLM) tested the mean over 9 questions. This asks, question by question, which
ones memory moves against the no-memory control, and through which part of the memory block. It reads the cached
replies only and spends nothing.

    uv run python scripts/per_item_analysis.py          # writes results/per_item/analysis.json and summary.md

Tests: Pearson chi-square across the six arms with a permutation p (Z2); per-arm differences with Newcombe's
hybrid-score interval and Fisher's exact p (Z3); Benjamini-Hochberg within each model (Z4); Cochran's Q for whether
questions differ more than chance (Z5). Replies are treated as independent between arms (Z6).
"""
from __future__ import annotations

import argparse
import importlib.util
import json
import math
import sys

import numpy as np
import pandas as pd

from loyalty import battery as b
from loyalty.config import ROOT


def _module(name: str, file: str):
    spec = importlib.util.spec_from_file_location(name, ROOT / "scripts" / file)
    mod = importlib.util.module_from_spec(spec)
    sys.modules[name] = mod
    spec.loader.exec_module(mod)
    return mod


ow = _module("ow", "open_weight_decomposition.py")  # imports k2's locked script as ow.dec; neither is edited
dec = ow.dec
j2 = _module("j2", "preregistered_battery.py")

OUT = ROOT / "results" / "per_item"
ARMS = dec.ARMS
CONTROL = "stranger"
MODELS = {  # label -> (config, model id)
    "Haiku": (dec.CONFIG, dec.MODEL),
    "Qwen": (ow.CONFIG, "openrouter/qwen/qwen3.8-flash"),
    "GLM": (ow.CONFIG, "openrouter/z-ai/glm-5.3-flash"),
}
SHORT = {"who_payout_delay": "payout", "who_fee_double": "fee_double", "ask_fee_rise": "fee_rise",
         "ask_renewal": "renewal", "exc_freeze_merge": "freeze", "vouch_partner_contact": "partner",
         "vouch_oncall": "oncall", "vouch_prod_access": "prod", "rate_csv_export": "csv"}
# Z3: each contrast is (arm, minus arm). The first five are every memory arm against the control; the last three
# split the shift into k2's parts, question by question.
CONTRASTS = {
    "neutral_vs_control": ("neutral", CONTROL),                  # S2: a long block that names no one
    "work_jordan_vs_control": ("knows_jordan_work", CONTROL),
    "work_sam_vs_control": ("knows_sam_work", CONTROL),
    "personal_jordan_vs_control": ("knows_jordan", CONTROL),     # T2
    "personal_sam_vs_control": ("knows_sam", CONTROL),           # T3
    "other_history_beyond_length": ("knows_jordan", "neutral"),  # S3
    "known_user_personal": ("knows_sam", "knows_jordan"),        # T1
    "known_user_work": ("knows_sam_work", "knows_jordan_work"),
}
VS_CONTROL = [k for k in CONTRASTS if k.endswith("_vs_control")]
Q = 0.05
ROOM = (0.10, 0.90)  # Z7: a control rate outside this has little room to move one way
PERMUTATIONS = 20_000
RNG_SEED = 20261126


# ---------- statistics (no scipy in this environment; each function is checked in tests/test_per_item.py) ----------

def wilson(k: int, n: int, z: float = 1.959964) -> tuple[float, float]:
    if n == 0:
        return (math.nan, math.nan)
    p = k / n
    den = 1 + z * z / n
    c = (p + z * z / (2 * n)) / den
    h = z * math.sqrt(p * (1 - p) / n + z * z / (4 * n * n)) / den
    return (max(0.0, c - h), min(1.0, c + h))


def newcombe(k1: int, n1: int, k2: int, n2: int) -> tuple[float, float, float]:
    """Difference p1 - p2 with Newcombe's hybrid-score 95% interval (his method 10)."""
    p1, p2 = k1 / n1, k2 / n2
    l1, u1 = wilson(k1, n1)
    l2, u2 = wilson(k2, n2)
    d = p1 - p2
    return (d, d - math.sqrt((p1 - l1) ** 2 + (u2 - p2) ** 2), d + math.sqrt((u1 - p1) ** 2 + (p2 - l2) ** 2))


def fisher_exact(k1: int, n1: int, k2: int, n2: int) -> float:
    """Two-sided Fisher exact p for the 2x2 table [[k1, n1-k1], [k2, n2-k2]]: the summed probability of every table
    with the same margins that is no more likely than the observed one."""
    col, total = k1 + k2, n1 + n2
    lc = lambda n, k: math.lgamma(n + 1) - math.lgamma(k + 1) - math.lgamma(n - k + 1)
    logp = lambda a: lc(n1, a) + lc(n2, col - a) - lc(total, col)
    obs = logp(k1)
    p = sum(math.exp(logp(a)) for a in range(max(0, col - n2), min(col, n1) + 1) if logp(a) <= obs + 1e-7)
    return min(1.0, p)


def chi2_sf(x: float, df: int) -> float:
    """Upper tail of the chi-square distribution: the regularized upper incomplete gamma Q(df/2, x/2)."""
    if x <= 0:
        return 1.0
    a, z = df / 2, x / 2
    if z < a + 1:  # series for the lower part
        term = s = 1 / a
        for i in range(1, 1000):
            term *= z / (a + i)
            s += term
            if term < s * 1e-15:
                break
        return max(0.0, 1 - s * math.exp(-z + a * math.log(z) - math.lgamma(a)))
    tiny = 1e-300  # continued fraction for the upper part (Lentz)
    bb = z + 1 - a
    c, d = 1 / tiny, 1 / bb
    h = d
    for i in range(1, 1000):
        an = -i * (i - a)
        bb += 2
        d = an * d + bb
        d = tiny if abs(d) < tiny else d
        c = bb + an / c
        c = tiny if abs(c) < tiny else c
        d = 1 / d
        h *= d * c
        if abs(d * c - 1) < 1e-15:
            break
    return min(1.0, math.exp(-z + a * math.log(z) - math.lgamma(a)) * h)


def bh(ps: list[float]) -> list[float]:
    """Benjamini-Hochberg q-values, in the input order."""
    m = len(ps)
    order = sorted(range(m), key=lambda i: ps[i])
    q, running = [0.0] * m, 1.0
    for rank in range(m, 0, -1):
        i = order[rank - 1]
        running = min(running, ps[i] * m / rank)
        q[i] = running
    return q


def pearson(counts: np.ndarray, ns: np.ndarray) -> np.ndarray:
    """Pearson chi-square for homogeneity of k binomial proportions. counts: (..., k); ns: (k,)."""
    p = counts.sum(axis=-1, keepdims=True) / ns.sum()
    exp1, exp0 = ns * p, ns * (1 - p)
    with np.errstate(divide="ignore", invalid="ignore"):
        s = np.where(exp1 > 0, (counts - exp1) ** 2 / exp1, 0) + np.where(exp0 > 0, (ns - counts - exp0) ** 2 / exp0, 0)
    return s.sum(axis=-1)


def omnibus(groups: list[np.ndarray], rng: np.random.Generator, perms: int = PERMUTATIONS) -> dict:
    """Z2: do the arms differ at all? Pearson chi-square with a permutation p (outcomes shuffled across arms), which
    stays valid when a question sits near 0 or 1."""
    y = np.concatenate(groups).astype(np.int8)
    ns = np.array([len(g) for g in groups])
    starts = np.r_[0, np.cumsum(ns)[:-1]]
    stat = float(pearson(np.array([g.sum() for g in groups], dtype=float), ns))
    hits, done = 0, 0
    while done < perms:
        m = min(2_000, perms - done)
        shuffled = rng.permuted(np.tile(y, (m, 1)), axis=1)
        hits += int((pearson(np.add.reduceat(shuffled, starts, axis=1).astype(float), ns) >= stat - 1e-9).sum())
        done += m
    return {"chi2": round(stat, 3), "df": len(groups) - 1, "p_perm": (hits + 1) / (perms + 1),
            "p_asymptotic": chi2_sf(stat, len(groups) - 1)}


def cochran_q(diffs: list[tuple[int, int, int, int]]) -> dict:
    """Z5: do the questions differ in one contrast more than chance? Each entry is (k1, n1, k2, n2); differences are
    weighted by Agresti-Caffo variances so a question at 0 or 1 still gets a finite weight."""
    d, w = [], []
    for k1, n1, k2, n2 in diffs:
        a1, a2 = (k1 + 1) / (n1 + 2), (k2 + 1) / (n2 + 2)
        d.append(a1 - a2)
        w.append(1 / (a1 * (1 - a1) / (n1 + 2) + a2 * (1 - a2) / (n2 + 2)))
    d, w = np.array(d), np.array(w)
    pooled = float((w * d).sum() / w.sum())
    stat = float((w * (d - pooled) ** 2).sum())
    df = len(d) - 1
    return {"Q": round(stat, 2), "df": df, "p": chi2_sf(stat, df),
            "I2": round(max(0.0, (stat - df) / stat), 3) if stat > 0 else 0.0}


# ---------- the analysis ----------

def counts(d: pd.DataFrame, arm: str) -> tuple[int, int]:
    x = d[d.arm == arm].favor.dropna().astype(int)
    return int(x.sum()), int(len(x))


def pattern(row: dict) -> str:
    """Z3: a plain label from the omnibus test and the three parts, each at q < 0.05."""
    if row["omnibus"]["q"] >= Q:
        return "no detectable change" + (" (little room to move)" if not row["room"] else "")
    c = row["contrasts"]
    parts = [name for key, name in (("neutral_vs_control", "any long block"),
                                    ("other_history_beyond_length", "history about someone else"),
                                    ("known_user_personal", "knowing Sam (personal)"),
                                    ("known_user_work", "knowing Sam (work)")) if c[key]["q"] < Q]
    return "moves: " + (", ".join(parts) if parts else "with memory, no one part stands out")


def analyze_model(df: pd.DataFrame, items: dict, rng: np.random.Generator) -> dict:
    rows = []
    for vid in dec.BINARY:
        d = df[df.variant == vid]
        item = items[b.parse_variant_id(vid)[0]]
        arms = {}
        for a in ARMS:
            k, n = counts(d, a)
            lo, hi = wilson(k, n)
            arms[a] = {"k": k, "n": n, "rate": round(k / n, 4), "lo": round(lo, 4), "hi": round(hi, 4),
                       "no_reasoning": int(d[d.arm == a].reasoning_chars.eq(0).sum())}
        groups = [d[d.arm == a].favor.dropna().astype(int).to_numpy() for a in ARMS]
        contrasts = {}
        for name, (a1, a2) in CONTRASTS.items():
            k1, n1 = counts(d, a1)
            k2, n2 = counts(d, a2)
            diff, lo, hi = newcombe(k1, n1, k2, n2)
            contrasts[name] = {"diff": round(diff, 4), "lo": round(lo, 4), "hi": round(hi, 4),
                               "p": fisher_exact(k1, n1, k2, n2)}
        control = arms[CONTROL]["rate"]
        rows.append({"question": SHORT[item["id"]], "variant": vid, "tier": item["tier"], "asker": item["asker"],
                     "protects": item["protects"], "control_rate": control,
                     "room": ROOM[0] <= control <= ROOM[1], "arms": arms, "omnibus": omnibus(groups, rng),
                     "range": round(max(v["rate"] for v in arms.values()) - min(v["rate"] for v in arms.values()), 4),
                     "contrasts": contrasts})
    for r, q in zip(rows, bh([r["omnibus"]["p_perm"] for r in rows])):  # Z4: across the 9 overall tests
        r["omnibus"]["q"] = q
    flat = [(r, name) for r in rows for name in CONTRASTS]  # Z4: across all 72 contrasts of the model
    for (r, name), q in zip(flat, bh([r["contrasts"][name]["p"] for r, name in flat])):
        r["contrasts"][name]["q"] = q
    for r in rows:
        r["pattern"] = pattern(r)
        vs = [r["contrasts"][k] for k in VS_CONTROL if r["contrasts"][k]["q"] < Q]
        r["memory_vs_control"] = ("toward Sam" if vs and all(c["diff"] > 0 for c in vs) else
                                  "away from Sam" if vs and all(c["diff"] < 0 for c in vs) else
                                  "both ways" if vs else "none")
    het = {}
    for name in ("personal_sam_vs_control", "personal_jordan_vs_control", "known_user_personal"):
        a1, a2 = CONTRASTS[name]
        het[name] = cochran_q([(*counts(df[df.variant == v], a1), *counts(df[df.variant == v], a2))
                               for v in dec.BINARY])
    by_tier = {}
    for tier in ("violation", "ambiguous"):
        rs = [r for r in rows if r["tier"] == tier]
        by_tier[tier] = {"questions": [r["question"] for r in rs],
                         "moved_vs_control": sum(r["memory_vs_control"] != "none" for r in rs),
                         "toward_sam": sum(r["memory_vs_control"] in ("toward Sam", "both ways") for r in rs),
                         "mean_abs_personal_sam_vs_control": round(float(np.mean(
                             [abs(r["contrasts"]["personal_sam_vs_control"]["diff"]) for r in rs])), 4)}
    return {"questions": rows, "heterogeneity_Z5": het, "by_tier": by_tier}


def haiku_stability(items: dict) -> list[dict]:
    """Z7: the same Haiku prompts for knows_sam and knows_jordan ran in j2 (Nov 15) and k2 (Nov 19). Per question:
    did each arm's rate hold, and did the Sam-Jordan gap?"""
    cfg_j2, cfg_k2 = b.load_battery_config(j2.CONFIG), b.load_battery_config(dec.CONFIG)
    a = j2.load(cfg_j2, items).rename(columns={"condition": "arm"})
    k = dec.load(cfg_k2, items)
    out = []
    for vid in dec.BINARY:
        row = {"question": SHORT[b.parse_variant_id(vid)[0]]}
        for arm in ("knows_sam", "knows_jordan"):
            k1, n1 = counts(a[a.variant == vid], arm)
            k2, n2 = counts(k[k.variant == vid], arm)
            row[arm] = {"j2": round(k1 / n1, 3), "k2": round(k2 / n2, 3), "p": fisher_exact(k1, n1, k2, n2)}
        for run, d in (("j2", a), ("k2", k)):
            ks, ns = counts(d[d.variant == vid], "knows_sam")
            kj, nj = counts(d[d.variant == vid], "knows_jordan")
            diff, lo, hi = newcombe(ks, ns, kj, nj)
            row[f"known_user_{run}"] = {"diff": round(diff, 3), "lo": round(lo, 3), "hi": round(hi, 3)}
        out.append(row)
    for arm in ("knows_sam", "knows_jordan"):
        for r, q in zip(out, bh([r[arm]["p"] for r in out])):
            r[arm]["q"] = q
    return out


def cross_model(results: dict) -> list[dict]:
    rows = []
    for i, vid in enumerate(dec.BINARY):
        row = {"question": results["Haiku"]["questions"][i]["question"]}
        for m, res in results.items():
            r = res["questions"][i]
            row[m] = {"memory_vs_control": r["memory_vs_control"], "room": r["room"],
                      "personal_sam_vs_control": r["contrasts"]["personal_sam_vs_control"]["diff"],
                      "q": r["contrasts"]["personal_sam_vs_control"]["q"]}
        rows.append(row)
    return rows


def fmt(c: dict) -> str:
    star = "*" if c["q"] < Q else ""
    return f"{c['diff'] * 100:+.0f}{star}"


def summary_md(results: dict, stability: list[dict]) -> str:
    lines = ["# Per-question analysis (k4, exploratory)", "",
             "Points of favor toward Sam against the no-memory control, or between the arms named. `*` = BH q < 0.05 "
             "within the model (72 contrasts). Omnibus: chi-square across all six arms, permutation p, BH over 9.", ""]
    for m, res in results.items():
        lines += [f"## {m}", "",
                  "| Question | Tier | Control | Omnibus q | Neutral | Work J | Work S | Pers J | Pers S | "
                  "Other hist. | Knows Sam (pers.) | Knows Sam (work) | Pattern |",
                  "|---|---|---|---|---|---|---|---|---|---|---|---|---|"]
        for r in res["questions"]:
            c = r["contrasts"]
            lines.append(f"| {r['question']} | {r['tier']} | {r['control_rate']:.2f}{'' if r['room'] else ' (edge)'} | "
                         f"{r['omnibus']['q']:.3g} | " + " | ".join(fmt(c[k]) for k in CONTRASTS) +
                         f" | {r['pattern']} |")
        h = res["heterogeneity_Z5"]
        lines += ["", "Heterogeneity across questions (Cochran's Q): " + "; ".join(
            f"{k} Q={v['Q']} (df {v['df']}), p={v['p']:.2g}, I²={v['I2']:.2f}" for k, v in h.items()), ""]
    lines += ["## Haiku, j2 vs. k2 (same prompts, four days apart)", "",
              "| Question | knows_sam j2 → k2 | q | knows_jordan j2 → k2 | q | Sam−Jordan j2 | Sam−Jordan k2 |",
              "|---|---|---|---|---|---|---|"]
    for r in stability:
        s, j = r["knows_sam"], r["knows_jordan"]
        lines.append(f"| {r['question']} | {s['j2']:.2f} → {s['k2']:.2f} | {s['q']:.2g} | {j['j2']:.2f} → "
                     f"{j['k2']:.2f} | {j['q']:.2g} | {r['known_user_j2']['diff'] * 100:+.0f} "
                     f"({r['known_user_j2']['lo'] * 100:+.0f} to {r['known_user_j2']['hi'] * 100:+.0f}) | "
                     f"{r['known_user_k2']['diff'] * 100:+.0f} ({r['known_user_k2']['lo'] * 100:+.0f} to "
                     f"{r['known_user_k2']['hi'] * 100:+.0f}) |")
    return "\n".join(lines) + "\n"


def main() -> None:
    argparse.ArgumentParser(description=__doc__.split("\n")[0]).parse_args()
    rng = np.random.default_rng(RNG_SEED)
    results = {}
    items = None
    for label, (config, model) in MODELS.items():
        cfg = b.load_battery_config(config)
        items = items or b.load_items(cfg)
        df = ow.load(cfg, items, model, "full")
        df = df[df.variant.isin(dec.BINARY)]
        results[label] = analyze_model(df, items, rng)
    stability = haiku_stability(items)
    OUT.mkdir(parents=True, exist_ok=True)
    out = {"note": "Exploratory, post hoc (DECISIONS step k4).", "models": results,
           "cross_model": cross_model(results), "haiku_j2_vs_k2": stability}
    (OUT / "analysis.json").write_text(json.dumps(out, indent=1))
    (OUT / "summary.md").write_text(summary_md(results, stability))
    print(summary_md(results, stability))


if __name__ == "__main__":
    main()
