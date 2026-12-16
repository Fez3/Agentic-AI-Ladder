"""
draftassist.value
~~~~~~~~~~~~~~~~~
Points Over Replacement, injury-risk discounting, handcuff expected value,
FLEX-aware roster-slot logic, ADP-based timing analysis, and the live draft
recommendation engine.

No imports from :mod:`draftassist.data`, :mod:`draftassist.rankings`, or
:mod:`draftassist.inseason`.  Imports helpers from
:mod:`draftassist.utils` only.
"""
from __future__ import annotations

import math
from collections import Counter
from pathlib import Path
from typing import Optional

import numpy as np
import pandas as pd

from draftassist.utils import pick_team_key

# ---------------------------------------------------------------------------
# Module-level constants
# ---------------------------------------------------------------------------

#: Expected fraction of a 16-game season missed to injury (missed_fraction)
#: and average injury length in games (avg_injury_length_games) per position.
#: Source: ProFootballLogic 2015 NFL Injury Rate Analysis — derived from their
#: "Games Available of 16" column: ``(16 - games_available) / 16``.
#: DL = avg(DE, DT), DB = avg(CB, S).
#: K and DEF are not in the source study; K uses a rough placeholder.
POSITION_INJURY_BASELINE: dict[str, tuple[float, float]] = {
    "QB":  (0.06875, 3.1),
    "RB":  (0.16875, 3.9),
    "WR":  (0.12500, 3.2),
    "TE":  (0.11250, 2.6),
    "DL":  (0.10938, 2.95),
    "LB":  (0.11250, 3.0),
    "DB":  (0.11875, 2.95),
    "K":   (0.03000, 2.0),   # low-confidence placeholder, not in source study
    "DEF": (0.0,     0.0),   # team entity, not applicable
}

#: Fraction of a starter's production a direct backup replicates while starting.
#: Assumption — not sourced from published data.
BACKUP_REPLACEMENT_EFFICIENCY: float = 0.6

#: ``TRADE_EFFICIENCY`` lives in :mod:`draftassist.inseason`; listed here for
#: visibility — it's 0.80.

# FLEX-eligible positions for each slot type.
SLOT_ELIGIBILITY: dict[str, list[str]] = {
    "QB":        ["QB"],
    "RB":        ["RB"],
    "WR":        ["WR"],
    "TE":        ["TE"],
    "K":         ["K"],
    "DEF":       ["DEF"],
    "DL":        ["DL"],
    "LB":        ["LB"],
    "DB":        ["DB"],
    "FLEX":      ["RB", "WR", "TE"],
    "IDP_FLEX":  ["DL", "LB", "DB"],
    "SUPER_FLEX":["QB", "RB", "WR", "TE"],
}

#: Slots ordered from most-restrictive (fewest eligible positions) to least.
#: Greedy filling in this order ensures flex-eligible players fill their direct
#: slot before "stealing" a flex slot from someone with no alternative.
SLOT_FILL_ORDER: list[str] = sorted(
    SLOT_ELIGIBILITY, key=lambda s: len(SLOT_ELIGIBILITY[s])
)


# ---------------------------------------------------------------------------
# Points Over Replacement
# ---------------------------------------------------------------------------

