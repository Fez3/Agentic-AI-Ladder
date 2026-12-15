"""
draftassist.rankings
~~~~~~~~~~~~~~~~~~~~
Ranking-CSV ingestion, points-curve interpolation, multi-source blending,
ADP loading, and derived-lookup construction (injury probabilities, bye weeks).

Imports :mod:`draftassist.utils` for string normalisation; no other internal
draftassist imports.
"""
from __future__ import annotations

from pathlib import Path
from typing import Optional

import numpy as np
import pandas as pd

from draftassist.utils import clean_position, match_key, normalize_team

# ---------------------------------------------------------------------------
# Column-name aliases accepted from third-party ranking CSVs.
# The first matching alias for each logical field wins.
# ---------------------------------------------------------------------------
COLUMN_ALIASES: dict[str, list[str]] = {
    "name":       ["player", "player name", "name"],
    "rank":       ["rk", "rank"],
    "position":   ["pos", "position"],
    "team":       ["team", "tm"],
    "points":     ["pts", "fpts", "projected points", "points", "proj pts", "pts (projections)"],
    "injury_prob":["injury_prob"],
    "bye":        ["bye"],
}

# IDP positions handled separately from offensive positions throughout the pipeline.
IDP_POSITIONS: frozenset[str] = frozenset({"DL", "LB", "DB"})


# ---------------------------------------------------------------------------
# Column detection
# ---------------------------------------------------------------------------

def find_column(columns: list[str], candidates: list[str]) -> Optional[str]:
    """Return the first element of *candidates* that appears in *columns*.

    Parameters
    ----------
    columns:
        Column names present in a loaded DataFrame (already lower-cased).
    candidates:
        Ordered list of accepted column-name variants for a logical field.

    Returns
    -------
    str or None
        Matching column name, or ``None`` if none of *candidates* is present.
    """
    for c in candidates:
        if c in columns:
            return c
    return None


# ---------------------------------------------------------------------------
# Individual CSV loader
# ---------------------------------------------------------------------------

def load_ranking_csv(path: Path) -> pd.DataFrame:
    """Load a single third-party ranking CSV into a normalised DataFrame.

    Auto-detects column names using :data:`COLUMN_ALIASES`.  Strips trailing
    digits from position labels (``"RB1"`` → ``"RB"``), normalises team codes,
    and parses Draft Sharks' ``injury_prob`` percentages to floats.

    Parameters
    ----------
    path:
        Absolute or relative path to the ranking CSV file.

    Returns
    -------
    pd.DataFrame
        Columns: ``name``, ``rank``, ``position``, ``points``,
        ``injury_prob``, ``bye``, ``team`` (optional), ``match_key``.
        Rows with null *rank* or empty *position* are dropped.

    Raises
    ------
    ValueError
        If the file is missing any of the three required columns
        (name, rank, position).
    """
    df = pd.read_csv(path)
    df.columns = [c.strip().lower().replace('"', "") for c in df.columns]

    name_col    = find_column(df.columns, COLUMN_ALIASES["name"])
    rank_col    = find_column(df.columns, COLUMN_ALIASES["rank"])
    pos_col     = find_column(df.columns, COLUMN_ALIASES["position"])
    team_col    = find_column(df.columns, COLUMN_ALIASES["team"])
    points_col  = find_column(df.columns, COLUMN_ALIASES["points"])
    injury_col  = find_column(df.columns, COLUMN_ALIASES["injury_prob"])
    bye_col     = find_column(df.columns, COLUMN_ALIASES["bye"])

    if not (name_col and rank_col and pos_col):
        raise ValueError(
            f"{Path(path).name}: couldn't find name/rank/position columns. "
            f"Found: {list(df.columns)}"
        )

    out = pd.DataFrame({
        "name":     df[name_col].astype(str).str.strip(),
        "rank":     pd.to_numeric(df[rank_col], errors="coerce"),
        "position": df[pos_col].apply(clean_position),
    })

    out["points"] = (
        pd.to_numeric(df[points_col], errors="coerce") if points_col else np.nan
    )

    if injury_col:
        # Draft Sharks format: "58%" → 0.58
        out["injury_prob"] = (
            df[injury_col]
            .astype(str)
            .str.rstrip("%")
            .pipe(pd.to_numeric, errors="coerce")
            / 100
        )
    else:
        out["injury_prob"] = np.nan

    out["bye"] = (
        pd.to_numeric(df[bye_col], errors="coerce") if bye_col else np.nan
    )

    if team_col:
        out["team"] = normalize_team(df[team_col])

    out = out.dropna(subset=["rank"])
    out = out[out["position"] != ""]
    out["match_key"] = out["name"].apply(match_key)
    return out


