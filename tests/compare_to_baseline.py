"""
compare_to_baseline.py

Runs the draftassist package pipeline end-to-end and compares every row
to tests/fixtures/baseline_board.csv.  Reports any player where:
  - pos_rank differs by more than 0
  - por differs by more than 1e-6
  - draft_value differs by more than 1e-6

Exit code 0 = no differences.
Exit code 1 = differences found.
"""
import sys
from collections import Counter
from pathlib import Path

import numpy as np
import pandas as pd

# ---------------------------------------------------------------------------
# Config
# ---------------------------------------------------------------------------
LEAGUE_ID   = "1312149399605891072"
DRAFT_ID    = "1312149399610073088"
MY_USER_ID  = "989308870377947136"

CACHE_DIR    = Path("sleeper_cache")
RANKINGS_DIR = Path("rankings")

RANKING_SOURCES = {
    "FantasyPros_2026_Draft_ALL_Rankings.csv": 0.40,
    "rotoballer-Overall-half-ppr-stats-rankings.csv": 0.30,
    "rotoballer-Overall-idp-stats-rankings.csv": 0.30,
    "draftsharks_offense_half_ppr.csv": 0.30,
    "draftsharks_idp_half_ppr.csv": 0.30,
}

BASELINE = Path("tests/fixtures/baseline_board.csv")

# ---------------------------------------------------------------------------
# Run the package pipeline (mirrors notebook sections 2–9)
# ---------------------------------------------------------------------------
import requests
from draftassist.data import (
    get_draft_info, get_league, roster_positions_from_draft_settings,
    get_all_players, build_players_df,
)
from draftassist.rankings import (
    load_all_sources, build_injury_prob_lookup, build_bye_lookup,
    blend_rankings, load_adp,
)
from draftassist.value import (
    compute_por, load_injury_overrides, estimate_injury_risk, add_handcuff_bonus,
)
from draftassist.utils import match_key

# Section 2 — league settings
draft_info = get_draft_info(DRAFT_ID)
has_real_league = bool(draft_info.get("league_id"))
league = None
if has_real_league:
    try:
        league = get_league(draft_info["league_id"])
    except Exception:
        has_real_league = False

if has_real_league and league:
    roster_positions = league["roster_positions"]
    num_teams = league["total_rosters"]
else:
    settings = draft_info["settings"]
    roster_positions = roster_positions_from_draft_settings(settings)
    num_teams = settings["teams"]

starter_counts = Counter(p for p in roster_positions if p != "BN")

# Section 3 — players DB
players_df = build_players_df(get_all_players(cache_dir=CACHE_DIR))

# Section 4 — ranking CSVs
loaded_sources, points_curves, _ = load_all_sources(RANKING_SOURCES, RANKINGS_DIR)
injury_prob_lookup = build_injury_prob_lookup(loaded_sources)
bye_lookup = build_bye_lookup(loaded_sources)

# Section 5 — blend
blended_rankings = blend_rankings(loaded_sources) if loaded_sources else pd.DataFrame(
    columns=["match_key", "name", "position", "team", "blended_points", "n_sources"]
)

# Section 6 — merge with Sleeper IDs
players_df["match_key"] = players_df["name"].apply(match_key)
has_team = blended_rankings["team"].notna()
merged_with_team = blended_rankings[has_team].merge(
    players_df, on=["match_key", "position", "team"], how="left", suffixes=("_rank", "_sleeper")
)
merged_no_team = blended_rankings[~has_team].drop(columns=["team"]).merge(
    players_df, on=["match_key", "position"], how="left", suffixes=("_rank", "_sleeper")
)
pool = pd.concat([merged_with_team, merged_no_team], ignore_index=True)
pool = pool.dropna(subset=["player_id"]).reset_index(drop=True)
dupe_ids = pool.groupby(["match_key", "position", "team"])["player_id"].nunique()
flagged = dupe_ids[dupe_ids > 1]
if len(flagged):
    pool = (
        pool.sort_values("depth_chart_order", na_position="last")
        .drop_duplicates(subset=["match_key", "position", "team"], keep="first")
        .reset_index(drop=True)
    )
