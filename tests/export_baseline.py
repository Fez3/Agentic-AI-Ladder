"""
export_baseline.py — run once before refactor to capture the notebook's
final pool DataFrame (all columns through draft_value) as a CSV fixture.
Replicates the notebook pipeline exactly; no logic changes.
"""
import json, math, re
from collections import Counter
from pathlib import Path

import numpy as np
import pandas as pd

# ---------------------------------------------------------------------------
# Config (mirrors notebook config cell)
# ---------------------------------------------------------------------------
LEAGUE_ID   = "1312149399605891072"
DRAFT_ID    = "1312149399610073088"
MY_USER_ID  = "989308870377947136"
MY_DRAFT_SLOT = 11

CACHE_DIR    = Path("sleeper_cache")
RANKINGS_DIR = Path("rankings")
SLEEPER_BASE = "https://api.sleeper.app/v1"

RANKING_SOURCES = {
    "FantasyPros_2026_Draft_ALL_Rankings.csv": 0.40,
    "rotoballer-Overall-half-ppr-stats-rankings.csv": 0.30,
    "rotoballer-Overall-idp-stats-rankings.csv": 0.30,
    "draftsharks_offense_half_ppr.csv": 0.30,
    "draftsharks_idp_half_ppr.csv": 0.30,
}

# ---------------------------------------------------------------------------
# Section 2 helpers (league / draft settings) — offline using cached data
# ---------------------------------------------------------------------------
import requests

def get_league(league_id):
    r = requests.get(f"{SLEEPER_BASE}/league/{league_id}")
    r.raise_for_status()
    return r.json()

def get_draft_info(draft_id):
    r = requests.get(f"{SLEEPER_BASE}/draft/{draft_id}")
    r.raise_for_status()
    return r.json()

def roster_positions_from_draft_settings(settings):
    slot_map = {
        "slots_qb": "QB", "slots_rb": "RB", "slots_wr": "WR", "slots_te": "TE",
        "slots_flex": "FLEX", "slots_k": "K", "slots_def": "DEF",
        "slots_dl": "DL", "slots_lb": "LB", "slots_db": "DB",
        "slots_idp_flex": "IDP_FLEX", "slots_super_flex": "SUPER_FLEX",
    }
    positions = []
    for key, label in slot_map.items():
        positions += [label] * settings.get(key, 0)
    bench = max(settings.get("rounds", len(positions)) - len(positions), 0)
    return positions + ["BN"] * bench

draft_info = get_draft_info(DRAFT_ID)
has_real_league = bool(draft_info.get("league_id"))

league = None
if has_real_league:
    try:
        league = get_league(draft_info["league_id"])
    except Exception:
        has_real_league = False

if has_real_league and league:
    scoring_settings = league["scoring_settings"]
    roster_positions = league["roster_positions"]
    num_teams = league["total_rosters"]
else:
    settings = draft_info["settings"]
    roster_positions = roster_positions_from_draft_settings(settings)
    num_teams = settings["teams"]
    scoring_settings = {}

starter_counts = Counter(p for p in roster_positions if p != "BN")

# ---------------------------------------------------------------------------
# Section 3 — players DB (from cache)
# ---------------------------------------------------------------------------
TEAM_ALIASES = {
    "LVR": "LV", "OAK": "LV",
    "JAC": "JAX",
    "WSH": "WAS",
    "STL": "LAR", "SD": "LAC",
    "FA": np.nan, "UNS": np.nan, "FREE AGENT": np.nan, "": np.nan, "NAN": np.nan,
}

def normalize_team(series):
    return series.astype(str).str.strip().str.upper().replace(TEAM_ALIASES)

PLAYERS_CACHE = CACHE_DIR / "players_nfl.json"
with open(PLAYERS_CACHE) as f:
    all_players_raw = json.load(f)

rows = []
for pid, p in all_players_raw.items():
    if not p.get("position"):
        continue
    rows.append({
        "player_id": pid,
        "name": f"{p.get('first_name','')} {p.get('last_name','')}".strip(),
        "position": p.get("position"),
        "team": p.get("team"),
        "age": p.get("age"),
        "years_exp": p.get("years_exp"),
        "injury_status": p.get("injury_status"),
        "injury_body_part": p.get("injury_body_part"),
        "depth_chart_order": p.get("depth_chart_order"),
        "depth_chart_position": p.get("depth_chart_position"),
    })

players_df = pd.DataFrame(rows)
players_df["team"] = normalize_team(players_df["team"])

