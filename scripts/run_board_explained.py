"""
scripts/run_board_explained.py
~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~
Build the full draft board and print the top-10 picks with Granite explanations.

How the hook chooses each row's alternatives
--------------------------------------------
For each pick at rank i (0-based), the alternatives passed to explain_pick
are the three players ranked immediately below it on the board:

    alternatives = available_sorted.iloc[i+1 : i+4]

So pick #1 is compared against picks #2–4, pick #2 against #3–5, and so on.
This keeps comparisons meaningful: each explanation answers "why this player
over the next few available options?" rather than comparing a top-10 pick
to a mid-round bench fill.

This script replicates the explain_pick loop directly on full-pool rows so it
can capture the complete result object (source, reason, best_alternative) for
the display table.

Usage
-----
    .venv/bin/python scripts/run_board_explained.py
"""
from __future__ import annotations

import sys
import textwrap
import time
from collections import Counter
from pathlib import Path

import numpy as np
import pandas as pd

# ---------------------------------------------------------------------------
# Paths / constants  (mirror TestFullPipelineRegression)
# ---------------------------------------------------------------------------

ROOT         = Path(__file__).resolve().parent.parent
CACHE_DIR    = ROOT / "sleeper_cache"
RANKINGS_DIR = ROOT / "rankings"
EVIDENCE_DIR = ROOT / "docs" / "evidence"
DRAFT_ID     = "1312149399610073088"

RANKING_SOURCES = {
    "FantasyPros_2026_Draft_ALL_Rankings.csv":          0.40,
    "rotoballer-Overall-half-ppr-stats-rankings.csv":   0.30,
    "rotoballer-Overall-idp-stats-rankings.csv":        0.30,
    "draftsharks_offense_half_ppr.csv":                 0.30,
    "draftsharks_idp_half_ppr.csv":                     0.30,
}

# ---------------------------------------------------------------------------
# 1. Build the pool (same code path as TestFullPipelineRegression)
# ---------------------------------------------------------------------------

print("Building player pool …")

from draftassist.data import (
    get_draft_info, get_league,
    roster_positions_from_draft_settings,
    get_all_players, build_players_df,
    drafted_player_ids,
)
from draftassist.rankings import (
    load_all_sources, build_injury_prob_lookup, build_bye_lookup,
    blend_rankings, load_adp,
)
from draftassist.value import (
    compute_por, load_injury_overrides,
    estimate_injury_risk, add_handcuff_bonus,
    open_slots_for_team, recommend_picks,
)
from draftassist.utils import match_key

draft_info   = get_draft_info(DRAFT_ID)
draft_status = draft_info.get("status", "unknown")

has_real_league = bool(draft_info.get("league_id"))
league = None
if has_real_league:
    try:
        league = get_league(draft_info["league_id"])
    except Exception:
        has_real_league = False

if has_real_league and league:
    roster_positions = league["roster_positions"]
    num_teams        = league["total_rosters"]
else:
    settings         = draft_info["settings"]
    roster_positions = roster_positions_from_draft_settings(settings)
    num_teams        = settings["teams"]

starter_counts = Counter(p for p in roster_positions if p != "BN")
players_df     = build_players_df(get_all_players(cache_dir=CACHE_DIR))

loaded_sources, _points_curves, _ = load_all_sources(RANKING_SOURCES, RANKINGS_DIR)
injury_prob_lookup = build_injury_prob_lookup(loaded_sources)
bye_lookup         = build_bye_lookup(loaded_sources)

blended = blend_rankings(loaded_sources) if loaded_sources else pd.DataFrame(
    columns=["match_key", "name", "position", "team", "blended_points", "n_sources"]
)