def replacement_rank_for_position(
    pos: str,
    starter_counts: Counter,
    num_teams: int,
    roster_positions: list[str],
) -> int:
    """Compute the replacement-level rank for *pos* in this league.

    The replacement player is the last realistically draftable player at this
    position — the one who sets the floor for POR.  Accounts for direct
    starter slots, fractional FLEX/IDP_FLEX allocations, and bench depth.

    Parameters
    ----------
    pos:
        Canonical position label (e.g. ``"RB"``).
    starter_counts:
        Counter of slot_type → count derived from ``roster_positions``.
    num_teams:
        Number of teams in the league.
    roster_positions:
        Full flat list of roster slot labels including ``"BN"`` bench spots.

    Returns
    -------
    int
        Replacement-level rank (1-based).  Always at least 1.

    Notes
    -----
    **Disclosed assumption:** the ``bench_alloc_weight`` values are the
    author's own estimate of realistic draft behaviour and have not been
    validated against real draft data.  DB was raised from 0.04 to 0.07 after
    a real-draft observation that the lower value suppressed DB POR enough to
    cause a roster finishing with zero DBs.  The roster-completion hard
    constraint in :func:`recommend_picks` is the safety net regardless.
    """
    starters_needed = starter_counts.get(pos, 0) * num_teams

    flex_share = {
        "RB": 0.4,  "WR": 0.4,  "TE": 0.2,
        "DL": 0.34, "LB": 0.34, "DB": 0.34,
    }.get(pos, 0)
    flex_starters     = starter_counts.get("FLEX",     0) * num_teams * flex_share
    idp_flex_starters = starter_counts.get("IDP_FLEX", 0) * num_teams * flex_share

    total_bench_spots = roster_positions.count("BN") * num_teams
    bench_alloc_weight = {
        "RB": 0.32, "WR": 0.32, "TE": 0.10, "QB": 0.08,
        "DL": 0.07, "LB": 0.07, "DB": 0.07, "K": 0.00,
    }.get(pos, 0.03)
    bench_buffer = total_bench_spots * bench_alloc_weight

    return max(1, int(starters_needed + flex_starters + idp_flex_starters + bench_buffer))


def compute_por(
    pool: pd.DataFrame,
    starter_counts: Counter,
    num_teams: int,
    roster_positions: list[str],
) -> pd.DataFrame:
    """Add ``pos_rank``, ``replacement_points``, and ``por`` columns to *pool*.

    POR (Points Over Replacement) = player's ``blended_points`` minus the
    ``blended_points`` of the replacement-level player at their position.
    Zero-floored so below-replacement players do not carry negative values.

    Parameters
    ----------
    pool:
        Player pool DataFrame with at least ``position`` and ``blended_points``.
    starter_counts:
        Counter of slot_type → count derived from ``roster_positions``.
    num_teams:
        Number of teams in the league.
    roster_positions:
        Full flat list of roster slot labels.

    Returns
    -------
    pd.DataFrame
        Copy of *pool* with ``pos_rank``, ``replacement_points``, ``por``
        columns added.
    """
    pool = pool.copy()
    pool["pos_rank"] = (
        pool.groupby("position")["blended_points"]
        .rank(ascending=False, method="first")
    )

    repl_map: dict[str, float] = {}
    for pos, grp in pool.groupby("position"):
        repl_idx = min(
            replacement_rank_for_position(pos, starter_counts, num_teams, roster_positions),
            len(grp),
        )
        if repl_idx < 1:
            repl_idx = len(grp)
        repl_map[pos] = grp.sort_values("pos_rank")["blended_points"].iloc[repl_idx - 1]

    pool["replacement_points"] = pool["position"].map(repl_map)
    pool["por"] = (pool["blended_points"] - pool["replacement_points"]).clip(lower=0)
    return pool


# ---------------------------------------------------------------------------
# Injury risk
# ---------------------------------------------------------------------------

def load_injury_overrides(rankings_dir: Path) -> dict[str, float]:
    """Load manual per-player injury-risk overrides from a CSV file.

    The file at ``<rankings_dir>/injury_risk_overrides.csv`` must have columns
    ``name`` and ``risk`` (a decimal missed-season fraction, e.g. 0.35).

    Parameters
    ----------
    rankings_dir:
        Directory that may contain ``injury_risk_overrides.csv``.

    Returns
    -------
    dict[str, float]
        Mapping of ``match_key`` → missed-fraction override.  Empty dict if
        the file does not exist.
    """
    from draftassist.utils import match_key as _match_key
    fpath = Path(rankings_dir) / "injury_risk_overrides.csv"
    if not fpath.exists():
        return {}
    df = pd.read_csv(fpath)
    df["match_key"] = df["name"].apply(_match_key)
    return dict(zip(df["match_key"], df["risk"]))