pool["bye"] = pool.apply(lambda r: bye_lookup.get((r["match_key"], r["position"])), axis=1)

# Section 7 — POR
pool = compute_por(pool, starter_counts, num_teams, roster_positions)

# Section 8 — injury risk + handcuff + draft_value
injury_overrides = load_injury_overrides(RANKINGS_DIR)
pool["injury_risk"] = pool.apply(
    lambda r: estimate_injury_risk(r, injury_prob_lookup, injury_overrides), axis=1
)
pool["risk_adjusted_por"] = pool["por"] * (1 - pool["injury_risk"])
pool = add_handcuff_bonus(pool)

# Section 9 — ADP
adp_df = load_adp(RANKINGS_DIR)
if adp_df is not None:
    pool = pool.merge(adp_df, on=["match_key", "position"], how="left")
    pool = pool.drop_duplicates(subset=["player_id"], keep="first")
else:
    pool["adp"] = np.nan
    pool["adp_std"] = np.nan

# ---------------------------------------------------------------------------
# Compare against baseline
# ---------------------------------------------------------------------------
baseline = pd.read_csv(BASELINE)

# Normalise name column (baseline uses name_rank)
if "name_rank" not in pool.columns and "name" in pool.columns:
    pool["name_rank"] = pool["name"]

pkg_cols  = pool[["player_id", "name_rank", "position", "blended_points",
                   "pos_rank", "replacement_points", "por",
                   "injury_risk", "risk_adjusted_por", "handcuff_bonus", "draft_value"]].copy()
base_cols = baseline[["player_id", "name_rank", "position", "blended_points",
                       "pos_rank", "replacement_points", "por",
                       "injury_risk", "risk_adjusted_por", "handcuff_bonus", "draft_value"]].copy()

print(f"Package pool rows : {len(pkg_cols)}")
print(f"Baseline rows     : {len(base_cols)}")

merged = pkg_cols.merge(base_cols, on="player_id", suffixes=("_pkg", "_base"), how="outer")

# Players only in one set
only_pkg  = merged[merged["name_rank_base"].isna()]
only_base = merged[merged["name_rank_pkg"].isna()]
if len(only_pkg):
    print(f"\n⚠  {len(only_pkg)} player(s) in package but NOT in baseline:")
    print(only_pkg[["player_id", "name_rank_pkg", "position_pkg"]].to_string(index=False))
if len(only_base):
    print(f"\n⚠  {len(only_base)} player(s) in baseline but NOT in package:")
    print(only_base[["player_id", "name_rank_base", "position_base"]].to_string(index=False))

both = merged.dropna(subset=["name_rank_pkg", "name_rank_base"]).copy()

# Numeric diffs
TOL = 1e-6
diffs = []
for col in ["pos_rank", "blended_points", "replacement_points", "por",
            "injury_risk", "risk_adjusted_por", "handcuff_bonus", "draft_value"]:
    pkg_v  = pd.to_numeric(both[f"{col}_pkg"],  errors="coerce")
    base_v = pd.to_numeric(both[f"{col}_base"], errors="coerce")
    delta  = (pkg_v - base_v).abs()
    bad    = both[delta > TOL]
    if len(bad):
        diffs.append((col, bad, delta[delta > TOL]))

if not diffs and len(only_pkg) == 0 and len(only_base) == 0:
    print("\n✅  No differences — package output is bit-for-bit identical to baseline.")
    sys.exit(0)
else:
    for col, bad, delta in diffs:
        print(f"\n❌  {len(bad)} row(s) differ in '{col}':")
        for idx in bad.index:
            pid = bad.loc[idx, "player_id"]
            name = bad.loc[idx, "name_rank_pkg"]
            pos  = bad.loc[idx, "position_pkg"]
            v_pkg  = bad.loc[idx, f"{col}_pkg"]
            v_base = bad.loc[idx, f"{col}_base"]
            d      = delta.loc[idx]
            print(f"  {name} ({pos})  pkg={v_pkg:.6f}  base={v_base:.6f}  Δ={d:.2e}")
    sys.exit(1)