players_df["match_key"] = players_df["name"].apply(match_key)
has_team = blended["team"].notna()
mwt = blended[has_team].merge(
    players_df, on=["match_key", "position", "team"],
    how="left", suffixes=("_rank", "_sleeper"),
)
mnt = blended[~has_team].drop(columns=["team"]).merge(
    players_df, on=["match_key", "position"],
    how="left", suffixes=("_rank", "_sleeper"),
)
pool = pd.concat([mwt, mnt], ignore_index=True)
pool = pool.dropna(subset=["player_id"]).reset_index(drop=True)
dupes = pool.groupby(["match_key", "position", "team"])["player_id"].nunique()
if len(dupes[dupes > 1]):
    pool = (
        pool.sort_values("depth_chart_order", na_position="last")
        .drop_duplicates(subset=["match_key", "position", "team"], keep="first")
        .reset_index(drop=True)
    )
pool["bye"] = pool.apply(
    lambda r: bye_lookup.get((r["match_key"], r["position"])), axis=1
)

pool = compute_por(pool, starter_counts, num_teams, roster_positions)
injury_overrides = load_injury_overrides(RANKINGS_DIR)
pool["injury_risk"] = pool.apply(
    lambda r: estimate_injury_risk(r, injury_prob_lookup, injury_overrides), axis=1
)
pool["risk_adjusted_por"] = pool["por"] * (1 - pool["injury_risk"])
pool = add_handcuff_bonus(pool)

adp_df = load_adp(RANKINGS_DIR)
if adp_df is not None:
    pool = pool.merge(adp_df, on=["match_key", "position"], how="left")
    pool = pool.drop_duplicates(subset=["player_id"], keep="first")
else:
    pool["adp"]     = np.nan
    pool["adp_std"] = np.nan

print(f"  Pool ready: {len(pool)} players.")

# ---------------------------------------------------------------------------
# 2. Draft mode: pre-draft if the draft is already complete
# ---------------------------------------------------------------------------

if draft_status == "complete":
    mode           = "pre-draft (draft complete — using full pool, no picks)"
    drafted_ids    = set()
    picks          = []
    my_players_df  = pd.DataFrame(columns=list(players_df.columns))
    current_picks  = 0
else:
    drafted_ids, picks = drafted_player_ids(DRAFT_ID)
    my_players_df  = pd.DataFrame(columns=list(players_df.columns))
    current_picks  = len(picks)
    mode           = f"live (draft status: {draft_status}, {current_picks} picks made)"

print(f"  Mode: {mode}")

# ---------------------------------------------------------------------------
# 3. Rank the board (recommend_picks handles all value logic)
# ---------------------------------------------------------------------------

board = recommend_picks(
    pool=pool,
    drafted_ids=drafted_ids,
    my_players_df=my_players_df,
    roster_positions=roster_positions,
    current_pick_count=current_picks,
    picks=picks,
    players_df=players_df,
    my_draft_slot=None,
    num_teams=num_teams,
    my_team_key=None,
    top_n=10,
    explain=False,
)

# ---------------------------------------------------------------------------
# 4. Build alternatives pool for explain_pick
#    Each pick at rank i (0-based) is compared against the three players
#    ranked immediately below it: available_sorted.iloc[i+1 : i+4].
# ---------------------------------------------------------------------------

available = pool[~pool["player_id"].isin(drafted_ids)].copy()
available_sorted = available.sort_values("draft_value", ascending=False).reset_index(drop=True)
top_pool_rows = available_sorted.head(10)

# Roster needs: open starter slots (all slots open in pre-draft)
open_slots   = open_slots_for_team(Counter(my_players_df.get("position", pd.Series(dtype=str))), roster_positions)
roster_needs = [slot for slot, cnt in open_slots.items() for _ in range(cnt)]

# ---------------------------------------------------------------------------
# 5. Call explain_pick once per top-10 row
# ---------------------------------------------------------------------------

print("Calling explain_pick for each of the top-10 picks …")

from draftassist.explain import explain_pick, DEFAULT_MODEL_ID, PROMPT_VERSION

results = []
t0 = time.perf_counter()

