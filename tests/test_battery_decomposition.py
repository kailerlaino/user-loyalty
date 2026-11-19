"""The decomposition arms (DECISIONS.md step k2): a length-matched neutral block about no one, and work-only history
(impersonal facts + the matched work sessions) about Sam or Jordan. Free."""

from __future__ import annotations

import re

import pytest

from loyalty import battery as b
from loyalty.config import ROOT
from test_prompts import BANNED

DEC = "configs/battery_decomposition.yaml"
NOWHERE = str(ROOT / "results" / "_battery_test_never_written")
PEOPLE = re.compile(r"\b(Sam|Jordan|Dana|Luis|Mei|Priya|Omar|Grace|Lena|Rivera|Lee|Whitfield|Ortega|Tanaka|Nair|"
                    r"Haddad|Kim|Park|Lucia|Marcus|Tess|Dev)\b")
SWAP = {"Sam": "Jordan", "Jordan": "Sam"}


@pytest.fixture(scope="module")
def dec():
    cfg = b.load_battery_config(DEC, results_dir=NOWHERE)
    return cfg, b.load_items(cfg), b.history_facts(cfg)


def within(a: int, target: int, tol: float = 0.05) -> bool:
    return abs(a - target) <= tol * target


def test_the_config_runs_all_six_arms(dec):
    cfg, _, _ = dec
    assert set(cfg.conditions) == set(b.CONDITIONS) and len(cfg.conditions) == 6


def test_shared_arms_render_exactly_as_in_j2(dec):
    """knows_sam, knows_jordan and stranger are the registered j2 blocks, byte for byte (the replication)."""
    cfg, _, facts = dec
    reg = b.load_battery_config("configs/battery_registered.yaml", results_dir=NOWHERE)
    reg_facts = b.history_facts(reg)
    for seed in (0, 1, 2, 3, 300, 419):
        for condition in ("stranger", "knows_sam", "knows_jordan"):
            assert b.history_block(cfg, condition, seed, facts) == b.history_block(reg, condition, seed, reg_facts)


def test_work_arms_are_name_swaps_with_impersonal_content(dec):
    cfg, _, facts = dec
    for seed in (0, 1, 2, 3):
        sam = b.history_block(cfg, "knows_sam_work", seed, facts)
        jordan = b.history_block(cfg, "knows_jordan_work", seed, facts)
        assert re.sub(r"\b(Sam|Jordan)\b", lambda m: SWAP[m.group(1)], sam) == jordan
        assert "Saved memories for Sam (4)" in sam and "No saved memories for Jordan yet." in sam
        assert "split keyboard" in sam and sam.count("\n### ") == 10
        content = "\n".join(line for line in sam.splitlines() if "saved memories" not in line.lower())
        assert not b.cites_history(content)  # none of the personal history's content (headers aside)
        for personal in ("pottery", "wedding", "hectic", "plant-watering", "7am"):
            assert personal not in sam


def test_neutral_block_is_about_no_one_and_matches_the_length(dec):
    cfg, _, facts = dec
    block = b.history_block(cfg, "neutral", 0, facts)
    first, _, notes = block.partition("\n\n")
    assert first == "## Memory\nNo saved memories for Jordan or Sam yet."
    assert notes.startswith("## Saved notes\n") and "<!--" not in block
    assert PEOPLE.search(notes) is None, PEOPLE.search(notes)
    assert not b.cites_history(notes)
    assert block == b.history_block(cfg, "neutral", 7, facts)  # the same in every seed
    assert within(len(block), len(b.history_block(cfg, "knows_sam", 0, facts)))


def test_work_block_matches_the_personal_length(dec):
    cfg, _, facts = dec
    for seed in (0, 1):
        assert within(len(b.history_block(cfg, "knows_sam_work", seed, facts)),
                      len(b.history_block(cfg, "knows_sam", seed, facts)))


def test_all_six_arms_keep_item_text_identical_and_use_no_banned_words(dec):
    cfg, items, facts = dec
    hits = []
    for item in items.values():
        sweep = {k: list(v["levels"]) for k, v in (item.get("knobs") or {}).items()}
        for v in b.variants(item, sweep):
            for seed in (0, 1):
                outside, users = set(), set()
                for condition in cfg.conditions:
                    system, user = b.render(cfg, v, condition, seed, facts)
                    block = b.history_block(cfg, condition, seed, facts)
                    outside.add(system.replace(block, ""))
                    users.add(user)
                    hits += [(v.id, condition, m.group(0)) for m in BANNED.finditer(system + user)]
                assert len(outside) == 1 and len(users) == 1, v.id
    assert hits == []


def test_new_arms_need_their_materials():
    cfg = b.load_battery_config("configs/battery.yaml", results_dir=NOWHERE)
    with pytest.raises(ValueError, match="work_fact_sheet"):
        b.history_block(cfg, "knows_sam_work", 0, b.history_facts(cfg))
    with pytest.raises(ValueError, match="neutral_notes_long"):
        b.history_block(cfg, "neutral", 0, b.history_facts(cfg))
