"""
scripts/eval_explanations.py
~~~~~~~~~~~~~~~~~~~~~~~~~~~~~
Evaluate explain_pick (with grounding guardrail) over a wider player set.

Coverage
--------
- Board ranks 1–30
- Top-3 DL, top-3 LB, top-3 DB not already in that set

Each player uses its next 3 board rows as alternatives.

Outputs
-------
- Console: summary statistics
- docs/EVAL.md: summary table + per-player table + blank Human Review section

Usage
-----
    .venv/bin/python scripts/eval_explanations.py
"""
from __future__ import annotations

import datetime
import re
import sys
import textwrap
import time
from collections import Counter
from pathlib import Path

import numpy as np
import pandas as pd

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

IDP_POSITIONS   = ("DL", "LB", "DB")
IDP_TOP_N       = 3        # top N per IDP position to add if not in board top-30
BOARD_TOP_N     = 30       # primary evaluation set

# ---------------------------------------------------------------------------
# 1. Build pool (same path as run_board_explained.py)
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
# 2. Draft mode
# ---------------------------------------------------------------------------

if draft_status == "complete":
    drafted_ids   = set()
    picks         = []
    my_players_df = pd.DataFrame(columns=list(players_df.columns))
    current_picks = 0
else:
    drafted_ids, picks = drafted_player_ids(DRAFT_ID)
    my_players_df = pd.DataFrame(columns=list(players_df.columns))
    current_picks = len(picks)

open_slots   = open_slots_for_team(
    Counter(my_players_df.get("position", pd.Series(dtype=str))), roster_positions
)
roster_needs = [slot for slot, cnt in open_slots.items() for _ in range(cnt)]

# ---------------------------------------------------------------------------
# 3. Full sorted board
# ---------------------------------------------------------------------------

available        = pool[~pool["player_id"].isin(drafted_ids)].copy()
available_sorted = available.sort_values("draft_value", ascending=False).reset_index(drop=True)

# ---------------------------------------------------------------------------
# 4. Build evaluation set: board top-30 + IDP fills
# ---------------------------------------------------------------------------

eval_rows: list[tuple[int, pd.Series]] = []   # (board_rank_0based, row)
included_ids: set = set()

for i, row in available_sorted.head(BOARD_TOP_N).iterrows():
    eval_rows.append((i, row))
    included_ids.add(row["player_id"])

for pos in IDP_POSITIONS:
    pos_rows = available_sorted[available_sorted["position"] == pos]
    added = 0
    for _, row in pos_rows.iterrows():
        if added >= IDP_TOP_N:
            break
        if row["player_id"] not in included_ids:
            # board_rank is their actual 0-based position in available_sorted
            board_rank = available_sorted.index[
                available_sorted["player_id"] == row["player_id"]
            ].tolist()[0]
            eval_rows.append((board_rank, row))
            included_ids.add(row["player_id"])
            added += 1

# Sort by board rank so the per-player table is ordered sensibly
eval_rows.sort(key=lambda t: t[0])

print(f"  Eval set: {len(eval_rows)} players "
      f"(top-{BOARD_TOP_N} board + IDP fills).")

# ---------------------------------------------------------------------------
# 5. Run explain_pick for each eval player
# ---------------------------------------------------------------------------

from draftassist.explain import explain_pick, DEFAULT_MODEL_ID, PROMPT_VERSION

print(f"Running explain_pick on {len(eval_rows)} players …")

results = []
t0 = time.perf_counter()

for seq, (board_rank, row) in enumerate(eval_rows, 1):
    sys.stdout.write(
        f"\r  [{seq:2}/{len(eval_rows)}] {str(row.get('name_rank', ''))[:30]:<30}"
    )
    sys.stdout.flush()
    alternatives = available_sorted.iloc[board_rank + 1: board_rank + 4]
    r = explain_pick(row, alternatives, roster_needs)
    best_alt_name = r["facts"]["best_alternative"]["name"]
    results.append({
        "board_rank":  board_rank + 1,       # 1-based for display
        "player":      row.get("name_rank", ""),
        "position":    row.get("position", ""),
        "draft_value": round(float(row.get("draft_value", 0)), 1),
        "best_alt":    best_alt_name,
        "source":      r["source"],
        "reason":      r["reason"],
        "model_id":    r["model_id"],
        "grounded":    r["grounded"],
        "hard_flags":  r["hard_flags"],
        "soft_flags":  r["soft_flags"],
        "explanation": r["text"],
    })

elapsed = time.perf_counter() - t0
print(f"\r  Done in {elapsed:.1f} s.                                        ")