# ---------------------------------------------------------------------------
# Section 4 — load ranking CSVs
# ---------------------------------------------------------------------------
COLUMN_ALIASES = {
    "name": ["player", "player name", "name"],
    "rank": ["rk", "rank"],
    "position": ["pos", "position"],
    "team": ["team", "tm"],
    "points": ["pts", "fpts", "projected points", "points", "proj pts", "pts (projections)"],
    "injury_prob": ["injury_prob"],
    "bye": ["bye"],
}
POSITION_ALIASES = {"DST": "DEF"}
SUFFIXES = {"jr", "sr", "ii", "iii", "iv", "v"}

def find_column(columns, candidates):
    for c in candidates:
        if c in columns:
            return c
    return None

def clean_position(pos):
    if pd.isna(pos):
        return ""
    p = str(pos).strip().upper()
    p = p.split("/")[0]
    p = re.sub(r"\d+$", "", p)
    return POSITION_ALIASES.get(p, p)

def match_key(full_name):
    if pd.isna(full_name):
        return ""
    name = str(full_name).replace(".", "").strip()
    tokens = [t for t in name.split() if t.lower().strip(",") not in SUFFIXES]
    if not tokens:
        return ""
    if len(tokens) == 1:
        return tokens[0].lower()
    first_initial = tokens[0][0].lower()
    last = " ".join(tokens[1:]).lower()
    return f"{first_initial}_{last}"

def load_ranking_csv(path):
    df = pd.read_csv(path)
    df.columns = [c.strip().lower().replace('"', "") for c in df.columns]
    name_col   = find_column(df.columns, COLUMN_ALIASES["name"])
    rank_col   = find_column(df.columns, COLUMN_ALIASES["rank"])
    pos_col    = find_column(df.columns, COLUMN_ALIASES["position"])
    team_col   = find_column(df.columns, COLUMN_ALIASES["team"])
    points_col = find_column(df.columns, COLUMN_ALIASES["points"])
    injury_col = find_column(df.columns, COLUMN_ALIASES["injury_prob"])
    if not (name_col and rank_col and pos_col):
        raise ValueError(f"{path.name}: couldn't find name/rank/position columns. Found: {list(df.columns)}")

    out = pd.DataFrame({
        "name": df[name_col].astype(str).str.strip(),
        "rank": pd.to_numeric(df[rank_col], errors="coerce"),
        "position": df[pos_col].apply(clean_position),
    })
    out["points"] = pd.to_numeric(df[points_col], errors="coerce") if points_col else np.nan
    if injury_col:
        out["injury_prob"] = (
            df[injury_col].astype(str).str.rstrip("%").pipe(pd.to_numeric, errors="coerce") / 100
        )
    else:
        out["injury_prob"] = np.nan
    bye_col = find_column(df.columns, COLUMN_ALIASES["bye"])
    out["bye"] = pd.to_numeric(df[bye_col], errors="coerce") if bye_col else np.nan
    if team_col:
        out["team"] = normalize_team(df[team_col])
    out = out.dropna(subset=["rank"])
    out = out[out["position"] != ""]
    out["match_key"] = out["name"].apply(match_key)
    return out

loaded_sources = {}
for fname, weight in RANKING_SOURCES.items():
    fpath = RANKINGS_DIR / fname
    if not fpath.exists():
        continue
    df = load_ranking_csv(fpath)
    loaded_sources[fname] = (df, weight)

# Build points curves
points_curves = {}
for fname, (df, weight) in loaded_sources.items():
    for pos, grp in df.dropna(subset=["points"]).groupby("position"):
        if pos not in points_curves:
            curve = grp.sort_values("rank")["points"].to_numpy()
            points_curves[pos] = curve

def implied_points(rank, position):
    curve = points_curves.get(position)
    if curve is None or len(curve) == 0:
        return np.nan
    xp = np.arange(1, len(curve) + 1)
    return float(np.interp(rank, xp, curve))

def proxy_points(rank, max_rank):
    if max_rank <= 1:
        return 100.0
    return 100 * (1 - (rank - 1) / (max_rank - 1))

positions_with_real_points = set(points_curves.keys())

for fname, (df, weight) in loaded_sources.items():
    max_rank_per_pos = df.groupby("position")["rank"].max().to_dict()

    def fill_points(r):
        if pd.notna(r["points"]):
            return r["points"]
        if r["position"] in positions_with_real_points:
            return implied_points(r["rank"], r["position"])
        return proxy_points(r["rank"], max_rank_per_pos.get(r["position"], r["rank"]))

    df["points"] = df.apply(fill_points, axis=1)

