"""
draftassist.data
~~~~~~~~~~~~~~~~
Sleeper API access, player-database loading, and live draft-state helpers.
All network calls go through the Sleeper REST API; the player database is
cached to disk to respect Sleeper's "at most once per day" guidance.

Imports :mod:`draftassist.utils` for string normalisation and
:func:`~draftassist.utils.pick_team_key`; no other internal draftassist imports.
"""
from __future__ import annotations

import json
from pathlib import Path
from typing import Any, Optional

import pandas as pd

from draftassist.utils import normalize_team, pick_team_key

SLEEPER_BASE: str = "https://api.sleeper.app/v1"
"""Root URL for all Sleeper API endpoints."""


# ---------------------------------------------------------------------------
# One-time user-id lookup
# ---------------------------------------------------------------------------

def get_user_id(username: str) -> str:
    """Look up and print the Sleeper ``user_id`` for *username*.

    Run this once to find your numeric user ID, then paste it into
    ``MY_USER_ID`` in the notebook config cell.

    Parameters
    ----------
    username:
        Your Sleeper username (the display name shown in the app).

    Returns
    -------
    str
        The numeric user ID string.
    """
    import requests
    r = requests.get(f"{SLEEPER_BASE}/user/{username}")
    r.raise_for_status()
    data = r.json()
    print(f"username: {data['username']}")
    print(f"user_id:  {data['user_id']}")
    return data["user_id"]


# ---------------------------------------------------------------------------
# League and draft settings
# ---------------------------------------------------------------------------

def get_league(league_id: str) -> dict[str, Any]:
    """Fetch league metadata from Sleeper, including scoring settings and
    roster position requirements.

    Parameters
    ----------
    league_id:
        Sleeper league ID string.

    Returns
    -------
    dict
        Raw league JSON with keys ``scoring_settings``, ``roster_positions``,
        ``total_rosters``, ``name``, etc.
    """
    import requests
    r = requests.get(f"{SLEEPER_BASE}/league/{league_id}")
    r.raise_for_status()
    return r.json()


def get_draft_info(draft_id: str) -> dict[str, Any]:
    """Fetch draft metadata from Sleeper.

    Parameters
    ----------
    draft_id:
        Sleeper draft ID string.

    Returns
    -------
    dict
        Raw draft JSON with keys ``status``, ``type``, ``settings``,
        ``league_id``, ``draft_order``, ``slot_to_roster_id``, etc.
    """
    import requests
    r = requests.get(f"{SLEEPER_BASE}/draft/{draft_id}")
    r.raise_for_status()
    return r.json()


def roster_positions_from_draft_settings(settings: dict[str, Any]) -> list[str]:
    """Reconstruct a ``roster_positions`` list from a draft's own settings dict.

    Standalone mock draftboards have ``league_id: null`` so there is no
    ``/league/<id>`` endpoint to call.  Their draft object still carries slot
    counts and team count, so this function rebuilds an equivalent list from
    those fields.

    Parameters
    ----------
    settings:
        The ``"settings"`` sub-dict of a Sleeper draft object.

    Returns
    -------
    list[str]
        A flat list of position slot labels (e.g.
        ``["QB", "RB", "RB", "WR", "WR", "FLEX", "BN", "BN", ...]``).
    """
    slot_map = {
        "slots_qb":        "QB",
        "slots_rb":        "RB",
        "slots_wr":        "WR",
        "slots_te":        "TE",
        "slots_flex":      "FLEX",
        "slots_k":         "K",
        "slots_def":       "DEF",
        "slots_dl":        "DL",
        "slots_lb":        "LB",
        "slots_db":        "DB",
        "slots_idp_flex":  "IDP_FLEX",
        "slots_super_flex":"SUPER_FLEX",
    }
    positions: list[str] = []
    for key, label in slot_map.items():
        positions += [label] * settings.get(key, 0)
    bench = max(settings.get("rounds", len(positions)) - len(positions), 0)
    return positions + ["BN"] * bench


# ---------------------------------------------------------------------------
# Player database
# ---------------------------------------------------------------------------

def get_all_players(
    force_refresh: bool = False,
    cache_dir: Path = Path("sleeper_cache"),
) -> dict[str, Any]:
    """Return the full Sleeper NFL player database, using a local cache.

    Sleeper explicitly asks that this endpoint not be called more than once
    per day.  The response is cached as ``<cache_dir>/players_nfl.json`` and
    reused on subsequent calls unless *force_refresh* is ``True``.

    Parameters
    ----------
    force_refresh:
        When ``True``, always fetch from the API and overwrite the cache.
    cache_dir:
        Directory in which to store the ``players_nfl.json`` cache file.
        Created automatically if it does not exist.

    Returns
    -------
    dict
        Mapping of ``player_id`` → player attribute dict.
    """
    import requests
    cache_dir = Path(cache_dir)
    cache_dir.mkdir(exist_ok=True)
    players_cache = cache_dir / "players_nfl.json"

    if players_cache.exists() and not force_refresh:
        with open(players_cache) as f:
            return json.load(f)

    r = requests.get(f"{SLEEPER_BASE}/players/nfl")
    r.raise_for_status()
    data = r.json()
    with open(players_cache, "w") as f:
        json.dump(data, f)
    return data