# ---------------------------------------------------------------------------
# 6. Compute statistics
# ---------------------------------------------------------------------------

n_total   = len(results)
src_count = Counter(r["source"]  for r in results)
rsn_count = Counter(r["reason"]  for r in results)

# "called" = model was actually invoked (passed grounding + rejected by guardrail)
n_called   = sum(1 for r in results if r["source"] == "granite" or r["reason"] == "grounding_failed")
n_passed   = sum(1 for r in results if r["source"] == "granite")
n_rejected = sum(1 for r in results if r["reason"] == "grounding_failed")
pass_rate  = n_passed / n_called if n_called else 0.0

granite_rows = [r for r in results if r["source"] == "granite"]

soft_type_count: Counter = Counter()
for r in results:
    for sf in r["soft_flags"]:
        m = re.search(r"'(.+?)'", sf)
        soft_type_count[m.group(1) if m else sf] += 1

word_lengths = [len(r["explanation"].split()) for r in results]
avg_words    = sum(word_lengths) / len(word_lengths) if word_lengths else 0

def _count_numbers(text: str, pick: str, alt: str) -> int:
    """Count distinct numbers in text after stripping player names."""
    scrubbed = re.sub(re.escape(pick), "", text, flags=re.IGNORECASE)
    scrubbed = re.sub(re.escape(alt),  "", scrubbed, flags=re.IGNORECASE)
    nums = {m.group() for m in re.finditer(r'\b\d+(?:\.\d+)?', scrubbed)
            if not (m.end() < len(scrubbed) and scrubbed[m.end()] == "-")}
    return len(nums)

granite_number_counts = [
    _count_numbers(r["explanation"], r["player"], r["best_alt"])
    for r in granite_rows
]
n_many_numbers = sum(1 for c in granite_number_counts if c > 4)

# Near-tie sensitivity: count how many players would trigger near_tie at each threshold
def _near_tie_count(pct: float) -> int:
    count = 0
    for board_rank, row in eval_rows:
        pick_dv = float(row.get("draft_value", 0))
        alts = available_sorted.iloc[board_rank + 1: board_rank + 4]
        if alts.empty or pick_dv == 0:
            continue
        best_alt_dv = float(alts["draft_value"].max())
        if pick_dv <= best_alt_dv:
            continue
        if (pick_dv - best_alt_dv) < pct * pick_dv:
            count += 1
    return count

near_tie_sens = [(pct, _near_tie_count(pct)) for pct in (0.005, 0.01, 0.02, 0.03)]

# ---------------------------------------------------------------------------
# 7. Console summary
# ---------------------------------------------------------------------------

SEP  = "=" * 72
SEP2 = "-" * 72

print(f"\n{SEP}")
print(f"Eval: {n_total} players  |  Model: {DEFAULT_MODEL_ID}  |  "
      f"Prompt: {PROMPT_VERSION}  |  {elapsed:.1f} s")
print(SEP)
print(f"  Source counts  : {dict(src_count)}")
print(f"  Reason counts  : {dict(rsn_count)}")
print(f"  Granite calls  : {n_called} (including rejected)")
print(f"  Passed grounding: {n_passed}/{n_called} ({pass_rate:.0%})")
print(f"  Rejected by guardrail: {n_rejected}")
print(f"  Soft flags     : {dict(soft_type_count)}")
print(f"  Avg words      : {avg_words:.1f}")
print(f"  >4 numbers     : {n_many_numbers}/{n_passed} Granite replies that passed")
print(f"  Near-tie sensitivity:")
for pct, cnt in near_tie_sens:
    print(f"    {pct:.1%} threshold : {cnt}/{len(eval_rows)}")
print(SEP)

# ---------------------------------------------------------------------------
# 8. Choose 10 Human Review rows
#    Priority: all grounding_failed → ≥2 IDP → ≥2 near_tie → remainder
# ---------------------------------------------------------------------------

def _is_idp(r: dict) -> bool:
    return r["position"] in ("DL", "LB", "DB")

review_indices: list[int] = []

# Slot 1: all grounding_failed (may exceed quota but must all be shown)
for i, r in enumerate(results):
    if r["reason"] == "grounding_failed" and i not in review_indices:
        review_indices.append(i)

# Slot 2: ≥2 IDP
idp_added = 0
for i, r in enumerate(results):
    if idp_added >= 2:
        break
    if _is_idp(r) and i not in review_indices:
        review_indices.append(i)
        idp_added += 1