# ---------------------------------------------------------------------------
# Points-curve interpolation
# ---------------------------------------------------------------------------

def implied_points(rank: float, position: str, points_curves: dict[str, np.ndarray]) -> float:
    """Interpolate projected points for a rank-only source entry.

    Maps *rank* onto the points curve from the first loaded source that has
    real point projections for *position*.  Uses flat extrapolation past the
    ends of the curve (``np.interp`` default).

    Parameters
    ----------
    rank:
        Positional rank from the rank-only source (1 = best).
    position:
        Canonical position label (e.g. ``"RB"``).
    points_curves:
        Dict mapping position → sorted points array, as built by
        :func:`load_all_sources`.

    Returns
    -------
    float
        Interpolated projected points, or ``np.nan`` if no curve exists for
        *position*.
    """
    curve = points_curves.get(position)
    if curve is None or len(curve) == 0:
        return np.nan
    xp = np.arange(1, len(curve) + 1)
    return float(np.interp(rank, xp, curve))


def proxy_points(rank: float, max_rank: float) -> float:
    """Return a 0–100 descending proxy score for positions with no real
    point projections in any loaded source.

    Used only for DL/LB/DB when no IDP points source is available.
    **Not comparable in magnitude to real projected points** — players on
    this scale will still rank sensibly relative to each other within the
    position but their POR values will not be on the same scale as offense.

    Parameters
    ----------
    rank:
        Positional rank (1 = best).
    max_rank:
        Highest rank in this source/position group (determines the scale).

    Returns
    -------
    float
        A score in [0, 100].
    """
    if max_rank <= 1:
        return 100.0
    return 100.0 * (1 - (rank - 1) / (max_rank - 1))


# ---------------------------------------------------------------------------
# Multi-source loading pipeline
# ---------------------------------------------------------------------------

def load_all_sources(
    sources: dict[str, float],
    rankings_dir: Path,
) -> tuple[dict[str, tuple[pd.DataFrame, float]], dict[str, np.ndarray], bool]:
    """Load every ranking CSV listed in *sources*, fill missing point
    projections, and build reference data for downstream steps.

    For each loaded source, any rows with no ``points`` value are filled by
    either (a) interpolating onto the points curve of the first source that
    has real points for that position, or (b) falling back to a 0–100 proxy
    scale when no source has real points for the position at all.

    Parameters
    ----------
    sources:
        Dict mapping CSV filename (relative to *rankings_dir*) to blend
        weight, e.g. ``{"FantasyPros_2026_...csv": 0.40, ...}``.
    rankings_dir:
        Directory that contains the ranking CSV files.

    Returns
    -------
    tuple
        ``(loaded_sources, points_curves, any_idp_points)`` where:

        * *loaded_sources* maps filename → ``(DataFrame, weight)`` for each
          file that was successfully loaded.
        * *points_curves* maps position → sorted points array, used by
          :func:`implied_points`.
        * *any_idp_points* is ``True`` if at least one loaded source has real
          point projections for DL/LB/DB.
    """
    rankings_dir = Path(rankings_dir)
    loaded: dict[str, tuple[pd.DataFrame, float]] = {}

    for fname, weight in sources.items():
        fpath = rankings_dir / fname
        if not fpath.exists():
            print(f"  [skip] {fname} not found in rankings/")
            continue
        df = load_ranking_csv(fpath)
        loaded[fname] = (df, weight)
        has_points = df["points"].notna().any()
        positions_found = sorted(df["position"].unique())
        print(
            f"  loaded {fname}: {len(df)} players, weight={weight}, "
            f"has_points={has_points}, positions={positions_found}"
        )

    # Build reference points curves (first source that has real points wins)
    points_curves: dict[str, np.ndarray] = {}
    for _fname, (df, _weight) in loaded.items():
        for pos, grp in df.dropna(subset=["points"]).groupby("position"):
            if pos not in points_curves:
                curve = grp.sort_values("rank")["points"].to_numpy()
                points_curves[pos] = curve

    positions_with_real_points = set(points_curves.keys())

    # Fill missing points on each loaded DataFrame
    for _fname, (df, _weight) in loaded.items():
        max_rank_per_pos = df.groupby("position")["rank"].max().to_dict()

        def _fill(r: pd.Series) -> float:
            if pd.notna(r["points"]):
                return float(r["points"])
            if r["position"] in positions_with_real_points:
                return implied_points(r["rank"], r["position"], points_curves)
            return proxy_points(r["rank"], max_rank_per_pos.get(r["position"], r["rank"]))

        df["points"] = df.apply(_fill, axis=1)

    # IDP coverage diagnostics
    covered_idp: set[str] = set()
    idp_points_covered: set[str] = set()
    for df, _ in loaded.values():
        covered_idp |= (set(df["position"].unique()) & IDP_POSITIONS)
        idp_points_covered |= (set(df.dropna(subset=["points"])["position"].unique()) & IDP_POSITIONS)

    missing_idp = IDP_POSITIONS - covered_idp
    missing_idp_points = IDP_POSITIONS - idp_points_covered
    if missing_idp:
        print(
            f"\n⚠️  No ranking source currently covers: {sorted(missing_idp)}. "
            "Add an IDP source to rankings/ before draft day."
        )
    elif missing_idp_points:
        print(
            f"\n⚠️  {sorted(missing_idp_points)} have no real points source anywhere yet, "
            "so they're on a temporary 0-100 proxy scale (not true points-over-replacement) "
            "until a points-based IDP source is added — they will still show up and rank "
            "sensibly relative to each other, just not comparably in magnitude to offense."
        )

    any_idp_points = bool(idp_points_covered)
    return loaded, points_curves, any_idp_points