def build_players_df(all_players_raw: dict[str, Any]) -> pd.DataFrame:
    """Convert the raw Sleeper player dict into a tidy DataFrame.

    Filters out entries with no position (special-teams units, coaching
    staff, etc.) and normalises team codes via :func:`~draftassist.utils.normalize_team`.

    Parameters
    ----------
    all_players_raw:
        Return value of :func:`get_all_players`.

    Returns
    -------
    pd.DataFrame
        Columns: ``player_id``, ``name``, ``position``, ``team``, ``age``,
        ``years_exp``, ``injury_status``, ``injury_body_part``,
        ``depth_chart_order``, ``depth_chart_position``.
    """
    rows = []
    for pid, p in all_players_raw.items():
        if not p.get("position"):
            continue
        rows.append({
            "player_id":            pid,
            "name":                 f"{p.get('first_name', '')} {p.get('last_name', '')}".strip(),
            "position":             p.get("position"),
            "team":                 p.get("team"),
            "age":                  p.get("age"),
            "years_exp":            p.get("years_exp"),
            "injury_status":        p.get("injury_status"),
            "injury_body_part":     p.get("injury_body_part"),
            "depth_chart_order":    p.get("depth_chart_order"),
            "depth_chart_position": p.get("depth_chart_position"),
        })

    df = pd.DataFrame(rows)
    df["team"] = normalize_team(df["team"])
    return df


# ---------------------------------------------------------------------------
# Live draft tracking
# ---------------------------------------------------------------------------

def get_draft_picks(draft_id: str) -> list[dict[str, Any]]:
    """Return all picks made so far in a draft.

    Parameters
    ----------
    draft_id:
        Sleeper draft ID string.

    Returns
    -------
    list[dict]
        List of pick dicts, each containing at minimum ``player_id``,
        ``roster_id``, ``draft_slot``, and ``pick_no``.
    """
    import requests
    r = requests.get(f"{SLEEPER_BASE}/draft/{draft_id}/picks")
    r.raise_for_status()
    return r.json()

def drafted_player_ids(draft_id: str) -> tuple[set[str], list[dict[str, Any]]]:
    """Return the set of already-drafted player IDs and the full picks list.

    Parameters
    ----------
    draft_id:
        Sleeper draft ID string.

    Returns
    -------
    tuple[set[str], list[dict]]
        ``(drafted_ids, picks)`` where *drafted_ids* is a set of
        ``player_id`` strings and *picks* is the raw list from Sleeper.
    """
    picks = get_draft_picks(draft_id)
    return {p["player_id"] for p in picks if p.get("player_id")}, picks


def my_roster_so_far(
    picks: list[dict[str, Any]],
    my_user_id: str,
    players_df: pd.DataFrame,
    my_team_key: Optional[int],
) -> pd.DataFrame:
    """Return the subset of *players_df* that you have drafted so far.

    Uses *my_team_key* (``roster_id`` for real leagues, ``draft_slot`` for
    standalone mocks) as the primary match.  Falls back to ``picked_by`` ==
    *my_user_id* only if *my_team_key* is ``None``.

    Parameters
    ----------
    picks:
        Full picks list from :func:`drafted_player_ids`.
    my_user_id:
        Your Sleeper user ID string.
    players_df:
        Full player DataFrame from :func:`build_players_df`.
    my_team_key:
        Your authoritative team identifier (``roster_id`` or ``draft_slot``).

    Returns
    -------
    pd.DataFrame
        Rows of *players_df* corresponding to your drafted players.
    """
    if my_team_key is not None:
        mine = [p for p in picks if pick_team_key(p) == my_team_key]
    else:
        mine = [p for p in picks if p.get("picked_by") == my_user_id]
    ids = [p["player_id"] for p in mine if p.get("player_id")]
    return players_df[players_df["player_id"].isin(ids)]


# ---------------------------------------------------------------------------
# League rosters
# ---------------------------------------------------------------------------

def get_rosters(league_id: str) -> list[dict[str, Any]]:
    """Fetch all team rosters for a league.

    Parameters
    ----------
    league_id:
        Sleeper league ID string.

    Returns
    -------
    list[dict]
        List of roster dicts, each with ``roster_id``, ``owner_id``,
        ``players``, etc.
    """
    import requests
    r = requests.get(f"{SLEEPER_BASE}/league/{league_id}/rosters")
    r.raise_for_status()
    return r.json()


# ---------------------------------------------------------------------------
# In-season helpers
# ---------------------------------------------------------------------------

def get_nfl_state() -> dict[str, Any]:
    """Fetch the current NFL season state from Sleeper.

    Returns
    -------
    dict
        Contains ``week``, ``season_type`` (``"pre"``, ``"regular"``,
        ``"post"``), ``season``, etc.
    """
    import requests
    r = requests.get(f"{SLEEPER_BASE}/state/nfl")
    r.raise_for_status()
    return r.json()


def get_league_users(league_id: str) -> list[dict[str, Any]]:
    """Fetch all users in a league.

    Parameters
    ----------
    league_id:
        Sleeper league ID string.

    Returns
    -------
    list[dict]
        List of user dicts with ``user_id``, ``display_name``, etc.
    """
    import requests
    r = requests.get(f"{SLEEPER_BASE}/league/{league_id}/users")
    r.raise_for_status()
    return r.json()


def get_trending(
    add_or_drop: str = "add",
    lookback_hours: int = 24,
    limit: int = 50,
) -> dict[str, int]:
    """Fetch the most-trending players on Sleeper by add or drop count.

    Parameters
    ----------
    add_or_drop:
        ``"add"`` for trending adds, ``"drop"`` for trending drops.
    lookback_hours:
        How many hours back to aggregate (default 24).
    limit:
        Maximum number of players to return (default 50).

    Returns
    -------
    dict[str, int]
        Mapping of ``player_id`` → add/drop count over the lookback window.
    """
    import requests
    r = requests.get(
        f"{SLEEPER_BASE}/players/nfl/trending/{add_or_drop}",
        params={"lookback_hours": lookback_hours, "limit": limit},
    )
    r.raise_for_status()
    return {t["player_id"]: t["count"] for t in r.json()}