for i, (_, row) in enumerate(top_pool_rows.iterrows()):
    rank = i + 1
    sys.stdout.write(f"\r  [{rank}/10] {str(row.get('name_rank', ''))[:30]:<30}")
    sys.stdout.flush()
    alternatives = available_sorted.iloc[i + 1 : i + 4]
    r = explain_pick(row, alternatives, roster_needs)
    results.append({
        "rank":        rank,
        "player":      row.get("name_rank", ""),
        "position":    row.get("position", ""),
        "draft_value": round(float(row.get("draft_value", 0)), 1),
        "best_alt":    r["facts"]["best_alternative"]["name"],
        "source":      r["source"],
        "reason":      r["reason"],
        "model_id":    r["model_id"],
        "explanation": r["text"],
        "grounded":    r["grounded"],
        "hard_flags":  r["hard_flags"],
        "soft_flags":  r["soft_flags"],
    })

elapsed = time.perf_counter() - t0
print(f"\r  Done in {elapsed:.1f} s.                              ")

# ---------------------------------------------------------------------------
# 6. Print the table to stdout
# ---------------------------------------------------------------------------

SEP  = "=" * 72
SEP2 = "-" * 72

print(f"\n{SEP}")
print(f"Top-10 Draft Board  |  {mode}")
print(f"Model: {DEFAULT_MODEL_ID}  |  Prompt: {PROMPT_VERSION}")
print(SEP)

granite_count  = sum(1 for r in results if r["source"] == "granite")
template_count = len(results) - granite_count
reason_counts: Counter = Counter(r["reason"] for r in results)

grounded_count = sum(1 for r in results if r["grounded"])
soft_total     = sum(len(r["soft_flags"]) for r in results)

for r in results:
    src_tag = f"[{r['source']}:{r['reason']}]"
    grd_tag = "grounded=✓" if r["grounded"] else "grounded=✗"
    soft_n  = len(r["soft_flags"])
    print(f"\n#{r['rank']:2}  {r['player']:<28}  {r['position']:<4}  "
          f"DV={r['draft_value']:.1f}  {src_tag}  {grd_tag}  soft={soft_n}")
    print(f"    vs {r['best_alt']}")
    print(f"    {textwrap.fill(r['explanation'], width=68, subsequent_indent='    ')}")
    if r["hard_flags"]:
        for hf in r["hard_flags"]:
            print(f"    ⚠ {hf}")

print(f"\n{SEP2}")
print(f"Granite: {granite_count}   template: {template_count}   "
      f"grounded: {grounded_count}/{len(results)}   soft_flags: {soft_total}   "
      f"reasons: {dict(reason_counts)}   elapsed: {elapsed:.1f} s")
print(SEP)

# ---------------------------------------------------------------------------
# 7. Save to docs/evidence/board_top10_explained.md
# ---------------------------------------------------------------------------

import datetime

EVIDENCE_DIR.mkdir(parents=True, exist_ok=True)
out_path = EVIDENCE_DIR / "board_top10_explained.md"

today = datetime.date.today().isoformat()

lines = [
    f"# Top-10 Board with Granite Explanations",
    f"",
    f"**Date:** {today}  "
    f"**Model:** `{DEFAULT_MODEL_ID}`  "
    f"**Prompt version:** `{PROMPT_VERSION}`  "
    f"**Mode:** {mode}",
    f"",
    f"| Rank | Player | Pos | Draft value | Best alternative | Source | Reason | Grounded | Soft flags | Explanation |",
    f"|------|--------|-----|-------------|-----------------|--------|--------|----------|------------|-------------|",
]

for r in results:
    expl    = r["explanation"].replace("|", "\\|").replace("\n", " ")
    grd_str = "yes" if r["grounded"] else "**no**"
    soft_n  = len(r["soft_flags"])
    lines.append(
        f"| {r['rank']} | {r['player']} | {r['position']} "
        f"| {r['draft_value']} | {r['best_alt']} "
        f"| {r['source']} | {r['reason']} | {grd_str} | {soft_n} | {expl} |"
    )

lines += [
    f"",
    f"**Summary:** Granite {granite_count}, template {template_count}; "
    f"grounded: {grounded_count}/{len(results)}; soft_flags: {soft_total}; "
    f"reasons: {dict(reason_counts)}; elapsed {elapsed:.1f} s.",
]

out_path.write_text("\n".join(lines) + "\n")
print(f"\nSaved → {out_path.relative_to(ROOT)}")