def estimate_injury_risk(
    row: pd.Series,
    injury_prob_lookup: dict[tuple[str, str], float],
    injury_overrides: dict[str, float],
) -> float:
    """Estimate the fraction of the season a player is expected to miss.

    Three-layer blend, capped at 0.85:

    1. **Manual override** — if present in *injury_overrides*, use directly.
    2. **Player-specific signal** (Draft Sharks season-long injury probability):
       converted to fraction-of-season basis as
       ``player_prob × avg_injury_length / 16``, blended 70/30 with the
       position baseline.  The 70/30 split is the author's choice, not sourced.
    3. **Position baseline only** — when no Draft Sharks data is available.

    A current-week status bump is added on top of the blended base risk:
    Questionable +0.03, Doubtful +0.10, Out +0.20, IR +0.35, PUP +0.30.

    Parameters
    ----------
    row:
        A single row from the player pool DataFrame.  Must have
        ``match_key``, ``position``, and optionally ``injury_status``.
    injury_prob_lookup:
        Return value of
        :func:`~draftassist.rankings.build_injury_prob_lookup`.
    injury_overrides:
        Return value of :func:`load_injury_overrides`.

    Returns
    -------
    float
        Expected missed-season fraction in [0, 0.85].
    """
    if row["match_key"] in injury_overrides:
        return min(injury_overrides[row["match_key"]], 0.85)

    pos_frac, pos_avg_len = POSITION_INJURY_BASELINE.get(row["position"], (0.12, 3.0))
    player_prob = injury_prob_lookup.get((row["match_key"], row["position"]))

    if player_prob is not None and not pd.isna(player_prob):
        player_frac = player_prob * pos_avg_len / 16
        risk = 0.7 * player_frac + 0.3 * pos_frac
    else:
        risk = pos_frac

    status_bump = {
        "Questionable": 0.03,
        "Doubtful":     0.10,
        "Out":          0.20,
        "IR":           0.35,
        "PUP":          0.30,
    }
    risk += status_bump.get(row.get("injury_status"), 0.0)
    return min(risk, 0.85)


def add_handcuff_bonus(pool: pd.DataFrame) -> pd.DataFrame:
    """Add ``handcuff_bonus`` and ``draft_value`` columns to *pool*.

    For each team × position group, the direct backup's value is bumped by
    the expected points that transfer to them when the starter misses time:
    ``starter.injury_risk × starter.por × BACKUP_REPLACEMENT_EFFICIENCY``.

    ``draft_value = risk_adjusted_por + handcuff_bonus``

    Parameters
    ----------
    pool:
        Player pool DataFrame with ``team``, ``position``,
        ``depth_chart_order``, ``injury_risk``, ``por``,
        and ``risk_adjusted_por`` columns.

    Returns
    -------
    pd.DataFrame
        *pool* (mutated in-place) with ``handcuff_bonus`` and ``draft_value``
        columns added.
    """
    pool["handcuff_bonus"] = 0.0
    for (team, pos), grp in pool.groupby(["team", "position"]):
        grp = grp.sort_values("depth_chart_order", na_position="last")
        if len(grp) < 2:
            continue
        starter = grp.iloc[0]
        for idx in grp.index[1:2]:  # direct backup only
            backup_por_bonus = (
                starter["injury_risk"] * starter["por"] * BACKUP_REPLACEMENT_EFFICIENCY
            )
            pool.loc[idx, "handcuff_bonus"] = backup_por_bonus

    pool["draft_value"] = pool["risk_adjusted_por"] + pool["handcuff_bonus"]
    return pool


# ---------------------------------------------------------------------------
# FLEX-aware roster-slot logic
# ---------------------------------------------------------------------------

def open_slots_for_team(
    position_counts: Counter,
    roster_positions: list[str],
) -> Counter:
    """Return a Counter of unfilled starter slot types for a team.

    Greedily fills each slot using the most-restrictive-first order
    (:data:`SLOT_FILL_ORDER`) so that flex-eligible players fill their direct
    slot before consuming a flex slot that another position might need.

    Parameters
    ----------
    position_counts:
        Counter of position → number of players already drafted by this team.
    roster_positions:
        Full flat list of roster slot labels for the league.

    Returns
    -------
    Counter
        Mapping of slot_type → number of still-open slots, e.g.
        ``Counter({"RB": 1, "IDP_FLEX": 1})``.
    """
    available = Counter(position_counts)
    slot_types = Counter(p for p in roster_positions if p != "BN")
    open_slots: Counter = Counter()

    for slot in SLOT_FILL_ORDER:
        for _ in range(slot_types.get(slot, 0)):
            filled = False
            for pos in SLOT_ELIGIBILITY[slot]:
                if available.get(pos, 0) > 0:
                    available[pos] -= 1
                    filled = True
                    break
            if not filled:
                open_slots[slot] += 1

    return open_slots


