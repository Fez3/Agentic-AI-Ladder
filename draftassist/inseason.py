"""
draftassist.inseason
~~~~~~~~~~~~~~~~~~~~
In-season tools: waiver-wire recommendations and trade suggestions.

Reuses the same POR / need / opportunity-cost machinery from the draft but
applied to full league rosters rather than an in-progress draft board.

Requires a real Sleeper league (``league_id`` must be non-null).  Standalone
mock draftboards have no persistent rosters once the draft ends.

Imports :func:`~draftassist.value.open_slots_for_team`,
:func:`~draftassist.value.position_is_needed`, and
:func:`~draftassist.value.injury_chain_value` from :mod:`draftassist.value`.
No imports from :mod:`draftassist.data` or :mod:`draftassist.rankings`.
"""
from __future__ import annotations

from collections import Counter
from typing import Any, Optional

import numpy as np
import pandas as pd

from draftassist.value import (
    injury_chain_value,
    open_slots_for_team,
    position_is_needed,
)

#: A traded player returns approximately this fraction of his standalone POR
#: as value in return.  Author assumption — not sourced from published data.
TRADE_EFFICIENCY: float = 0.80


# ---------------------------------------------------------------------------
# Roster helpers
# ---------------------------------------------------------------------------

def roster_player_ids(
    roster_id: int,
    rosters: list[dict[str, Any]],
) -> set[str]:
    """Return the set of player IDs on a given roster.

    Parameters
    ----------
    roster_id:
        Sleeper roster ID.
    rosters:
        Full list of roster dicts from
        :func:`~draftassist.data.get_rosters`.

    Returns
    -------
    set[str]
        ``player_id`` strings for all players currently on this roster.
        Empty set if *roster_id* is not found.
    """
    r = next((r for r in rosters if r["roster_id"] == roster_id), None)
    return set(r.get("players") or []) if r else set()


def owned_player_ids(rosters: list[dict[str, Any]]) -> set[str]:
    """Return the set of all player IDs that are owned by any team.

    Parameters
    ----------
    rosters:
        Full list of roster dicts from
        :func:`~draftassist.data.get_rosters`.

    Returns
    -------
    set[str]
        Union of all ``players`` lists across every roster.
    """
    owned: set[str] = set()
    for r in rosters:
        owned |= set(r.get("players") or [])
    return owned


def full_roster_position_counts(
    rosters: list[dict[str, Any]],
    players_df: pd.DataFrame,
) -> dict[int, Counter]:
    """Build a per-team position count from full in-season rosters.

    Parameters
    ----------
    rosters:
        Full list of roster dicts from
        :func:`~draftassist.data.get_rosters`.
    players_df:
        Full player DataFrame from
        :func:`~draftassist.data.build_players_df`.

    Returns
    -------
    dict[int, Counter]
        Mapping of ``roster_id`` → Counter(position → count).
    """
    pid_to_pos = dict(zip(players_df["player_id"], players_df["position"]))
    counts: dict[int, Counter] = {}
    for r in rosters:
        c: Counter = Counter()
        for pid in (r.get("players") or []):
            pos = pid_to_pos.get(pid)
            if pos:
                c[pos] += 1
        counts[r["roster_id"]] = c
    return counts


def team_label(
    roster_id: int,
    roster_owner_map: dict[int, str],
    display_name_by_owner: dict[str, str],
) -> str:
    """Return a human-readable team label for display in trade suggestions.

    Parameters
    ----------
    roster_id:
        Sleeper roster ID.
    roster_owner_map:
        Mapping of ``roster_id`` → ``owner_id`` (built from rosters).
    display_name_by_owner:
        Mapping of ``owner_id`` → display name (built from league users).

    Returns
    -------
    str
        Display name of the team owner, or ``"Roster <id>"`` if not found.
    """
    return display_name_by_owner.get(
        roster_owner_map.get(roster_id), f"Roster {roster_id}"
    )


# ---------------------------------------------------------------------------
# Waiver recommendations
# ---------------------------------------------------------------------------

