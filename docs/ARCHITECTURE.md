# Architecture: `sleeper_idp_draft_assistant_11.ipynb`

Real-time draft companion for a **12-team, half-PPR, IDP** Sleeper league.  
No team DEF slot. Starters: QB · RB×2 · WR×2 · TE · FLEX · K · DL×2 · LB×2 · DB×2 · IDP_FLEX. 25-round snake draft. 10 bench spots.

---

## Table of Contents

1. [Data Sources](#1-data-sources)
2. [How Rankings Are Blended](#2-how-rankings-are-blended)
3. [Points Over Replacement (POR)](#3-points-over-replacement-por)
4. [Injury Risk Weighting](#4-injury-risk-weighting)
5. [Draft Recommendation Engine](#5-draft-recommendation-engine)
6. [Waiver Tool](#6-waiver-tool)
7. [Trade Tool](#7-trade-tool)
8. [Function Reference](#8-function-reference)

---

## 1. Data Sources

### Live — Sleeper API (`https://api.sleeper.app/v1`)

| Endpoint | Used for | Cached? |
|---|---|---|
| `GET /user/{username}` | One-time user ID lookup | No |
| `GET /league/{league_id}` | Scoring settings + roster positions | No |
| `GET /draft/{draft_id}` | Draft type/status/settings | No |
| `GET /draft/{draft_id}/picks` | Live board — drafted player IDs | No (re-polled every 15 s) |
| `GET /players/nfl` | Full player database (11,981 entries: name, position, team, age, depth chart, injury status) | Yes — `sleeper_cache/players_nfl.json`, refreshed manually |
| `GET /league/{league_id}/rosters` | Full team rosters (in-season mode) | No |
| `GET /league/{league_id}/users` | Display names for trade UI | No |
| `GET /state/nfl` | Current week / season type | No |
| `GET /players/nfl/trending/add` | 24-hour add counts (waiver heat indicator) | No |

### Flat Files — `rankings/` directory

| File | Weight | Has Points? | Covers |
|---|---|---|---|
| `FantasyPros_2026_Draft_ALL_Rankings.csv` | 0.40 | No (rank-only) | Offense (QB/RB/WR/TE) |
| `rotoballer-Overall-half-ppr-stats-rankings.csv` | 0.30 | Yes (half-PPR pts) | Offense + K + DEF |
| `rotoballer-Overall-idp-stats-rankings.csv` | 0.30 | Yes (IDP pts) | DL / LB / DB |
| `draftsharks_offense_half_ppr.csv` | 0.30 | Yes | Offense + K + DEF |
| `draftsharks_idp_half_ppr.csv` | 0.30 | Yes | DL / LB / DB |
| `fantasypros_adp.csv` | n/a | n/a | ADP + per-site std (ESPN/Sleeper/CBS/NFL/RTSports/Fantrax) |
| `rankings/injury_risk_overrides.csv` | n/a | n/a | Optional manual override of per-player injury risk |

**Weights are relative** (not normalized to 1.0 upfront) — the blender computes a weighted average across whichever sources actually cover a given player.

**Points vs. rank sources:** FantasyPros is rank-only. Where a source has no real points column, the loader back-fills implied points by interpolating the player's rank onto the points *curve* of whichever loaded source **does** have real points at that position (`implied_points`). If no source has real points for a position (was true for DL/LB/DB before Draft Sharks IDP was added), a 0–100 descending proxy scale is used instead — explicitly flagged as not comparable in magnitude to offense points.

---

## 2. How Rankings Are Blended

**Pipeline:** load → normalize → fill points → blend → merge with Sleeper IDs.

### Step 1 — `load_ranking_csv(path) → DataFrame`

Each CSV is read with auto-detected column names (see `COLUMN_ALIASES`). Outputs per row:
- `name`, `rank`, `position` (trailing digits stripped; `DST` → `DEF`)
- `points` (NaN if column absent)
- `injury_prob` (Draft Sharks only; "58%" → 0.58)
- `bye` (week number)
- `team` (normalized via `TEAM_ALIASES`)
- `match_key` = `first_initial + "_" + surname(s)` — robust to abbreviated first names and multi-word surnames; name-suffixes (Jr./Sr./III…) are dropped

### Step 2 — Points fill

After loading, every row that still has `NaN` for `points` is filled:
- If a `points_curve` exists for this position → `implied_points(rank, position)` (linear interpolation over the first loaded source that has real points)
- Otherwise → `proxy_points(rank, max_rank)` = `100 × (1 − (rank−1)/(max_rank−1))`

### Step 3 — `blend_rankings(loaded_sources) → DataFrame`

1. All source DataFrames are concatenated with their weight attached.
2. **Team tiebreaker:** any `(match_key, position)` group that spans >1 distinct NFL team is split by team first — prevents averaging two different players who share an initial+surname (e.g. two same-position players with the same last name on different teams).
3. Within each `(match_key, position, team_subkey)` group, `blended_points = np.average(points, weights=weight)`.
4. `n_sources` records how many distinct CSVs covered that player.

Output columns: `match_key`, `position`, `name`, `team`, `blended_points`, `n_sources`.

### Step 4 — Merge with Sleeper IDs

Blended rows are merged with `players_df` on `(match_key, position, team)` where team is known, falling back to `(match_key, position)` alone. Duplicate Sleeper `player_id`s for the same player (stale Sleeper DB entries) are resolved by keeping the row with more complete depth-chart metadata. The result is `pool` — the master player table used for everything downstream.

---

## 3. Points Over Replacement (POR)

### `replacement_rank_for_position(pos) → int`

Computes how many players at a position are realistically draftable across the whole league:

```
starters_needed = starter_counts[pos] × num_teams
flex_starters   = FLEX_slots × num_teams × flex_share[pos]     # RB/WR/TE share FLEX
idp_flex_stars  = IDP_FLEX_slots × num_teams × flex_share[pos]  # DL/LB/DB share IDP_FLEX
bench_buffer    = total_bench_spots × bench_alloc_weight[pos]
replacement_rank = starters_needed + flex_starters + idp_flex_starters + bench_buffer
```

Flex shares: RB/WR 0.40 each, TE 0.20, DL/LB/DB 0.34 each.  
Bench weights: RB/WR 0.32, TE 0.10, QB 0.08, DL/LB/DB 0.07, K 0.00.

### `compute_por(pool) → pool`

For each position, sorts players by `blended_points` and reads off the `blended_points` of the player at `replacement_rank` as `replacement_points`. Then:

```
por = max(0, blended_points − replacement_points)
```

POR is zero-floored — below-replacement players don't get negative values that would distort downstream math.

---

## 4. Injury Risk Weighting

### Position baseline — `POSITION_INJURY_BASELINE`

Source: ProFootballLogic 2015 NFL Injury Rate Analysis, converted to `(missed_fraction, avg_injury_length_games)`:

| Position | Missed fraction | Avg injury length |
|---|---|---|
| QB | 0.069 | 3.1 games |
| RB | 0.169 | 3.9 games |
| WR | 0.125 | 3.2 games |
| TE | 0.113 | 2.6 games |
| DL | 0.109 | 2.95 games |
| LB | 0.113 | 3.0 games |
| DB | 0.119 | 2.95 games |
| K | 0.030 | 2.0 games (placeholder) |

### `estimate_injury_risk(row) → float`

Three-layer blend, capped at 0.85:

1. **Manual override** (`injury_risk_overrides.csv`): if present, use directly (capped at 0.85).
2. **Player-specific signal** (Draft Sharks `injury_prob` column): convert to fraction-of-season basis as `player_prob × avg_injury_length / 16`, then blend:  
   `risk = 0.70 × player_frac + 0.30 × pos_frac`  
   The 70/30 split is an author choice, not sourced.
3. **Position baseline only**: used when no Draft Sharks data is available.
4. **Status bump** added on top: Questionable +0.03, Doubtful +0.10, Out +0.20, IR +0.35, PUP +0.30.

### `draft_value` formula

```
risk_adjusted_por = por × (1 − injury_risk)
handcuff_bonus    = starter.injury_risk × starter.por × 0.60   (direct backup only)
draft_value       = risk_adjusted_por + handcuff_bonus
```

`BACKUP_REPLACEMENT_EFFICIENCY = 0.60` is an unsourced assumption (disclosed in notebook).

---

## 5. Draft Recommendation Engine

### `recommend_picks(pool, drafted_ids, my_players_df, roster_positions, current_pick_count, picks, top_n=15) → DataFrame`

Main entry point, called once per turn (or every 15 s in the live refresh loop).

**Step 1 — Filter available players:** removes all `drafted_ids` from `pool`.

**Step 2 — Compute `next_pick_number`:** uses snake-draft arithmetic (`next_pick_number(current_pick_count+1, MY_DRAFT_SLOT, num_teams)`) to find the pick number for the user's next turn.

**Step 3 — `team_specific_value` per player:** branches on whether the player would fill an open roster slot (FLEX-aware) or be bench depth:

#### Branch A — Open slot: `timing_value`

1. **`survival_probability(own_adp, adp_std, next_pick_num)`** — real probability the player is still available at your next pick, modeled as a normal distribution over `adp_std` (actual cross-site disagreement from FantasyPros ADP file). Returns hard 0/1 when `adp_std = 0` (unanimous consensus).  
   `prob_gone = 1 − survival_probability`

2. **`dynamic_replacement_value(candidate, available, next_pick_num)`** — counts `k` = number of players at this position with `adp ≤ next_pick_num`, then looks up `draft_value` of the player `k` ranks below the candidate in the remaining pool.  
   Falls back to `k = num_teams − 1` (one full round) when no ADP data exists for the position (all IDP) or draft slot is unknown — explicitly flagged as `basis_is_real_data = False`.

3. **Final timing value:**  
   `team_value = draft_value + prob_gone × (draft_value − replacement_value)`

#### Branch B — Bench depth: `injury_chain_value`

`chain_prob = ∏ injury_risk` for every player already on your roster at this position.  
`team_value = chain_prob × candidate.draft_value × 0.60`

**Step 4 — Trade component:**

`trade_value = 0.80 × por` when ≥2 other teams still have an open need at this position (excludes your own team).  
Applied only when `team_value < 0.30 × draft_value` (player is effectively redundant to your own team).  
`final_score = team_value + trade_component`

**Step 5 — Roster completion hard constraint:**

When `picks_left ≤ mandatory_open_slots`, recommendations are hard-filtered to only positions that can still fill a real starting gap — overrides all value calculations.

**Step 6 — Annotations:**

- `likely_gone`: `adp ≤ next_pick_num`
- `bye_conflict`: player's bye week matches a bye week already on your roster at same position
- `pick_reason`: "open slot (timing)" / "bench depth (injury chain)" / "trade value (whole/part)"
- `basis_is_real_data`: False for IDP or unknown draft slot (disclosed fallback)

### Live refresh — Section 13

```python
POLL_SECONDS = 15
MAX_ITERATIONS = 400  # ~100 min
```
Re-calls `drafted_player_ids` and `recommend_picks` on every iteration; clears output between prints.

---

## 6. Waiver Tool

### `recommend_waivers(pool, rosters, roster_positions, top_n=20) → DataFrame`

**Input data:**
- `pool` with precomputed `draft_value`, `injury_risk`, `handcuff_bonus`
- Full league rosters from `GET /league/{id}/rosters`
- Trending adds from `GET /players/nfl/trending/add` (24h count)

**Logic:**
- Filters to unowned players (not on any team's current roster)
- Same branch logic as draft (open slot → `draft_value` directly; bench depth → injury-chain value)
- ADP timing premium is **not applied** — there is no draft pick sequence on waivers
- `trending_adds_24h` is shown as a contextual signal only; it is **not folded into `final_score`** (no validated conversion method)
- Sorted by `final_score = team_value`

**Output columns:** `name`, `position`, `team`, `draft_value`, `value_basis`, `team_value`, `final_score`, `trending_adds_24h`, `bye`

---

## 7. Trade Tool

### `suggest_trades(my_roster_id, rosters, pool, roster_positions) → DataFrame`

**Input data:**
- Full league rosters
- `pool` with `draft_value`

**`team_needs_and_surplus(roster_id, ...) → (needs, surplus)`**

For each of QB/RB/WR/TE/K/DEF/DL/LB/DB:
- **Exposed** = fewer rostered than direct starter slots → `needs`
- **Weak** = starters' mean `draft_value` < league-median `draft_value` at that position → `needs`
- **Surplus** = ≥2 bench players with `draft_value > 0` beyond what direct slots require → `surplus`

**Trade matching:**
1. Find positions where `my_surplus ∩ their_needs` is non-empty → what you give
2. Find positions where `their_surplus ∩ my_needs` is non-empty → what you get
3. Skip if either side is empty (no mutual win-win)
4. Pick each side's single best player (`best_at_position`) at the matched position
5. Compute `give_value = give_player.draft_value × 0.80`, `get_value = get_player.draft_value × 0.80`
6. `value_diff = give_value − get_value` (sorted ascending by absolute diff → fairest trades first)

**Output columns:** `other_team`, `you_give`, `give_position`, `give_value`, `you_get`, `get_position`, `get_value`, `value_diff`

---

## 8. Function Reference

### Setup / API

| Function | Inputs | Returns |
|---|---|---|
| `get_user_id(username)` | Sleeper username string | Prints + returns `user_id` string |
| `get_league(league_id)` | League ID string | Raw league JSON (scoring_settings, roster_positions, total_rosters) |
| `get_draft_info(draft_id)` | Draft ID string | Raw draft JSON (status, type, settings, league_id) |
| `roster_positions_from_draft_settings(settings)` | Draft settings dict | List of position strings (fallback for standalone mock drafts) |
| `get_all_players(force_refresh=False)` | Optional bool | Dict of `player_id → player_data`; reads from `sleeper_cache/players_nfl.json` if present |
| `get_draft_picks(draft_id)` | Draft ID string | List of pick dicts |
| `get_rosters(league_id)` | League ID string | List of roster dicts |
| `get_nfl_state()` | — | NFL state dict (week, season_type) |
| `get_league_users(league_id)` | League ID string | List of user dicts with display_name |
| `get_trending(add_or_drop, lookback_hours, limit)` | Strings + ints | Dict of `player_id → add_count` |

### Normalization Utilities

| Function | Inputs | Returns |
|---|---|---|
| `normalize_team(series)` | Pandas Series of team strings | Series with unified team codes (LVR→LV, JAC→JAX, FA→NaN, etc.) |
| `clean_position(pos)` | Raw position string | Cleaned position string (trailing digits stripped, DST→DEF, combo→primary) |
| `match_key(full_name)` | Full name string | `"first_initial_surname"` key string |
| `find_column(columns, candidates)` | List of column names, list of accepted aliases | First matching column name or None |

### Rankings Pipeline

| Function | Inputs | Returns |
|---|---|---|
| `load_ranking_csv(path)` | Path to CSV | DataFrame with `name, rank, position, points, injury_prob, bye, team, match_key` |
| `implied_points(rank, position)` | Rank int, position string | Float — interpolated from first loaded source's points curve for this position |
| `proxy_points(rank, max_rank)` | Rank int, max rank int | Float 0–100 descending proxy (used only when no real points exist for position) |
| `blend_rankings(loaded_sources)` | Dict of `fname → (df, weight)` | DataFrame with `match_key, position, name, team, blended_points, n_sources` |

### POR

| Function | Inputs | Returns |
|---|---|---|
| `replacement_rank_for_position(pos)` | Position string | Int — number of draftable players at this position league-wide |
| `compute_por(pool)` | Pool DataFrame | Pool DataFrame with added `pos_rank`, `replacement_points`, `por` columns |

### Injury Risk

| Function | Inputs | Returns |
|---|---|---|
| `load_injury_overrides()` | — | Dict of `match_key → missed_fraction` from `rankings/injury_risk_overrides.csv` |
| `estimate_injury_risk(row)` | Pool row (needs `match_key`, `position`, `injury_status`) | Float 0–0.85 — expected fraction of season missed |

### Draft Tracking

| Function | Inputs | Returns |
|---|---|---|
| `drafted_player_ids(draft_id)` | Draft ID string | `(set of drafted player_id strings, list of pick dicts)` |
| `pick_team_key(p)` | Pick dict | `roster_id` or `draft_slot` (whichever is populated) |
| `my_roster_so_far(picks, my_user_id, players_df)` | Picks list, user ID, players DataFrame | players_df subset — rows for your currently drafted players |
| `next_pick_number(current_pick_count, slot, num_teams)` | Current pick count int, slot int, teams int | Pick number of your next snake-draft turn |

### FLEX-aware Slot Logic

| Function | Inputs | Returns |
|---|---|---|
| `open_slots_for_team(position_counts, roster_positions)` | Counter of pos→count, list of slot strings | Counter of slot_type→open_count (unfilled starter slots) |
| `position_is_needed(position, open_slots)` | Position string, open slots Counter | Bool — True if this position is eligible to fill any open slot |
| `team_position_counts(picks, players_df)` | Picks list, players DataFrame | Dict of `roster_id → Counter(pos → count)` |
| `teams_needing_position(position, team_counts, roster_positions, exclude_roster_id)` | Position, counts dict, slot list, exclusion ID | Int — count of other teams with an open need at this position |

### Recommendation Engine

| Function | Inputs | Returns |
|---|---|---|
| `survival_probability(own_adp, adp_std, next_pick_num)` | ADP float, ADP std float, pick number int | Float 0–1 — probability player is still available at your next pick |
| `dynamic_replacement_value(candidate_row, available, next_pick_num)` | Pool row, available DataFrame, pick number | `(replacement_draft_value, k, k_is_real_data)` |
| `timing_value(candidate_row, available, next_pick_num)` | Pool row, available DataFrame, pick number | `(team_value, k, is_real_data)` — open-slot urgency-adjusted value |
| `injury_chain_value(candidate_row, my_players_df, pool)` | Pool row, my roster DataFrame, full pool | `(value, chain_prob)` — bench-depth value discounted by injury chain |
| `bye_conflicts(available, my_players_df, pool)` | Available DataFrame, my roster DataFrame, full pool | Boolean Series — True if player's bye matches an existing same-position bye |
| `team_specific_value(candidate_row, available, my_players_df, pool, roster_positions, next_pick_num)` | Pool row + context | `(value, value_basis, basis_detail, basis_is_real_data)` |
| `trade_value_for_player(row, team_counts)` | Pool row, team counts dict | Float — `0.80 × por` if ≥2 other teams need this position, else 0.0 |
| `recommend_picks(pool, drafted_ids, my_players_df, roster_positions, current_pick_count, picks, top_n)` | Full context | Top-N DataFrame with `name, position, team, draft_value, value_basis, basis_detail, basis_is_real_data, team_value, trade_component, pick_reason, final_score, adp, likely_gone, bye, bye_conflict` |

### In-Season Tools

| Function | Inputs | Returns |
|---|---|---|
| `roster_player_ids(roster_id, rosters)` | Roster ID int, rosters list | Set of player_id strings on that roster |
| `owned_player_ids(rosters)` | Rosters list | Set of all player_id strings owned by any team |
| `full_roster_position_counts(rosters, players_df)` | Rosters list, players DataFrame | Dict of `roster_id → Counter(pos → count)` |
| `team_label(roster_id)` | Roster ID int | Display name string for that team |
| `team_needs_and_surplus(roster_id, rosters, pool, roster_positions)` | Roster ID, rosters, pool, slot list | `(needs: list of pos strings, surplus: list of pos strings)` |
| `best_at_position(player_ids, position, pool, n)` | Set of IDs, position string, pool, count | Top-n pool rows for that position from that player set |
| `suggest_trades(my_roster_id, rosters, pool, roster_positions)` | My roster ID, rosters, pool, slot list | DataFrame of proposed win-win trades sorted by fairness |
| `recommend_waivers(pool, rosters, roster_positions, top_n)` | Pool, rosters, slot list, count | Top-N waiver candidates DataFrame |

---

## Known Assumptions and Disclosed Limitations

| Item | Value | Confidence |
|---|---|---|
| Backup replacement efficiency | 0.60 | Author assumption, unsourced |
| Trade efficiency | 0.80 | Author assumption, unsourced |
| Player-specific / position baseline injury blend | 70/30 | Author choice, unsourced |
| Injury baseline data | ProFootballLogic 2015 | Dated; no complete cross-position recent table found |
| Bench allocation weights | RB/WR 0.32, TE 0.10, QB 0.08, DL/LB/DB 0.07 | Author estimate; raised DB from 0.04 after real-draft bug |
| IDP ADP coverage | Zero from all sources | Falls back to `k = num_teams − 1` (one full round); flagged |
| IDP point projections | Only from RotoBaller + Draft Sharks IDP CSVs; proxy if absent | Upgrade to a scoring-matched IDP projection system improves POR accuracy most |
| In-season pool staleness | `draft_value` is built from preseason rankings | Swap in ROS CSVs before using in-season tools |