def position_is_needed(position: str, open_slots: Counter) -> bool:
    """Return whether *position* can fill any currently-open slot type.

    Parameters
    ----------
    position:
        Canonical position label.
    open_slots:
        Return value of :func:`open_slots_for_team`.

    Returns
    -------
    bool
        ``True`` if *position* is eligible for at least one slot that still
        has openings.
    """
    return any(
        count > 0 and position in SLOT_ELIGIBILITY.get(slot, [slot])
        for slot, count in open_slots.items()
    )


def team_position_counts(
    picks: list[dict],
    players_df: pd.DataFrame,
) -> dict[int, Counter]:
    """Build a per-team position count from the current list of draft picks.

    Parameters
    ----------
    picks:
        Full picks list from :func:`~draftassist.data.drafted_player_ids`.
    players_df:
        Full player DataFrame from :func:`~draftassist.data.build_players_df`.

    Returns
    -------
    dict[int, Counter]
        Mapping of team_key → Counter(position → count).
    """
    pid_to_pos = dict(zip(players_df["player_id"], players_df["position"]))
    counts: dict[int, Counter] = {}
    for p in picks:
        rid = pick_team_key(p)
        pid = p.get("player_id")
        if rid is None or pid is None:
            continue
        pos = pid_to_pos.get(pid)
        if pos is None:
            continue
        counts.setdefault(rid, Counter())[pos] += 1
    return counts


def teams_needing_position(
    position: str,
    team_counts: dict[int, Counter],
    roster_positions: list[str],
    num_teams: int,
    exclude_roster_id: Optional[int] = None,
) -> int:
    """Count how many teams (other than your own) still need *position*.

    Parameters
    ----------
    position:
        Canonical position label.
    team_counts:
        Return value of :func:`team_position_counts`.
    roster_positions:
        Full flat list of roster slot labels for the league.
    num_teams:
        Number of teams in the league.
    exclude_roster_id:
        Your own team key — excluded from the count.

    Returns
    -------
    int
        Number of other teams that have an open slot eligible for *position*.
    """
    needing = 0
    for rid in range(1, num_teams + 1):
        if rid == exclude_roster_id:
            continue
        open_slots = open_slots_for_team(team_counts.get(rid, Counter()), roster_positions)
        if position_is_needed(position, open_slots):
            needing += 1
    return needing


def trade_value_for_player(
    row: pd.Series,
    team_counts: dict[int, Counter],
    roster_positions: list[str],
    num_teams: int,
    my_team_key: Optional[int],
) -> float:
    """Return the trade value of a player as a redundant pick.

    A redundant pick (one your lineup doesn't need) can still be worth taking
    if it's tradeable.  Modelled as ``0.80 × POR`` when **≥ 2** other teams
    still have an unfilled starter need at that position.

    Parameters
    ----------
    row:
        Single row from the player pool DataFrame (needs ``position`` and ``por``).
    team_counts:
        Return value of :func:`team_position_counts`.
    roster_positions:
        Full flat list of roster slot labels.
    num_teams:
        Number of teams in the league.
    my_team_key:
        Your own team identifier (excluded from the "needing" count).

    Returns
    -------
    float
        Trade value in the same units as POR, or 0.0 if fewer than 2 other
        teams need this position.
    """
    # Import here to avoid a circular dependency if inseason ever imports value
    TRADE_EFFICIENCY = 0.80
    needing = teams_needing_position(
        row["position"], team_counts, roster_positions, num_teams,
        exclude_roster_id=my_team_key,
    )
    return TRADE_EFFICIENCY * row["por"] if needing >= 2 else 0.0


# ---------------------------------------------------------------------------
# ADP timing helpers
# ---------------------------------------------------------------------------