# ---------------------------------------------------------------------------
# Derived lookups from loaded sources
# ---------------------------------------------------------------------------

def build_injury_prob_lookup(
    loaded_sources: dict[str, tuple[pd.DataFrame, float]],
) -> dict[tuple[str, str], float]:
    """Build a ``(match_key, position) → injury_probability`` lookup dict.

    Uses the first source that provides an ``injury_prob`` for each player
    (currently only Draft Sharks). Values are season-long injury probabilities
    in [0, 1].

    Parameters
    ----------
    loaded_sources:
        Return value of :func:`load_all_sources` (filename → (df, weight)).

    Returns
    -------
    dict[tuple[str, str], float]
        Mapping of ``(match_key, position)`` → probability float.
    """
    lookup: dict[tuple[str, str], float] = {}
    for _fname, (df, _weight) in loaded_sources.items():
        for _, row in df.dropna(subset=["injury_prob"]).iterrows():
            key = (row["match_key"], row["position"])
            if key not in lookup:
                lookup[key] = row["injury_prob"]
    print(f"\nPlayer-specific injury probabilities available for {len(lookup)} players (from Draft Sharks)")
    return lookup


def build_bye_lookup(
    loaded_sources: dict[str, tuple[pd.DataFrame, float]],
) -> dict[tuple[str, str], int]:
    """Build a ``(match_key, position) → bye_week`` lookup dict.

    Uses the first source that provides a ``bye`` week for each player.
    Used in the recommendation engine to flag bye-week stacking.

    Parameters
    ----------
    loaded_sources:
        Return value of :func:`load_all_sources` (filename → (df, weight)).

    Returns
    -------
    dict[tuple[str, str], int]
        Mapping of ``(match_key, position)`` → bye week number.
    """
    lookup: dict[tuple[str, str], int] = {}
    for _fname, (df, _weight) in loaded_sources.items():
        for _, row in df.dropna(subset=["bye"]).iterrows():
            key = (row["match_key"], row["position"])
            if key not in lookup:
                lookup[key] = int(row["bye"])
    print(f"Bye weeks available for {len(lookup)} players")
    return lookup


# ---------------------------------------------------------------------------
# Multi-source blending
# ---------------------------------------------------------------------------

