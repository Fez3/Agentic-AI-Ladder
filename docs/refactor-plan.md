# Refactor Plan: `sleeper_idp_draft_assistant_11.ipynb` → `draftassist/` package

## Overview — Confirmed Design Decisions

- **`draftassist/utils.py`** holds all shared string-manipulation helpers (`normalize_team`, `clean_position`, `match_key`, and their constants `TEAM_ALIASES`, `POSITION_ALIASES`, `SUFFIXES`). Both `data.py` and `rankings.py` import from it. This keeps `data.py` strictly about API/network/disk concerns.
- **`team_label`** receives `roster_owner_map` and `display_name_by_owner` as explicit parameters (no class wrapper).

## Overview

Extract all reusable logic from the monolithic notebook into an importable Python package `draftassist/` with four modules, keeping notebook behavior 100% identical. The notebook becomes a thin orchestration shell that imports from the package.

No new features. No behavioral changes. No new abstractions beyond what is needed for clean module boundaries.

The package now has **five** modules: `utils.py`, `data.py`, `rankings.py`, `value.py`, `inseason.py`.

---

## Shared State / Globals That Become Parameters

The notebook relies on several module-level names that are set once and then read implicitly by every function below them. Each one must become an explicit parameter (or a return value passed down) rather than a captured global.

| Notebook global | Currently used by | Becomes |
|---|---|---|
| `SLEEPER_BASE` | All API functions | Constant in `data.py`; not a parameter (never changes) |
| `CACHE_DIR` / `PLAYERS_CACHE` | `get_all_players` | Parameter `cache_dir: Path` to `get_all_players` |
| `RANKINGS_DIR` | `load_ranking_csv`, `load_adp`, `load_injury_overrides` | Parameter `rankings_dir: Path` to each loader |
| `COLUMN_ALIASES` | `load_ranking_csv` | Module-level constant in `rankings.py` (private) |
| `POSITION_ALIASES`, `SUFFIXES` | `clean_position`, `match_key` | Module-level constants in `utils.py` (private) |
| `TEAM_ALIASES` | `normalize_team` | Module-level constant in `utils.py` |
| `RANKING_SOURCES` | loading loop | Parameter `sources: dict[str, float]` passed to `load_all_sources` |
| `points_curves` | `implied_points` | Returned by `load_all_sources`, passed to `blend_rankings` |
| `loaded_sources` | `blend_rankings`, injury/bye lookup loops | Returned by `load_all_sources` |
| `injury_prob_lookup` | `estimate_injury_risk` | Returned by `build_injury_prob_lookup(loaded_sources)` and passed in |
| `bye_lookup` | `pool["bye"]` attachment in section 6 | Returned by `build_bye_lookup(loaded_sources)` and passed in |
| `num_teams` | `replacement_rank_for_position`, `recommend_picks`, roster helpers | Parameter `num_teams: int` |
| `starter_counts` | `replacement_rank_for_position`, `team_needs_and_surplus` | Parameter `starter_counts: Counter` |
| `roster_positions` | `open_slots_for_team`, `recommend_picks`, waiver/trade tools | Parameter `roster_positions: list[str]` |
| `MY_DRAFT_SLOT` | `recommend_picks` via `next_pick_number` | Parameter `my_draft_slot: int \| None` |
| `my_team_key` | `my_roster_so_far`, `trade_value_for_player` | Parameter `my_team_key` passed to consumers |
| `my_roster_id` | `suggest_trades`, `recommend_waivers` | Parameter `my_roster_id` |
| `BACKUP_REPLACEMENT_EFFICIENCY` | `estimate_injury_risk` formula, `injury_chain_value`, handcuff loop | Module-level constant in `value.py` (never tuned at runtime) |
| `TRADE_EFFICIENCY` | `trade_value_for_player`, `suggest_trades` | Module-level constant in `inseason.py` |
| `IDP_POSITIONS` | IDP coverage check | Module-level constant in `rankings.py` |
| `SLOT_ELIGIBILITY`, `SLOT_FILL_ORDER` | `open_slots_for_team`, `position_is_needed` | Module-level constants in `value.py` |
| `POSITION_INJURY_BASELINE` | `estimate_injury_risk` | Module-level constant in `value.py` |
| `injury_overrides` | `estimate_injury_risk` | Returned by `load_injury_overrides(rankings_dir)`, passed as parameter |
| `players_df` | many functions | Return value of `build_players_df(cache_dir)`, passed down |
| `pool` | recommendation engine, waiver/trade tools | Built by notebook orchestration, passed to every consumer |