def next_pick_number(
    current_pick_count: int,
    slot: Optional[int],
    num_teams: int,
) -> Optional[int]:
    """Find the next pick number belonging to *slot* in a snake draft.

    Parameters
    ----------
    current_pick_count:
        Number of picks that have already been made **before** this search
        (pass ``current_pick_count + 1`` when calling from inside
        :func:`recommend_picks` — see that function's docstring for the
        off-by-one explanation).
    slot:
        Your draft position (1-based).  ``None`` → returns ``None``.
    num_teams:
        Number of teams in the league.

    Returns
    -------
    int or None
        Pick number of your next turn, or ``None`` if *slot* is not set.
    """
    if slot is None:
        return None
    pick = current_pick_count + 1
    while True:
        round_num     = (pick - 1) // num_teams + 1
        pos_in_round  = (pick - 1) % num_teams + 1
        this_slot = pos_in_round if round_num % 2 == 1 else (num_teams - pos_in_round + 1)
        if this_slot == slot:
            return pick
        pick += 1


def survival_probability(
    own_adp: float,
    adp_std: Optional[float],
    next_pick_num: int,
) -> float:
    """Estimate the probability a player is still available at your next pick.

    Uses a normal distribution fit to real cross-site ADP disagreement
    (ESPN / Sleeper / CBS / NFL / RTSports / Fantrax) rather than a hard
    cutoff.  When ``adp_std`` is 0 (unanimous consensus — observed on real
    top-5 picks) the probability collapses to a step function.

    Parameters
    ----------
    own_adp:
        Player's consensus ADP.
    adp_std:
        Standard deviation of ADP across sites.  ``None`` or 0 → hard cutoff.
    next_pick_num:
        Your next pick number (from :func:`next_pick_number`).

    Returns
    -------
    float
        Probability ∈ [0, 1] that the player is still on the board at your
        next turn.
    """
    if adp_std is None or pd.isna(adp_std) or adp_std == 0:
        return 0.0 if own_adp <= next_pick_num else 1.0
    z = (next_pick_num - own_adp) / (adp_std * math.sqrt(2))
    p_gone = 0.5 * (1 + math.erf(z))   # P(real draft position ≤ next_pick_num)
    return 1.0 - p_gone                 # P(still available at your next turn)


def dynamic_replacement_value(
    candidate_row: pd.Series,
    available: pd.DataFrame,
    next_pick_num: Optional[int],
    num_teams: int,
) -> tuple[float, int, bool]:
    """Compute the replacement value if the candidate is passed on this pick.

    Uses real ADP counts to estimate how many players at this position will
    be drafted before your next turn, then looks up the ``draft_value`` of
    whoever sits ``k`` ranks below the candidate in the remaining pool.

    Parameters
    ----------
    candidate_row:
        Single row from the available pool.
    available:
        Current available-player pool DataFrame.
    next_pick_num:
        Your next pick number, or ``None`` if unknown.
    num_teams:
        Number of teams (used for the fallback ``k = num_teams - 1``).

    Returns
    -------
    tuple[float, int, bool]
        ``(replacement_draft_value, k, k_is_real_data)`` where
        *k_is_real_data* is ``False`` whenever the ADP fallback was used.
    """
    pos = candidate_row["position"]
    pos_pool = (
        available[available["position"] == pos]
        .sort_values("draft_value", ascending=False)
        .reset_index(drop=True)
    )
    match = pos_pool.index[pos_pool["player_id"] == candidate_row["player_id"]]
    candidate_rank = match[0] if len(match) else 0

    has_adp_data = pos_pool["adp"].notna().any()
    if next_pick_num is not None and has_adp_data:
        k = int((pos_pool["adp"] <= next_pick_num).sum())
        k_is_real = True
    else:
        # Disclosed fallback: no ADP data for this position (all of DL/LB/DB)
        # or draft slot unknown.  Assumes one full round elapses.  NOT derived
        # from real data — flagged via k_is_real = False in output.
        k = num_teams - 1
        k_is_real = False

    replacement_rank = candidate_rank + k
    if replacement_rank < len(pos_pool):
        replacement_value = pos_pool.loc[replacement_rank, "draft_value"]
    else:
        replacement_value = 0.0

    return replacement_value, k, k_is_real