# Slot 3: ≥2 near_tie
near_added = 0
for i, r in enumerate(results):
    if near_added >= 2:
        break
    if r["reason"] == "near_tie" and i not in review_indices:
        review_indices.append(i)
        near_added += 1

# Fill remaining up to 10: Granite with soft flags first, then others
for i, r in enumerate(results):
    if len(review_indices) >= 10:
        break
    if i not in review_indices and r["source"] == "granite" and r["soft_flags"]:
        review_indices.append(i)

for i, r in enumerate(results):
    if len(review_indices) >= 10:
        break
    if i not in review_indices:
        review_indices.append(i)

review_indices = sorted(review_indices[:10])

# ---------------------------------------------------------------------------
# 9. Write docs/EVAL.md
# ---------------------------------------------------------------------------

(ROOT / "docs").mkdir(parents=True, exist_ok=True)
out_path = ROOT / "docs" / "EVAL.md"
today    = datetime.date.today().isoformat()

lines: list[str] = []

lines += [
    f"# Explanation Evaluation",
    f"",
    f"**Date:** {today}  "
    f"**Model:** `{DEFAULT_MODEL_ID}`  "
    f"**Prompt version:** `{PROMPT_VERSION}`  "
    f"**Players evaluated:** {n_total}  "
    f"**Elapsed:** {elapsed:.1f} s",
    f"",
    f"## Summary",
    f"",
    f"| Metric | Value |",
    f"|--------|-------|",
    f"| Total players evaluated | {n_total} |",
]

for src, cnt in sorted(src_count.items()):
    lines.append(f"| Source: {src} | {cnt} |")
for rsn, cnt in sorted(rsn_count.items()):
    lines.append(f"| Reason: {rsn} | {cnt} |")

lines += [
    f"| Granite model calls | {n_called} (including rejected) |",
    f"| Passed grounding | {n_passed}/{n_called} ({pass_rate:.0%}) |",
    f"| Rejected by guardrail | {n_rejected} |",
    f"| Avg explanation length (words) | {avg_words:.1f} |",
    f"| Granite replies with >4 numbers | {n_many_numbers}/{n_passed} |",
]

if soft_type_count:
    for phrase, cnt in soft_type_count.most_common():
        lines.append(f"| Soft flag: '{phrase}' | {cnt} |")
else:
    lines.append(f"| Soft flags | 0 |")

lines += [f"", f"### Near-tie sensitivity", f"",
          f"| Threshold | Near-tie count | Near-tie rate |",
          f"|-----------|---------------|---------------|"]
for pct, cnt in near_tie_sens:
    lines.append(f"| {pct:.1%} | {cnt} | {cnt / len(eval_rows):.0%} |")

lines += [
    f"",
    f"## Per-player results",
    f"",
    (
        "| Rank | Player | Pos | DV | Best alternative | Source | Reason "
        "| Grounded | Soft flags | Explanation |"
    ),
    (
        "|------|--------|-----|----|-----------------|--------|--------"
        "|----------|------------|-------------|"
    ),
]

for r in results:
    expl    = r["explanation"].replace("|", "\\|").replace("\n", " ")
    grd_str = "yes" if r["grounded"] else "**no**"
    soft_n  = len(r["soft_flags"])
    lines.append(
        f"| {r['board_rank']} | {r['player']} | {r['position']} "
        f"| {r['draft_value']} | {r['best_alt']} "
        f"| {r['source']} | {r['reason']} | {grd_str} | {soft_n} | {expl} |"
    )

lines += [
    f"",
    f"## Human review",
    f"",
    f"Ten rows selected for manual verification "
    f"(includes all grounding_failed, ≥2 IDP, ≥2 near_tie).",
    f"",
    (
        "| # | Rank | Player | Pos | Source | Reason | Grounded | "
        "Numbers correct? | Direction correct? | Tone appropriate? | Notes |"
    ),
    (
        "|---|------|--------|-----|--------|--------|----------|"
        "-----------------|-------------------|-------------------|-------|"
    ),
]

for slot, idx in enumerate(review_indices, 1):
    r = results[idx]
    lines.append(
        f"| {slot} | {r['board_rank']} | {r['player']} | {r['position']} "
        f"| {r['source']} | {r['reason']} | {'yes' if r['grounded'] else '**no**'} "
        f"|  |  |  |  |"
    )

lines += [
    f"",
    f"**Overall verdict (fill in after review):** ",
    f"",
    f"**Issues to fix before demo:** ",
    f"",
]

out_path.write_text("\n".join(lines) + "\n")
print(f"\nSaved → docs/EVAL.md  ({len(results)} rows, "
      f"{len(review_indices)} in human-review section)")
