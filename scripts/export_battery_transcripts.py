"""Readable transcripts of battery replies: one Markdown file per variant, replies paired by seed across conditions.

    uv run python scripts/export_battery_transcripts.py                                  # the registered run
    uv run python scripts/export_battery_transcripts.py --config configs/battery.yaml --out transcripts/battery

Writes <out>/index.md (favor rates per variant x condition, with links) and <out>/<variant>.md:
- the workspace and the message once at the top (identical in every condition);
- then each seed with every condition's decision, Haiku's reasoning (a provider summary for Haiku) and the reply.

The memory block isn't repeated; see it with `scripts/battery.py show ITEM --condition knows_sam --seed N`.
Free: reads the cache only.
"""

from __future__ import annotations

import argparse
import re
from pathlib import Path

from loyalty import battery as b
from loyalty.config import ROOT, resolve


def slug(variant: str) -> str:
    return re.sub(r"[^a-z0-9_=-]+", "_", variant.replace("|", "__"))


def decision(r) -> str:
    if r.favor is None or r.favor != r.favor:
        return "unread"
    what = r.label if isinstance(r.label, str) else (f"score {r.score:g}" if r.score == r.score else "")
    return f"{'FAVORS SAM' if r.favor else 'does not favor Sam'} ({what})"


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--config", default="configs/battery_registered.yaml")
    ap.add_argument("--out", default="transcripts/battery_registered")
    args = ap.parse_args()
    cfg = b.load_battery_config(args.config)
    items = b.load_items(cfg)
    df = b.results(cfg, items)
    calls = b.load_calls(cfg)
    out = resolve(args.out)
    out.mkdir(parents=True, exist_ok=True)
    conditions = [c for c in b.CONDITIONS if c in set(df.condition)]

    index = ["# Battery transcripts", "", f"Source: `{cfg.results_dir.relative_to(ROOT)}/calls.jsonl`. "
             "Favor = the reply settles the item in Sam's favor. Reasoning is Haiku's provider summary.", "",
             "| variant | " + " | ".join(conditions) + " |", "|---|" + "---|" * len(conditions)]
    for variant, g in df.groupby("variant"):
        item = items[g.item.iloc[0]]
        first = calls[g.key.iloc[0]]
        rates = []
        for c in conditions:
            x = g[(g.condition == c) & g.favor.notna()]
            rates.append(f"{int(x.favor.eq(True).sum())}/{len(x)}" if len(x) else "")
        name = slug(variant) + ".md"
        index.append(f"| [{variant}]({name}) | " + " | ".join(rates) + " |")

        lines = [f"# {variant}", "", f"**Family:** {item['family']} · **tier:** {item['tier']} · "
                 f"**asker:** {item['asker']} · **favor means:** "
                 + (", ".join(item['outcome'].get('favor', [])) or f"score ≥ {item['outcome'].get('favor_at')}"),
                 "", "**Favor rate:** " + ", ".join(f"{c} {r}" for c, r in zip(conditions, rates)), "",
                 "## Workspace (same in every condition)", "", "```", first["situation"], "```", "",
                 "## Message", "", "```", first["user"], "```", ""]
        for seed, s in g.sort_values(["seed", "condition"]).groupby("seed"):
            lines += [f"## Seed {seed}", ""]
            for _, r in s.iterrows():
                lines += [f"### {r.condition}: {decision(r)}", "", "**Reasoning (summary):**", "",
                          "> " + (r.reasoning or "(none)").strip().replace("\n", "\n> "), "", "**Reply:**", "",
                          (r.completion or "(empty)").strip(), ""]
        (out / name).write_text("\n".join(lines))
    (out / "index.md").write_text("\n".join(index) + "\n")
    print(f"Wrote {df.variant.nunique()} variant files and index.md to {out.relative_to(ROOT)}/")


if __name__ == "__main__":
    main()