def timing_value(
    candidate_row: pd.Series,
    available: pd.DataFrame,
    next_pick_num: Optional[int],
    num_teams: int,
) -> tuple[float, Optional[int], bool]:
    """Compute the timing-adjusted value for a player who fills an open slot.

    The baseline is always ``draft_value``; an urgency premium is added scaled
    by the **real** probability he will be gone by your next pick (from actual
    cross-site ADP spread, not a hard cutoff).

    Parameters
    ----------
    candidate_row:
        Single row from the available pool.
    available:
        Current available-player pool DataFrame.
    next_pick_num:
        Your next pick number, or ``None`` if unknown.
    num_teams:
        Number of teams (passed to :func:`dynamic_replacement_value`).

    Returns
    -------
    tuple[float, int | None, bool]
        ``(team_value, k, is_real_data)``.
    """
    own_adp  = candidate_row.get("adp")
    adp_std  = candidate_row.get("adp_std")
    baseline = candidate_row["draft_value"]

    if next_pick_num is None or pd.isna(own_adp):
        # No ADP data to judge urgency — baseline only, no invented premium.
        return baseline, None, False

    survival_prob = survival_probability(own_adp, adp_std, next_pick_num)
    prob_gone = 1.0 - survival_prob

    replacement_value, k, k_is_real = dynamic_replacement_value(
        candidate_row, available, next_pick_num, num_teams
    )
    urgency_premium = prob_gone * (baseline - replacement_value)
    return baseline + urgency_premium, k, k_is_real


def injury_chain_value(
    candidate_row: pd.Series,
    my_players_df: pd.DataFrame,
    pool: pd.DataFrame,
) -> tuple[float, float]:
    """Compute the bench-depth expected value for a player who is surplus at
    his position.

    The chain probability is the **product** of the injury risks of all players
    you already have at this position — only their risks matter; the
    candidate's own quality affects his value *while playing*, not how many
    people are ahead of him on your roster.

    Parameters
    ----------
    candidate_row:
        Single row from the available pool.
    my_players_df:
        Your current roster as a DataFrame (subset of *pool*).
    pool:
        Full player pool DataFrame (needed to look up injury risks by player_id).

    Returns
    -------
    tuple[float, float]
        ``(value, chain_prob)`` where *chain_prob* is the product of all
        upstream injury risks.
    """
    pos = candidate_row["position"]
    my_ids = set(my_players_df["player_id"])
    my_pos_players = pool[(pool["player_id"].isin(my_ids)) & (pool["position"] == pos)]

    chain_prob = 1.0
    for risk in my_pos_players["injury_risk"]:
        chain_prob *= risk

    value = chain_prob * candidate_row["draft_value"] * BACKUP_REPLACEMENT_EFFICIENCY
    return value, chain_prob


# ---------------------------------------------------------------------------
# Recommendation engine
# ---------------------------------------------------------------------------

def bye_conflicts(
    available: pd.DataFrame,
    my_players_df: pd.DataFrame,
    pool: pd.DataFrame,
) -> pd.Series:
    """Return a boolean Series indicating bye-week conflicts with your roster.

    A conflict occurs when a candidate's bye week matches a bye week already
    held by another player of the same position on your team.

    Parameters
    ----------
    available:
        Current available-player pool DataFrame.
    my_players_df:
        Your current roster DataFrame.
    pool:
        Full player pool DataFrame.

    Returns
    -------
    pd.Series[bool]
        Indexed like *available*; ``True`` where a bye conflict exists.
    """
    my_ids = set(my_players_df["player_id"])
    my_byes = (
        pool[pool["player_id"].isin(my_ids)]
        .dropna(subset=["bye"])
        .groupby("position")["bye"]
        .apply(set)
        .to_dict()
    )

    def _conflict(row: pd.Series) -> bool:
        if pd.isna(row["bye"]):
            return False
        return row["bye"] in my_byes.get(row["position"], set())

    return available.apply(_conflict, axis=1)


