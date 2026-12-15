"""
draftassist.utils
~~~~~~~~~~~~~~~~~
Shared string-normalisation helpers used by both data.py and rankings.py.
No imports from other draftassist modules.
"""
from __future__ import annotations

import re
from typing import Optional

import numpy as np
import pandas as pd

# ---------------------------------------------------------------------------
# Team-code normalisation table.
# Covers historical relocations and free-agent placeholder strings that
# appear in both the Sleeper player database and third-party ranking CSVs.
# ---------------------------------------------------------------------------
TEAM_ALIASES: dict[str, Optional[str]] = {
    "LVR": "LV",
    "OAK": "LV",
    "JAC": "JAX",
    "WSH": "WAS",
    "STL": "LAR",
    "SD":  "LAC",
    # Non-team placeholders → NaN so they compare equal to Sleeper's own NaN
    "FA":         np.nan,  # type: ignore[assignment]
    "UNS":        np.nan,  # type: ignore[assignment]
    "FREE AGENT": np.nan,  # type: ignore[assignment]
    "":           np.nan,  # type: ignore[assignment]
    "NAN":        np.nan,  # type: ignore[assignment]
}

# Position-label aliases used by some ranking sources.
POSITION_ALIASES: dict[str, str] = {
    "DST": "DEF",
}

# Name suffixes to strip before computing match keys.
SUFFIXES: frozenset[str] = frozenset({"jr", "sr", "ii", "iii", "iv", "v"})


# ---------------------------------------------------------------------------
# Public helpers
# ---------------------------------------------------------------------------

def normalize_team(series: pd.Series) -> pd.Series:
    """Normalise a Series of NFL team codes to the canonical abbreviations
    used by Sleeper, replacing free-agent placeholders with NaN.

    Parameters
    ----------
    series:
        Raw team-code column from any ranking CSV or the Sleeper player DB.

    Returns
    -------
    pd.Series
        Upper-cased, alias-resolved team codes; free-agent strings become NaN.
    """
    return series.astype(str).str.strip().str.upper().replace(TEAM_ALIASES)


def clean_position(pos: Optional[str]) -> str:
    """Normalise a raw position string to a canonical single-position label.

    Strips trailing digits (``"RB1"`` → ``"RB"``), picks the primary position
    for combo eligibility strings (``"DL/LB"`` → ``"DL"``), and applies
    :data:`POSITION_ALIASES` (``"DST"`` → ``"DEF"``).  Returns an empty string
    for null/unknown inputs so callers can filter with ``pos != ""``.

    Parameters
    ----------
    pos:
        Raw position string from a CSV or the Sleeper player database.

    Returns
    -------
    str
        Canonical position label, or ``""`` if *pos* is null/unrecognised.
    """
    if pd.isna(pos):
        return ""
    p = str(pos).strip().upper()
    p = p.split("/")[0]               # combo eligibility → primary
    p = re.sub(r"\d+$", "", p)        # strip trailing digits
    return POSITION_ALIASES.get(p, p)


def match_key(full_name: Optional[str]) -> str:
    """Compute a collision-resistant name key for cross-source player matching.

    Uses ``"<first_initial>_<surname(s)>"`` rather than the full first name so
    that abbreviated sources (``"J. Gibbs"``) match Sleeper's full names
    (``"Jahmyr Gibbs"``).  Multi-word surnames (``"St. Brown"``,
    ``"Smith-Njigba"``) are preserved in full to avoid collisions such as
    ``"A. St. Brown"`` vs ``"A.J. Brown"``.  Name suffixes
    (``"Jr"``, ``"III"``, etc.) are dropped.

    Parameters
    ----------
    full_name:
        Player name as it appears in a ranking CSV or the Sleeper player DB.

    Returns
    -------
    str
        Match key string, e.g. ``"j_gibbs"``, ``"a_st brown"``.
        Empty string if *full_name* is null.
    """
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


def pick_team_key(p: dict) -> Optional[int]:
    """Return the team identifier for a Sleeper pick dict.

    Standalone mock draftboards leave ``roster_id`` null on every pick but
    always populate ``draft_slot``.  Real leagues populate ``roster_id``
    properly.  Returns whichever field is actually present so the same code
    path works for both.

    Parameters
    ----------
    p:
        A single pick dict from the Sleeper ``/draft/<id>/picks`` endpoint.

    Returns
    -------
    int or None
        ``roster_id`` if set, otherwise ``draft_slot``.
    """
    rid = p.get("roster_id")
    return rid if rid is not None else p.get("draft_slot")