# Injury prob lookup
injury_prob_lookup = {}
for fname, (df, weight) in loaded_sources.items():
    for _, row in df.dropna(subset=["injury_prob"]).iterrows():
        key = (row["match_key"], row["position"])
        if key not in injury_prob_lookup:
            injury_prob_lookup[key] = row["injury_prob"]

# Bye lookup
bye_lookup = {}
for fname, (df, weight) in loaded_sources.items():
    for _, row in df.dropna(subset=["bye"]).iterrows():
        key = (row["match_key"], row["position"])
        if key not in bye_lookup:
            bye_lookup[key] = int(row["bye"])

# ---------------------------------------------------------------------------
# Section 5 — blend rankings
# ---------------------------------------------------------------------------
def blend_rankings(loaded_sources):
    frames = []
    for fname, (df, weight) in loaded_sources.items():
        cols = ["match_key", "name", "position", "points", "team"] if "team" in df.columns else \
               ["match_key", "name", "position", "points"]
        tmp = df.dropna(subset=["points"])[cols].copy()
        if "team" not in tmp.columns:
            tmp["team"] = np.nan
        tmp["weight"] = weight
        tmp["source"] = fname
        frames.append(tmp)
    combined = pd.concat(frames, ignore_index=True)

    grp = combined.groupby(["match_key", "position"])["team"]
    n_teams = grp.transform(lambda s: s.dropna().nunique())
    fallback_team = grp.transform(lambda s: s.value_counts().idxmax() if s.notna().any() else np.nan)
    combined["_subkey"] = np.where(n_teams <= 1, "single", combined["team"].fillna(fallback_team))

    def summarize(g):
        return pd.Series({
            "name": g["name"].iloc[0],
            "team": g["team"].dropna().iloc[0] if g["team"].notna().any() else np.nan,
            "blended_points": np.average(g["points"], weights=g["weight"]),
            "n_sources": g["source"].nunique(),
        })

    blended = (
        combined.groupby(["match_key", "position", "_subkey"])
        .apply(summarize, include_groups=False)
        .reset_index()
        .drop(columns=["_subkey"])
    )
    return blended.sort_values("blended_points", ascending=False)

blended_rankings = blend_rankings(loaded_sources) if loaded_sources else pd.DataFrame(
    columns=["match_key", "name", "position", "team", "blended_points", "n_sources"]
)

# ---------------------------------------------------------------------------
# Section 6 — merge with Sleeper IDs
# ---------------------------------------------------------------------------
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

# ---------------------------------------------------------------------------
# Section 7 — POR
# ---------------------------------------------------------------------------
def replacement_rank_for_position(pos):
    starters_needed = starter_counts.get(pos, 0) * num_teams
    flex_share = {
        "RB": 0.4, "WR": 0.4, "TE": 0.2,
        "DL": 0.34, "LB": 0.34, "DB": 0.34,
    }.get(pos, 0)
    flex_starters = starter_counts.get("FLEX", 0) * num_teams * flex_share
    idp_flex_starters = starter_counts.get("IDP_FLEX", 0) * num_teams * flex_share

    total_bench_spots = roster_positions.count("BN") * num_teams
    bench_alloc_weight = {
        "RB": 0.32, "WR": 0.32, "TE": 0.10, "QB": 0.08,
        "DL": 0.07, "LB": 0.07, "DB": 0.07, "K": 0.00,
    }.get(pos, 0.03)
    bench_buffer = total_bench_spots * bench_alloc_weight

    return max(1, int(starters_needed + flex_starters + idp_flex_starters + bench_buffer))

def compute_por(pool):
    pool = pool.copy()
    pool["pos_rank"] = pool.groupby("position")["blended_points"].rank(ascending=False, method="first")
    repl_map = {}
    for pos, grp in pool.groupby("position"):
        repl_idx = min(replacement_rank_for_position(pos), len(grp))
        if repl_idx < 1:
            repl_idx = len(grp)
        repl_map[pos] = grp.sort_values("pos_rank")["blended_points"].iloc[repl_idx - 1]
    pool["replacement_points"] = pool["position"].map(repl_map)
    pool["por"] = (pool["blended_points"] - pool["replacement_points"]).clip(lower=0)
    return pool

pool = compute_por(pool)