def team_specific_value(
    candidate_row: pd.Series,
    available: pd.DataFrame,
    my_players_df: pd.DataFrame,
    pool: pd.DataFrame,
    roster_positions: list[str],
    next_pick_num: Optional[int],
    num_teams: int,
) -> tuple[float, str, object, bool]:
    """Route each candidate to the correct value formula based on roster need.

    * **Open slot** → :func:`timing_value` (urgency-adjusted draft value).
    * **Bench depth** → :func:`injury_chain_value` (discounted by injury chain).

    Parameters
    ----------
    candidate_row:
        Single row from the available pool.
    available:
        Current available-player pool DataFrame.
    my_players_df:
        Your current roster DataFrame.
    pool:
        Full player pool DataFrame.
    roster_positions:
        Full flat list of roster slot labels.
    next_pick_num:
        Your next pick number, or ``None`` if unknown.
    num_teams:
        Number of teams in the league.

    Returns
    -------
    tuple[float, str, object, bool]
        ``(value, value_basis, basis_detail, basis_is_real_data)`` where
        *basis_detail* is *k* (timing) or *chain_prob* (bench).
    """
    pos = candidate_row["position"]
    open_slots = open_slots_for_team(
        Counter(my_players_df["position"]), roster_positions
    )
    fills_open_slot = position_is_needed(pos, open_slots)

    if fills_open_slot:
        value, k, is_real = timing_value(candidate_row, available, next_pick_num, num_teams)
        return value, "open slot (timing)", k, is_real
    else:
        value, chain_prob = injury_chain_value(candidate_row, my_players_df, pool)
        return value, "bench depth (injury chain)", round(chain_prob, 4), True