def recommend_waivers(
    pool: pd.DataFrame,
    rosters: list[dict[str, Any]],
    roster_positions: list[str],
    my_current_ids: set[str],
    players_df: pd.DataFrame,
    trending_add_counts: dict[str, int],
    top_n: int = 20,
) -> pd.DataFrame:
    """Rank unowned players by in-season add value.

    Uses the same value framework as the draft:

    * **Open slot** → standalone ``draft_value`` (no ADP timing premium —
      there is no draft pick sequence on the waiver wire).
    * **Bench depth** → injury-chain value (product of upstream injury risks
      times candidate value times 0.60).

    ``trending_adds_24h`` is shown as a contextual signal only and is **not**
    folded into ``final_score`` — there is no validated conversion method.

    Parameters
    ----------
    pool:
        Full scored player pool DataFrame.
    rosters:
        Full list of roster dicts from
        :func:`~draftassist.data.get_rosters`.
    roster_positions:
        Full flat list of roster slot labels for the league.
    my_current_ids:
        Set of ``player_id`` strings currently on your roster.
    players_df:
        Full player DataFrame (used to build your roster DataFrame for
        injury-chain calculations).
    trending_add_counts:
        Return value of :func:`~draftassist.data.get_trending`.
    top_n:
        Number of recommendations to return (default 20).

    Returns
    -------
    pd.DataFrame
        Top-*top_n* rows sorted by ``final_score`` with columns:
        ``name``, ``position``, ``team``, ``draft_value``, ``value_basis``,
        ``team_value``, ``final_score``, ``trending_adds_24h``, ``bye``.
    """
    owned = owned_player_ids(rosters)
    available = pool[~pool["player_id"].isin(owned)].copy()
    my_players_df = players_df[players_df["player_id"].isin(my_current_ids)]

    def _waiver_value(row: pd.Series) -> tuple[float, str]:
        pos = row["position"]
        open_slots = open_slots_for_team(
            Counter(my_players_df["position"]), roster_positions
        )
        if position_is_needed(pos, open_slots):
            return row["draft_value"], "open slot"
        value, _ = injury_chain_value(row, my_players_df, pool)
        return value, "bench depth (injury chain)"

    results = available.apply(_waiver_value, axis=1)
    available["team_value"]  = [t[0] for t in results]
    available["value_basis"] = [t[1] for t in results]
    available["trending_adds_24h"] = (
        available["player_id"].map(trending_add_counts).fillna(0).astype(int)
    )
    available["final_score"] = available["team_value"]

    return (
        available.sort_values("final_score", ascending=False)
        .head(top_n)[
            [
                "name_rank", "position", "team", "draft_value",
                "value_basis", "team_value", "final_score",
                "trending_adds_24h", "bye",
            ]
        ]
        .rename(columns={"name_rank": "name"})
    )


# ---------------------------------------------------------------------------
# Trade suggestions
# ---------------------------------------------------------------------------

def team_needs_and_surplus(
    roster_id: int,
    rosters: list[dict[str, Any]],
    pool: pd.DataFrame,
    roster_positions: list[str],
    starter_counts: Counter,
) -> tuple[list[str], list[str]]:
    """Identify a team's positional needs and surplus for trade matching.

    * **Need**: fewer rostered players than direct starter slots (exposed), or
      starters' mean ``draft_value`` below the league median (weak).
    * **Surplus**: 2+ bench players with positive ``draft_value`` beyond what
      direct slots require.

    Parameters
    ----------
    roster_id:
        Sleeper roster ID of the team to analyse.
    rosters:
        Full list of roster dicts from
        :func:`~draftassist.data.get_rosters`.
    pool:
        Full scored player pool DataFrame.
    roster_positions:
        Full flat list of roster slot labels for the league.
    starter_counts:
        Counter of slot_type → count derived from ``roster_positions``.

    Returns
    -------
    tuple[list[str], list[str]]
        ``(needs, surplus)`` where each is a list of canonical position labels.
    """
    ids = roster_player_ids(roster_id, rosters)
    team_pool = pool[pool["player_id"].isin(ids)]
    league_median_value = pool.groupby("position")["draft_value"].median()

    needs:   list[str] = []
    surplus: list[str] = []

    direct_only_positions = ["QB", "RB", "WR", "TE", "K", "DEF", "DL", "LB", "DB"]
    for pos in direct_only_positions:
        vals = sorted(
            team_pool.loc[team_pool["position"] == pos, "draft_value"].tolist(),
            reverse=True,
        )
        direct_slots = starter_counts.get(pos, 0)
        starters, bench = vals[:direct_slots], vals[direct_slots:]

        exposed = len(vals) < direct_slots
        weak    = bool(starters) and np.mean(starters) < league_median_value.get(pos, 0)
        if exposed or weak:
            needs.append(pos)

        good_bench = [v for v in bench if v > 0]
        if len(good_bench) >= 2:
            surplus.append(pos)

    return needs, surplus


def best_at_position(
    player_ids: set[str],
    position: str,
    pool: pd.DataFrame,
    n: int = 1,
) -> pd.DataFrame:
    """Return the top-*n* players at *position* from a given set of player IDs.

    Parameters
    ----------
    player_ids:
        Set of ``player_id`` strings to search within (e.g. a team's roster).
    position:
        Canonical position label.
    pool:
        Full scored player pool DataFrame.
    n:
        Number of top players to return (default 1).

    Returns
    -------
    pd.DataFrame
        Up to *n* rows from *pool* sorted descending by ``draft_value``.
    """
    sub = pool[
        (pool["player_id"].isin(player_ids)) & (pool["position"] == position)
    ]
    return sub.sort_values("draft_value", ascending=False).head(n)