def blend_rankings(
    loaded_sources: dict[str, tuple[pd.DataFrame, float]],
) -> pd.DataFrame:
    """Blend multiple ranking sources into a single consensus points estimate.

    For each ``(match_key, position)`` group, computes a weighted average of
    projected points across all sources that cover that player.

    **Team tiebreaker:** a group spanning more than one distinct known team is
    split by team before blending, so two different players who happen to share
    an initial+surname+position do not get averaged together.  Rows with no
    team on record are assigned the most common team in their group.

    Parameters
    ----------
    loaded_sources:
        Return value of :func:`load_all_sources` (filename → (df, weight)).

    Returns
    -------
    pd.DataFrame
        Columns: ``match_key``, ``position``, ``name``, ``team``,
        ``blended_points``, ``n_sources``.  Sorted descending by
        ``blended_points``.
    """
    frames = []
    for fname, (df, weight) in loaded_sources.items():
        cols = (
            ["match_key", "name", "position", "points", "team"]
            if "team" in df.columns
            else ["match_key", "name", "position", "points"]
        )
        tmp = df.dropna(subset=["points"])[cols].copy()
        if "team" not in tmp.columns:
            tmp["team"] = np.nan
        tmp["weight"] = weight
        tmp["source"] = fname
        frames.append(tmp)

    combined = pd.concat(frames, ignore_index=True)

    grp = combined.groupby(["match_key", "position"])["team"]
    n_teams = grp.transform(lambda s: s.dropna().nunique())
    fallback_team = grp.transform(
        lambda s: s.value_counts().idxmax() if s.notna().any() else np.nan
    )
    combined["_subkey"] = np.where(
        n_teams <= 1, "single", combined["team"].fillna(fallback_team)
    )

    def _summarize(g: pd.DataFrame) -> pd.Series:
        return pd.Series({
            "name":           g["name"].iloc[0],
            "team":           g["team"].dropna().iloc[0] if g["team"].notna().any() else np.nan,
            "blended_points": np.average(g["points"], weights=g["weight"]),
            "n_sources":      g["source"].nunique(),
        })

    blended = (
        combined.groupby(["match_key", "position", "_subkey"])
        .apply(_summarize, include_groups=False)
        .reset_index()
        .drop(columns=["_subkey"])
    )
    return blended.sort_values("blended_points", ascending=False)


# ---------------------------------------------------------------------------
# ADP loading
# ---------------------------------------------------------------------------

def load_adp(
    rankings_dir: Path,
    path: str = "fantasypros_adp.csv",
) -> Optional[pd.DataFrame]:
    """Load consensus ADP data with per-site standard deviation.

    The ``adp_std`` column captures real cross-platform disagreement
    (ESPN / Sleeper / CBS / NFL / RTSports / Fantrax), used in the
    recommendation engine to convert the "will he survive?" question from a
    hard cutoff into a real probability.  Players with too few sites
    reporting receive the median std of similarly-drafted players.

    Parameters
    ----------
    rankings_dir:
        Directory that contains the ADP CSV file.
    path:
        Filename of the ADP CSV within *rankings_dir*
        (default ``"fantasypros_adp.csv"``).

    Returns
    -------
    pd.DataFrame or None
        Columns: ``match_key``, ``position``, ``adp``, ``adp_std``.
        Duplicate ``(match_key, position)`` entries are resolved by keeping
        the row with the lower (better) ADP.  Returns ``None`` if the file
        does not exist.
    """
    fpath = Path(rankings_dir) / path
    if not fpath.exists():
        print(f"  [skip] {path} not found in rankings/")
        return None

    df = pd.read_csv(fpath)
    df.columns = [c.strip().lower() for c in df.columns]
    df["position"] = (
        df["pos"].apply(clean_position) if "pos" in df.columns
        else df["position"].apply(clean_position)
    )
    df["adp"] = pd.to_numeric(df["adp"], errors="coerce")

    if "adp_std" in df.columns:
        df["adp_std"] = pd.to_numeric(df["adp_std"], errors="coerce")
    else:
        df["adp_std"] = np.nan

    df["match_key"] = df["name"].apply(match_key)
    df = df.dropna(subset=["adp"])
    # Keep lower (better) ADP for any match_key+position collision
    df = df.sort_values("adp").drop_duplicates(subset=["match_key", "position"], keep="first")
    return df[["match_key", "position", "adp", "adp_std"]]