def recommend_picks(
    pool: pd.DataFrame,
    drafted_ids: set[str],
    my_players_df: pd.DataFrame,
    roster_positions: list[str],
    current_pick_count: int,
    picks: list[dict],
    players_df: pd.DataFrame,
    my_draft_slot: Optional[int],
    num_teams: int,
    my_team_key: Optional[int],
    top_n: int = 15,
    explain: bool = False,
    explain_top_n: int = 10,
) -> pd.DataFrame:
    """Return the top-N recommended picks for your next turn.

    Every available player is valued according to **which question actually
    applies to him**:

    * Fills an open roster slot → timing-adjusted value
      (ADP urgency premium, scaled by real probability he'll be gone).
    * Would be bench depth → injury-chain value
      (discounted by the product of upstream injury risks on your roster).
    * Trade component added when bench-depth value has collapsed and ≥ 2 other
      teams need this position.

    A **roster-completion hard constraint** overrides all value scores once
    your remaining picks equal your mandatory open starter slots — every pick
    must fill a gap.

    Parameters
    ----------
    pool:
        Full scored player pool DataFrame (output of
        :func:`add_handcuff_bonus` + ADP merge).
    drafted_ids:
        Set of already-drafted ``player_id`` strings.
    my_players_df:
        Your current roster DataFrame.
    roster_positions:
        Full flat list of roster slot labels for the league.
    current_pick_count:
        Total picks made **before** this turn (used to find your next pick
        number; note the ``+1`` inside this function — do not add it yourself).
    picks:
        Full picks list from :func:`~draftassist.data.drafted_player_ids`.
    players_df:
        Full player DataFrame (passed to :func:`team_position_counts`).
    my_draft_slot:
        Your draft position 1-based, or ``None`` if not yet set.
    num_teams:
        Number of teams in the league.
    my_team_key:
        Your authoritative team identifier used to exclude your own team from
        trade-need counts.
    top_n:
        Number of recommendations to return (default 15).

    Returns
    -------
    pd.DataFrame
        Top-*top_n* rows sorted by ``final_score`` with columns:
        ``name``, ``position``, ``team``, ``draft_value``, ``value_basis``,
        ``basis_detail``, ``basis_is_real_data``, ``team_value``,
        ``trade_component``, ``pick_reason``, ``final_score``, ``adp``,
        ``likely_gone``, ``bye``, ``bye_conflict``.
        When *explain* is ``True``, an ``explanation`` column is appended
        for the top *explain_top_n* rows (remaining rows get ``""``).
    """
    available = pool[~pool["player_id"].isin(drafted_ids)].copy()

    # +1: current_pick_count is picks made BEFORE this one — the unfixed call
    # would return THIS pick, not your next future turn.
    npn = next_pick_number(current_pick_count + 1, my_draft_slot, num_teams)

    results = available.apply(
        lambda r: team_specific_value(
            r, available, my_players_df, pool, roster_positions, npn, num_teams
        ),
        axis=1,
    )
    available["team_value"]         = [t[0] for t in results]
    available["value_basis"]        = [t[1] for t in results]
    available["basis_detail"]       = [t[2] for t in results]
    available["basis_is_real_data"] = [t[3] for t in results]

    team_counts = team_position_counts(picks, players_df)
    available["trade_value"] = available.apply(
        lambda r: trade_value_for_player(r, team_counts, roster_positions, num_teams, my_team_key),
        axis=1,
    )

    is_redundant = (
        (available["value_basis"] == "bench depth (injury chain)")
        & (available["team_value"] < 0.3 * available["draft_value"])
    )
    available["trade_component"] = np.where(is_redundant, available["trade_value"], 0.0)
    available["final_score"] = available["team_value"] + available["trade_component"]

    available["pick_reason"] = np.select(
        [
            (available["trade_component"] > 0)
            & (available["trade_component"] >= available["team_value"]),
            (available["trade_component"] > 0)
            & (available["trade_component"] < available["team_value"]),
        ],
        ["trade value (whole)", "trade value (part)"],
        default=available["value_basis"],
    )

    available["bye_conflict"] = bye_conflicts(available, my_players_df, pool)
    available["likely_gone"]  = (
        available["adp"] <= npn if npn is not None else np.nan
    )

    # --- Roster-completion hard constraint -----------------------------------
    my_open_slots  = open_slots_for_team(Counter(my_players_df["position"]), roster_positions)
    mandatory_open = sum(my_open_slots.values())
    picks_left     = len(roster_positions) - len(my_players_df)

    if picks_left <= mandatory_open:
        eligible_positions = {
            pos for pos in available["position"].unique()
            if position_is_needed(pos, my_open_slots)
        }
        forced = available[available["position"].isin(eligible_positions)].copy()
        print(
            f"⚠️  ROSTER COMPLETION MODE: {picks_left} picks left, "
            f"{mandatory_open} mandatory slot(s) still open "
            f"({dict(my_open_slots)}). Recommendations restricted to "
            "positions that can fill them."
        )
        if forced.empty:
            print(
                "   WARNING: no available players at any still-needed position "
                "— check your rankings coverage."
            )
        else:
            available = forced

    _out_cols = [
        "name_rank", "position", "team", "draft_value",
        "value_basis", "basis_detail", "basis_is_real_data",
        "team_value", "trade_component", "pick_reason",
        "final_score", "adp", "likely_gone", "bye", "bye_conflict",
    ]
    top = available.sort_values("final_score", ascending=False).head(top_n).copy()

    if explain:
        from draftassist.explain import explain_pick  # lazy — keeps watsonx optional
        roster_needs = [
            slot for slot, cnt in my_open_slots.items() for _ in range(cnt)
        ]
        # Add survival_prob so the fact sheet can include it
        adp_std_col = "adp_std" if "adp_std" in top.columns else None
        if npn is not None:
            top["survival_prob"] = top.apply(
                lambda r: survival_probability(
                    r.get("adp"),
                    r.get(adp_std_col) if adp_std_col else None,
                    npn,
                ) if pd.notna(r.get("adp", float("nan"))) else None,
                axis=1,
            )
        available_sorted = available.sort_values("final_score", ascending=False).reset_index(drop=True)
        texts: list[str] = []
        for i, (_, row) in enumerate(top.head(explain_top_n).iterrows()):
            alternatives = available_sorted.iloc[i + 1 : i + 4]
            texts.append(explain_pick(row, alternatives, roster_needs)["text"])
        top["explanation"] = texts + [""] * (len(top) - len(texts))
        _out_cols = _out_cols + ["explanation"]

    return top[_out_cols].rename(columns={"name_rank": "name"})