# ---------------------------------------------------------------------------
# Section 8 — injury risk + handcuff + draft_value
# ---------------------------------------------------------------------------
POSITION_INJURY_BASELINE = {
    "QB":  (0.06875, 3.1),
    "RB":  (0.16875, 3.9),
    "WR":  (0.12500, 3.2),
    "TE":  (0.11250, 2.6),
    "DL":  (0.10938, 2.95),
    "LB":  (0.11250, 3.0),
    "DB":  (0.11875, 2.95),
    "K":   (0.03000, 2.0),
    "DEF": (0.0, 0.0),
}
BACKUP_REPLACEMENT_EFFICIENCY = 0.6

injury_overrides = {}

def estimate_injury_risk(row):
    if row["match_key"] in injury_overrides:
        return min(injury_overrides[row["match_key"]], 0.85)

    pos_frac, pos_avg_len = POSITION_INJURY_BASELINE.get(row["position"], (0.12, 3.0))
    player_prob = injury_prob_lookup.get((row["match_key"], row["position"]))
    if player_prob is not None and not pd.isna(player_prob):
        player_frac = player_prob * pos_avg_len / 16
        risk = 0.7 * player_frac + 0.3 * pos_frac
    else:
        risk = pos_frac

    status_bump = {"Questionable": 0.03, "Doubtful": 0.10, "Out": 0.20, "IR": 0.35, "PUP": 0.30}
    risk += status_bump.get(row.get("injury_status"), 0.0)
    return min(risk, 0.85)

pool["injury_risk"] = pool.apply(estimate_injury_risk, axis=1)
pool["risk_adjusted_por"] = pool["por"] * (1 - pool["injury_risk"])

pool["handcuff_bonus"] = 0.0
for (team, pos), grp in pool.groupby(["team", "position"]):
    grp = grp.sort_values("depth_chart_order", na_position="last")
    if len(grp) < 2:
        continue
    starter = grp.iloc[0]
    for idx in grp.index[1:2]:
        backup_por_bonus = starter["injury_risk"] * starter["por"] * BACKUP_REPLACEMENT_EFFICIENCY
        pool.loc[idx, "handcuff_bonus"] = backup_por_bonus

pool["draft_value"] = pool["risk_adjusted_por"] + pool["handcuff_bonus"]

# ---------------------------------------------------------------------------
# Section 9 — ADP merge
# ---------------------------------------------------------------------------
def load_adp(path="fantasypros_adp.csv"):
    fpath = RANKINGS_DIR / path
    if not fpath.exists():
        return None
    df = pd.read_csv(fpath)
    df.columns = [c.strip().lower() for c in df.columns]
    df["position"] = df["pos"].apply(clean_position) if "pos" in df.columns else df["position"].apply(clean_position)
    df["adp"] = pd.to_numeric(df["adp"], errors="coerce")
    if "adp_std" in df.columns:
        df["adp_std"] = pd.to_numeric(df["adp_std"], errors="coerce")
    else:
        df["adp_std"] = np.nan
    df["match_key"] = df["name"].apply(match_key)
    df = df.dropna(subset=["adp"])
    df = df.sort_values("adp").drop_duplicates(subset=["match_key", "position"], keep="first")
    return df[["match_key", "position", "adp", "adp_std"]]

adp_df = load_adp()
if adp_df is not None:
    before = len(pool)
    pool = pool.merge(adp_df, on=["match_key", "position"], how="left")
    pool = pool.drop_duplicates(subset=["player_id"], keep="first")
else:
    pool["adp"] = np.nan
    pool["adp_std"] = np.nan

# ---------------------------------------------------------------------------
# Write fixture
# ---------------------------------------------------------------------------
out_path = Path("tests/fixtures/baseline_board.csv")
out_path.parent.mkdir(parents=True, exist_ok=True)

# Select the columns that the recommendation engine uses / produces
fixture_cols = [
    "player_id", "name_rank", "position", "team",
    "blended_points", "pos_rank", "replacement_points", "por",
    "injury_risk", "risk_adjusted_por", "handcuff_bonus", "draft_value",
    "adp", "adp_std", "bye",
]
# name_rank may not exist yet — use name column that is present
if "name_rank" not in pool.columns and "name" in pool.columns:
    pool["name_rank"] = pool["name"]

available_cols = [c for c in fixture_cols if c in pool.columns]
pool[available_cols].sort_values("draft_value", ascending=False).to_csv(out_path, index=False)
print(f"Baseline written: {out_path}  ({len(pool)} rows, columns: {available_cols})")
print(f"Pool shape: {pool.shape}")
print(f"draft_value describe:\n{pool['draft_value'].describe()}")