---

## Sub-Tasks

---

### Sub-task 1 — Scaffold `draftassist/` package

**Intent:** Create the directory and module files so subsequent sub-tasks have concrete files to edit.

**Expected Outcomes:**
- `draftassist/__init__.py` exists (may be empty or re-export key symbols)
- `draftassist/utils.py`, `draftassist/data.py`, `draftassist/rankings.py`, `draftassist/value.py`, `draftassist/inseason.py` all exist as empty or stub files

**Todo List:**
1. Create `draftassist/` directory
2. Create `draftassist/__init__.py` (empty)
3. Create `draftassist/utils.py` (stub with standard imports)
4. Create `draftassist/data.py` (stub with standard imports)
5. Create `draftassist/rankings.py` (stub with standard imports)
6. Create `draftassist/value.py` (stub with standard imports)
7. Create `draftassist/inseason.py` (stub with standard imports)

**Relevant Context:** `\\wsl.localhost\Ubuntu-22.04\home\fez\projects\HLP\HLP\` workspace root

**Status:** [ ] pending

---

### Sub-task 2 — Populate `draftassist/utils.py`

**Intent:** Collect all shared string-manipulation helpers that are used by both `data.py` and `rankings.py`. Keeping them in a single base module eliminates the need for either to import from the other.

**Expected Outcomes:**
- `utils.py` contains the constants and three helper functions listed below
- `data.py` and `rankings.py` both import from `utils.py`; nothing imports `utils.py` from outside the package other than the notebook itself (if it needs `match_key` for `pool["match_key"]` construction)

**Todo List:**
1. Add module-level constants: `TEAM_ALIASES`, `POSITION_ALIASES`, `SUFFIXES`
2. Move `normalize_team(series)` — uses `TEAM_ALIASES`
3. Move `clean_position(pos)` — uses `POSITION_ALIASES`
4. Move `match_key(full_name)` — uses `SUFFIXES`

**Relevant Context:** Notebook section 3 (`TEAM_ALIASES`, `normalize_team`) and section 4 (`POSITION_ALIASES`, `SUFFIXES`, `clean_position`, `match_key`)

**Status:** [ ] pending

---

### Sub-task 3 — Populate `draftassist/data.py`

**Intent:** Move all Sleeper API calls and player-database logic into one module. These are the functions that touch the network or the `sleeper_cache/` disk store. String helpers are imported from `utils.py`.

**Expected Outcomes:**
- All functions listed below live in `data.py`
- Each function signature accepts explicit parameters for anything that was previously a notebook global (see table above)
- Imports `normalize_team` from `utils.py`; no imports from `rankings.py`, `value.py`, or `inseason.py`

**Todo List:**
1. Add module-level constant: `SLEEPER_BASE`
2. Move `get_user_id(username)`
3. Move `get_league(league_id)`
4. Move `get_draft_info(draft_id)`
5. Move `roster_positions_from_draft_settings(settings)`
6. Move `get_all_players(force_refresh=False, cache_dir=Path("sleeper_cache"))` — add `cache_dir: Path` parameter
7. Move `build_players_df(all_players_raw)` — extract the inline loop from the notebook cell that builds `players_df` into a named function; calls `normalize_team` imported from `utils.py`
8. Move `get_draft_picks(draft_id)`
9. Move `drafted_player_ids(draft_id)` — depends on `get_draft_picks`, both in `data.py`
10. Move `pick_team_key(p)`
11. Move `my_roster_so_far(picks, my_user_id, players_df, my_team_key)` — `my_team_key` was a notebook global; add as explicit parameter
12. Move `get_rosters(league_id)`
13. Move `get_nfl_state()`
14. Move `get_league_users(league_id)`
15. Move `get_trending(add_or_drop, lookback_hours, limit)`

**Relevant Context:**
- Notebook sections 1–3, 10 (live draft tracking), 11 (rosters), 14 (in-season setup)
- `my_roster_so_far` currently reads `globals().get("my_team_key")` — that global access must become a regular parameter

**Status:** [ ] pending

---

### Sub-task 4 — Populate `draftassist/rankings.py`

**Intent:** Move all ranking CSV loading, blending, and derived-lookup logic into one module. This is the pipeline that produces `blended_rankings`, `injury_prob_lookup`, and `bye_lookup`.

**Expected Outcomes:**
- All functions listed below live in `rankings.py`
- `load_all_sources` is a new function that wraps the notebook's loading loop, points-curve construction, and fill-points passes
- `build_injury_prob_lookup` and `build_bye_lookup` are new thin wrappers around the inline loops in the notebook
- Module imports `normalize_team`, `match_key`, `clean_position` from `utils.py`

**Todo List:**
1. Move module-level constants: `COLUMN_ALIASES`, `IDP_POSITIONS`
2. Move `find_column(columns, candidates)`
3. Move `load_ranking_csv(path)` — depends on `find_column`, `clean_position`, `match_key`, `normalize_team` (import from `data.py`)
4. Move `implied_points(rank, position, points_curves)` — `points_curves` was a notebook global; add as explicit parameter
5. Move `proxy_points(rank, max_rank)` — no changes needed
6. Extract `load_all_sources(sources: dict[str, float], rankings_dir: Path) -> tuple[dict, dict, bool]`:
   - `sources` = `{filename: weight}` dict (was `RANKING_SOURCES` global)
   - `rankings_dir` replaces `RANKINGS_DIR` global
   - Internally: iterate sources, call `load_ranking_csv`, build `points_curves`, fill missing points on each loaded df, run IDP coverage check
   - Returns `(loaded_sources, points_curves, any_idp_points)`
7. Extract `build_injury_prob_lookup(loaded_sources) -> dict` from the inline loop in section 4
8. Extract `build_bye_lookup(loaded_sources) -> dict` from the inline loop in section 4
9. Move `blend_rankings(loaded_sources) -> DataFrame` — no parameter changes (already takes `loaded_sources`)
10. Move `load_adp(path, rankings_dir) -> DataFrame | None` — from section 9; `rankings_dir` replaces `RANKINGS_DIR` global

**Relevant Context:**
- Notebook section 4 (CSV loading, points curves, injury/bye lookups)
- Notebook section 5 (`blend_rankings`)
- Notebook section 9 (`load_adp`)
- `implied_points` closes over `points_curves` in the notebook; that capture must become a parameter

**Status:** [ ] pending

---

### Sub-task 5 — Populate `draftassist/value.py`

**Intent:** Move all value-computation logic — POR, injury risk, handcuff bonuses, ADP merging, the full recommendation engine, and roster-slot helpers — into one module.

**Expected Outcomes:**
- All functions listed below live in `value.py`
- Every function that previously read a notebook global receives that value as an explicit parameter
- Module imports `match_key` from `utils.py` if needed; no imports from `data.py`, `rankings.py`, or `inseason.py`

**Todo List:**
1. Move module-level constants: `POSITION_INJURY_BASELINE`, `BACKUP_REPLACEMENT_EFFICIENCY`, `SLOT_ELIGIBILITY`, `SLOT_FILL_ORDER`
2. Move `replacement_rank_for_position(pos, starter_counts, num_teams, roster_positions)` — `starter_counts`, `num_teams`, `roster_positions` were notebook globals
3. Move `compute_por(pool, starter_counts, num_teams, roster_positions)` — passes through to `replacement_rank_for_position`
4. Move `load_injury_overrides(rankings_dir) -> dict` — `rankings_dir` replaces `RANKINGS_DIR` global
5. Move `estimate_injury_risk(row, injury_prob_lookup, injury_overrides)` — `injury_prob_lookup` and `injury_overrides` were notebook globals
6. Move handcuff bonus computation — extract from the inline loop at the bottom of section 8 into a named function `add_handcuff_bonus(pool) -> DataFrame`
7. Move `open_slots_for_team(position_counts, roster_positions)` — no changes (already parameterized)
8. Move `position_is_needed(position, open_slots)` — no changes
9. Move `team_position_counts(picks, players_df)` — no changes
10. Move `teams_needing_position(position, team_counts, roster_positions, num_teams, exclude_roster_id)` — `num_teams` was a notebook global; add as explicit parameter
11. Move `trade_value_for_player(row, team_counts, roster_positions, num_teams, my_team_key)` — `roster_positions`, `num_teams`, `my_team_key` were notebook globals
12. Move `next_pick_number(current_pick_count, slot, num_teams)` — no changes (already parameterized)
13. Move `dynamic_replacement_value(candidate_row, available, next_pick_num, num_teams)` — `num_teams` was a notebook global (used in fallback `k = num_teams - 1`)
14. Move `survival_probability(own_adp, adp_std, next_pick_num)` — no changes
15. Move `timing_value(candidate_row, available, next_pick_num, num_teams)` — passes `num_teams` down
16. Move `injury_chain_value(candidate_row, my_players_df, pool)` — no changes
17. Move `bye_conflicts(available, my_players_df, pool)` — no changes
18. Move `team_specific_value(candidate_row, available, my_players_df, pool, roster_positions, next_pick_num, num_teams)` — `num_teams` added
19. Move `recommend_picks(pool, drafted_ids, my_players_df, roster_positions, current_pick_count, picks, players_df, my_draft_slot, num_teams, my_team_key, top_n=15)` — `players_df`, `my_draft_slot`, `num_teams`, `my_team_key` were notebook globals

**Relevant Context:**
- Notebook sections 7, 8, 11 (slot helpers, trade value), 12 (recommendation engine)
- `estimate_injury_risk` reads `injury_prob_lookup` and `injury_overrides` as notebook globals — both must become parameters
- `recommend_picks` reads `players_df` as a notebook global (passed to `team_position_counts`) — must become an explicit parameter
- `trade_value_for_player` reads `my_team_key`, `roster_positions`, `num_teams` as globals

**Status:** [ ] pending

---

### Sub-task 6 — Populate `draftassist/inseason.py`

**Intent:** Move all in-season (waiver and trade) tools into one module.

**Expected Outcomes:**
- All functions listed below live in `inseason.py`
- Module imports `open_slots_for_team`, `position_is_needed`, `injury_chain_value` from `value.py`
- Does NOT import from `data.py` — `roster_player_ids` and `owned_player_ids` are defined here (they were inline in the notebook, not in `data.py`)

**Todo List:**
1. Move module-level constant: `TRADE_EFFICIENCY`
2. Move `roster_player_ids(roster_id, rosters)` — currently defined inline in section 14; already a named function
3. Move `owned_player_ids(rosters)`
4. Move `full_roster_position_counts(rosters, players_df)`
5. Move `team_label(roster_id, roster_owner_map, display_name_by_owner)` — `roster_owner_map` and `display_name_by_owner` were notebook globals; add as parameters
6. Move `recommend_waivers(pool, rosters, roster_positions, my_current_ids, players_df, trending_add_counts, top_n=20)` — `my_current_ids`, `players_df`, `trending_add_counts` were notebook globals; add as explicit parameters
7. Move `team_needs_and_surplus(roster_id, rosters, pool, roster_positions, starter_counts)` — `starter_counts` was a notebook global
8. Move `best_at_position(player_ids, position, pool, n=1)`
9. Move `suggest_trades(my_roster_id, rosters, pool, roster_positions, starter_counts)` — `starter_counts` was a notebook global

**Relevant Context:**
- Notebook sections 14, 15, 16
- `recommend_waivers` calls `injury_chain_value` from what will be `value.py` — cross-module import

**Status:** [ ] pending

---

### Sub-task 7 — Rewrite notebook to import from `draftassist/`

**Intent:** Replace all function definitions in the notebook with imports and wire existing local calls to the now-explicit parameter signatures. The notebook becomes a thin orchestration shell: config → build data structures → call package functions → display results.

**Expected Outcomes:**
- Notebook cells no longer contain function definitions (except the live refresh loop, which is orchestration code, not a reusable function)
- All `def` blocks are replaced by `from draftassist.X import ...`
- The notebook's execution order is unchanged (sections 1–16 still run top-to-bottom)
- Notebook output is identical to the pre-refactor version

**Todo List:**
1. Replace section 1 (user_id helper) with `from draftassist.data import get_user_id`
2. Replace section 2 (league/draft setup) with `from draftassist.data import get_league, get_draft_info, roster_positions_from_draft_settings`
3. Replace section 3 (players DB) with `from draftassist.data import get_all_players, build_players_df` and `from draftassist.utils import normalize_team`; call `players_df = build_players_df(get_all_players(cache_dir=CACHE_DIR))`
4. Replace section 4 (CSV loading) with `from draftassist.rankings import load_all_sources, build_injury_prob_lookup, build_bye_lookup` and call `loaded_sources, points_curves, _ = load_all_sources(RANKING_SOURCES, RANKINGS_DIR)`
5. Replace section 5 (blend) with `from draftassist.rankings import blend_rankings`
6. Section 6 (merge with Sleeper IDs) is pure pandas pipeline — keep as notebook code (no function to move)
7. Replace section 7 (POR) with `from draftassist.value import compute_por` and pass `starter_counts`, `num_teams`, `roster_positions` as arguments
8. Replace section 8 (injury risk) with `from draftassist.value import load_injury_overrides, estimate_injury_risk, add_handcuff_bonus`
9. Replace section 9 (ADP) with `from draftassist.rankings import load_adp`
10. Replace section 10 (draft picks) with `from draftassist.data import get_draft_picks, drafted_player_ids`
11. Replace section 11 (rosters / trade value) with `from draftassist.data import get_rosters` and `from draftassist.value import open_slots_for_team, position_is_needed, team_position_counts, teams_needing_position, trade_value_for_player`
12. Replace section 12 (recommendation engine) with `from draftassist.value import recommend_picks` and pass all formerly-global args explicitly
13. Keep section 13 (live refresh loop) as notebook code — it is orchestration, not a reusable function
14. Replace section 14 (in-season setup) with `from draftassist.data import get_nfl_state, get_league_users` and `from draftassist.inseason import roster_player_ids, owned_player_ids, full_roster_position_counts, team_label`
15. Replace section 15 (waivers) with `from draftassist.inseason import recommend_waivers` and pass explicit args
16. Replace section 16 (trades) with `from draftassist.inseason import suggest_trades` and pass explicit args

**Relevant Context:**
- The notebook's config cell (`LEAGUE_ID`, `DRAFT_ID`, `MY_USER_ID`, `MY_DRAFT_SLOT`, `CACHE_DIR`, `RANKINGS_DIR`, `RANKING_SOURCES`) stays exactly as-is — all user config remains in the notebook
- Section 6 (Sleeper ID merge) is pure DataFrame manipulation that runs inline; it's not a function in the notebook and doesn't need to become one
- `starter_counts` is derived inline from `roster_positions` with a one-liner Counter — keep that in the notebook

**Status:** [ ] pending

---

### Sub-task 8 — Validation

**Intent:** Verify the refactored notebook produces the same output as before and the package is importable as a standalone module.

**Expected Outcomes:**
- `import draftassist` succeeds in a fresh Python session without side effects
- `python -c "from draftassist import data, rankings, value, inseason"` exits cleanly
- Running the notebook end-to-end produces the same `pool`, `recommend_picks`, and sanity-check tables as the pre-refactor version (checked by comparing `pool.shape`, `pool["draft_value"].describe()`, and recommendation table column names)
- No new lint errors from the package files (`pyflakes` or equivalent)

**Todo List:**
1. Run `python -c "from draftassist import data, rankings, value, inseason"` and confirm no import errors
2. Run notebook top-to-bottom and confirm `pool.shape` and `pool["draft_value"].describe()` match pre-refactor output (documented in existing cell outputs)
3. Confirm `recommend_picks` output columns match the pre-refactor column list
4. Spot-check that `suggest_trades` and `recommend_waivers` signatures work without errors

**Relevant Context:**
- Pre-refactor cell output for `pool.shape` can be inferred from the notebook's section 6 output: 607 rows matched
- Pre-refactor top-20 `draft_value` values are recorded in section 8's output cell

**Status:** [ ] pending

---

## Function-to-Module Mapping (complete reference)

### `draftassist/utils.py`

| Function / Constant | Source section | Parameter changes from notebook |
|---|---|---|
| `TEAM_ALIASES` (const) | Section 3 | Moved from section 3 |
| `POSITION_ALIASES` (const) | Section 4 | Moved from section 4 |
| `SUFFIXES` (const) | Section 4 | Moved from section 4 |
| `normalize_team(series)` | Section 3 | None |
| `clean_position(pos)` | Section 4 | None |
| `match_key(full_name)` | Section 4 | None |

### `draftassist/data.py`

| Function | Source section | Parameter changes from notebook |
|---|---|---|
| `SLEEPER_BASE` (const) | Config cell | — |
| `get_user_id(username)` | Section 1 | None |
| `get_league(league_id)` | Section 2 | None |
| `get_draft_info(draft_id)` | Section 2 | None |
| `roster_positions_from_draft_settings(settings)` | Section 2 | None |
| `get_all_players(force_refresh, cache_dir)` | Section 3 | Add `cache_dir: Path` |
| `build_players_df(all_players_raw)` | Section 3 (inline) | New extraction; imports `normalize_team` from `utils` |
| `get_draft_picks(draft_id)` | Section 10 | None |
| `drafted_player_ids(draft_id)` | Section 10 | None |
| `pick_team_key(p)` | Section 10 | None |
| `my_roster_so_far(picks, my_user_id, players_df, my_team_key)` | Section 10 | Add `my_team_key` parameter |
| `get_rosters(league_id)` | Section 11 | None |
| `get_nfl_state()` | Section 14 | None |
| `get_league_users(league_id)` | Section 14 | None |
| `get_trending(add_or_drop, lookback_hours, limit)` | Section 15 | None |

### `draftassist/rankings.py`

| Function | Source section | Parameter changes from notebook |
|---|---|---|
| `COLUMN_ALIASES` (const) | Section 4 | — |
| `IDP_POSITIONS` (const) | Section 4 | — |
| `find_column(columns, candidates)` | Section 4 | None |
| `load_ranking_csv(path)` | Section 4 | None (imports helpers from `data.py`) |
| `implied_points(rank, position, points_curves)` | Section 4 | Add `points_curves` parameter |
| `proxy_points(rank, max_rank)` | Section 4 | None |
| `load_all_sources(sources, rankings_dir)` | Section 4 (inline loop) | New extraction; `rankings_dir: Path` |
| `build_injury_prob_lookup(loaded_sources)` | Section 4 (inline loop) | New extraction |
| `build_bye_lookup(loaded_sources)` | Section 4 (inline loop) | New extraction |
| `blend_rankings(loaded_sources)` | Section 5 | None |
| `load_adp(path, rankings_dir)` | Section 9 | Add `rankings_dir: Path` |

### `draftassist/value.py`

| Function | Source section | Parameter changes from notebook |
|---|---|---|
| `POSITION_INJURY_BASELINE` (const) | Section 8 | — |
| `BACKUP_REPLACEMENT_EFFICIENCY` (const) | Section 8 | — |
| `SLOT_ELIGIBILITY` (const) | Section 11 | — |
| `SLOT_FILL_ORDER` (const) | Section 11 | — |
| `replacement_rank_for_position(pos, starter_counts, num_teams, roster_positions)` | Section 7 | Add `starter_counts`, `num_teams`, `roster_positions` |
| `compute_por(pool, starter_counts, num_teams, roster_positions)` | Section 7 | Add `starter_counts`, `num_teams`, `roster_positions` |
| `load_injury_overrides(rankings_dir)` | Section 8 | Add `rankings_dir: Path` |
| `estimate_injury_risk(row, injury_prob_lookup, injury_overrides)` | Section 8 | Add `injury_prob_lookup`, `injury_overrides` |
| `add_handcuff_bonus(pool)` | Section 8 (inline loop) | New extraction; pure function of `pool` |
| `open_slots_for_team(position_counts, roster_positions)` | Section 11 | None |
| `position_is_needed(position, open_slots)` | Section 11 | None |
| `team_position_counts(picks, players_df)` | Section 11 | None |
| `teams_needing_position(position, team_counts, roster_positions, num_teams, exclude_roster_id)` | Section 11 | Add `num_teams` |
| `trade_value_for_player(row, team_counts, roster_positions, num_teams, my_team_key)` | Section 11 | Add `roster_positions`, `num_teams`, `my_team_key` |
| `next_pick_number(current_pick_count, slot, num_teams)` | Section 9 | None |
| `dynamic_replacement_value(candidate_row, available, next_pick_num, num_teams)` | Section 12 | Add `num_teams` |
| `survival_probability(own_adp, adp_std, next_pick_num)` | Section 12 | None |
| `timing_value(candidate_row, available, next_pick_num, num_teams)` | Section 12 | Add `num_teams` |
| `injury_chain_value(candidate_row, my_players_df, pool)` | Section 12 | None |
| `bye_conflicts(available, my_players_df, pool)` | Section 12 | None |
| `team_specific_value(candidate_row, available, my_players_df, pool, roster_positions, next_pick_num, num_teams)` | Section 12 | Add `num_teams` |
| `recommend_picks(pool, drafted_ids, my_players_df, roster_positions, current_pick_count, picks, players_df, my_draft_slot, num_teams, my_team_key, top_n)` | Section 12 | Add `players_df`, `my_draft_slot`, `num_teams`, `my_team_key` |

### `draftassist/inseason.py`

| Function | Source section | Parameter changes from notebook |
|---|---|---|
| `TRADE_EFFICIENCY` (const) | Section 11 | — |
| `roster_player_ids(roster_id, rosters)` | Section 14 | None |
| `owned_player_ids(rosters)` | Section 14 | None |
| `full_roster_position_counts(rosters, players_df)` | Section 14 | None |
| `team_label(roster_id, roster_owner_map, display_name_by_owner)` | Section 14 | Add `roster_owner_map`, `display_name_by_owner` |
| `recommend_waivers(pool, rosters, roster_positions, my_current_ids, players_df, trending_add_counts, top_n)` | Section 15 | Add `my_current_ids`, `players_df`, `trending_add_counts` |
| `team_needs_and_surplus(roster_id, rosters, pool, roster_positions, starter_counts)` | Section 16 | Add `starter_counts` |
| `best_at_position(player_ids, position, pool, n)` | Section 16 | None |
| `suggest_trades(my_roster_id, rosters, pool, roster_positions, starter_counts)` | Section 16 | Add `starter_counts` |

---

## Cross-Module Import Graph

```
utils.py         (no internal imports)
    ↑         ↑
data.py       rankings.py      (both import normalize_team, match_key, clean_position from utils)
                  ↑
              value.py         (imports match_key from utils if needed; no rankings imports)
                  ↑
              inseason.py      (imports slot helpers and injury_chain_value from value)
```

No circular dependencies. `utils.py` has no package-internal imports.

---

## Non-Goals

- Do not add type annotations beyond what already exists
- Do not add `__all__` exports unless needed for a name collision
- Do not convert the notebook to a script or CLI
- Do not add tests (out of scope)
- Do not change the config cell or any user-facing IDs/constants in the notebook
- Do not optimize, refactor, or improve any algorithm — behavior must be identical