def suggest_trades(
    my_roster_id: int,
    rosters: list[dict[str, Any]],
    pool: pd.DataFrame,
    roster_positions: list[str],
    starter_counts: Counter,
    roster_owner_map: Optional[dict[int, str]] = None,
    display_name_by_owner: Optional[dict[str, str]] = None,
) -> pd.DataFrame:
    """Find mutually beneficial trade partners and propose specific swaps.

    A trade is proposed when your surplus overlaps another team's need **and**
    their surplus overlaps your need.  Each side's value is
    ``draft_value × TRADE_EFFICIENCY`` (0.80).  Results are sorted by
    absolute value difference (fairest trades first).

    This is a **starting point for outreach**, not a fully optimised package.
    It picks each side's single best matching player per position.

    Parameters
    ----------
    my_roster_id:
        Your Sleeper roster ID.
    rosters:
        Full list of roster dicts.
    pool:
        Full scored player pool DataFrame.
    roster_positions:
        Full flat list of roster slot labels.
    starter_counts:
        Counter of slot_type → count.
    roster_owner_map:
        Optional mapping of ``roster_id`` → ``owner_id``.  Used for display
        labels; falls back to ``"Roster <id>"`` if not provided.
    display_name_by_owner:
        Optional mapping of ``owner_id`` → display name.

    Returns
    -------
    pd.DataFrame
        Proposed trades with columns:
        ``other_team``, ``you_give``, ``give_position``, ``give_value``,
        ``you_get``, ``get_position``, ``get_value``, ``value_diff``.
        Empty DataFrame if no mutual win-wins are found.
    """
    roster_owner_map       = roster_owner_map or {}
    display_name_by_owner  = display_name_by_owner or {}

    my_ids = roster_player_ids(my_roster_id, rosters)
    my_needs, my_surplus = team_needs_and_surplus(
        my_roster_id, rosters, pool, roster_positions, starter_counts
    )

    results = []
    for r in rosters:
        rid = r["roster_id"]
        if rid == my_roster_id:
            continue
        their_ids = roster_player_ids(rid, rosters)
        their_needs, their_surplus = team_needs_and_surplus(
            rid, rosters, pool, roster_positions, starter_counts
        )

        give_positions = sorted(set(my_surplus) & set(their_needs))
        get_positions  = sorted(set(their_surplus) & set(my_needs))
        if not (give_positions and get_positions):
            continue

        # Evaluate every (give_pos, get_pos) pair and pick the highest-value
        # combination.  Sort key: give_value desc, get_value desc, give_pos
        # name asc (deterministic tie-breaker).
        best_pair = None
        for gv_pos in give_positions:
            gv_player = best_at_position(my_ids, gv_pos, pool)
            if gv_player.empty:
                continue
            gv_val = gv_player["draft_value"].iloc[0] * TRADE_EFFICIENCY
            for gt_pos in get_positions:
                gt_player = best_at_position(their_ids, gt_pos, pool)
                if gt_player.empty:
                    continue
                gt_val = gt_player["draft_value"].iloc[0] * TRADE_EFFICIENCY
                if (best_pair is None
                        or gv_val > best_pair[0]
                        or (gv_val == best_pair[0] and gt_val > best_pair[1])
                        or (gv_val == best_pair[0] and gt_val == best_pair[1]
                            and gv_pos < best_pair[2])):
                    best_pair = (gv_val, gt_val, gv_pos, gt_pos, gv_player, gt_player)

        if best_pair is None:
            continue

        _, _, give_pos, get_pos, give_player, get_player = best_pair
        give_val = give_player["draft_value"].iloc[0] * TRADE_EFFICIENCY
        get_val  = get_player["draft_value"].iloc[0]  * TRADE_EFFICIENCY

        label = team_label(rid, roster_owner_map, display_name_by_owner)
        results.append({
            "other_team":    label,
            "you_give":      give_player["name_rank"].iloc[0],
            "give_position": give_pos,
            "give_value":    round(give_val, 1),
            "you_get":       get_player["name_rank"].iloc[0],
            "get_position":  get_pos,
            "get_value":     round(get_val, 1),
            "value_diff":    round(give_val - get_val, 1),
        })

    if results:
        return pd.DataFrame(results).sort_values("value_diff", key=abs)
    return pd.DataFrame(columns=[
        "other_team", "you_give", "give_position", "give_value",
        "you_get", "get_position", "get_value", "value_diff",
    ])
