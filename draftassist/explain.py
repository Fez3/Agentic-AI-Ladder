"""
draftassist.explain
~~~~~~~~~~~~~~~~~~~
Generate plain-English explanations for draft recommendations using
ibm/granite-4-h-small on watsonx.ai.

Design (v1.2 — from docs/PROMPT_LAB.md findings):
- Abstain logic is enforced in code, not by the prompt.
- Comparisons are pre-computed here and passed as verified statements;
  the model only phrases what the code has already checked.
- The grounding check (block 9) also verifies comparison direction, not
  just that numbers exist.
"""
from __future__ import annotations

import concurrent.futures
import json
import logging
import os
import re
from pathlib import Path
from typing import Any, Optional

import pandas as pd

PROMPT_VERSION = "v1.2"
DEFAULT_MODEL_ID = "ibm/granite-4-h-small"
_PROMPT_PATH = Path(__file__).parent / "prompts" / "explain_v1_2.txt"

_system_prompt_cache: Optional[str] = None
log = logging.getLogger(__name__)


def _system_prompt() -> str:
    global _system_prompt_cache
    if _system_prompt_cache is None:
        _system_prompt_cache = _PROMPT_PATH.read_text().strip()
    return _system_prompt_cache


# ---------------------------------------------------------------------------
# Name sanitisation
# ---------------------------------------------------------------------------

_ALLOWED_CHARS: frozenset[str] = frozenset(
    "ABCDEFGHIJKLMNOPQRSTUVWXYZabcdefghijklmnopqrstuvwxyz .'- "
)

def _sanitize_name(raw: Any) -> str:
    """Keep letters, spaces, periods, apostrophes and hyphens; cap at 40 chars."""
    return "".join(c for c in str(raw) if c in _ALLOWED_CHARS)[:40].strip()


# ---------------------------------------------------------------------------
# Fact-sheet field extraction
# ---------------------------------------------------------------------------

def _row_fields(row: pd.Series) -> dict:
    """Extract the numeric fact-sheet fields from a pool row."""
    # name_rank is the display name in the full pool; fall back to 'name'
    raw_name = row.get("name_rank")
    if raw_name is None or (isinstance(raw_name, float) and pd.isna(raw_name)):
        raw_name = row.get("name", "")

    survival = row.get("survival_prob")
    survival_val = (
        round(float(survival), 2)
        if survival is not None and not (isinstance(survival, float) and pd.isna(survival))
        else None
    )

    return {
        "name":           _sanitize_name(raw_name),
        "position":       str(row.get("position", "")),
        "pos_rank":       int(row.get("pos_rank", 0)),
        "blended_points": round(float(row.get("blended_points", 0.0)), 1),
        "por":            round(float(row.get("por", 0.0)), 1),
        "injury_risk":    round(float(row.get("injury_risk", 0.0)), 2),
        "draft_value":    round(float(row.get("draft_value", 0.0)), 1),
        "survival_prob":  survival_val,
    }


# ---------------------------------------------------------------------------
# Comparison pre-computation
# ---------------------------------------------------------------------------

def _build_comparisons(pick: dict, alt: dict) -> list[str]:
    """
    Return true plain-English statements comparing pick to best alternative.

    Every statement reflects actual direction; never invents a winner.
    If the pick is worse on a field that direction is stated honestly.
    """
    stmts: list[str] = []
    p, a = pick["name"], alt["name"]

    # draft_value
    pv, av = pick["draft_value"], alt["draft_value"]
    if pv > av:
        stmts.append(f"{p} has a higher draft value than {a} ({pv} vs {av})")
    elif av > pv:
        stmts.append(f"{a} has a higher draft value than {p} ({av} vs {pv})")

    # POR
    pv, av = pick["por"], alt["por"]
    if pv > av:
        stmts.append(f"{p} has a higher POR than {a} ({pv} vs {av})")
    elif av > pv:
        stmts.append(f"{a} has a higher POR than {p} ({av} vs {pv})")

    # injury_risk — lower is better
    pv, av = pick["injury_risk"], alt["injury_risk"]
    if pv < av:
        stmts.append(f"{p} has the lower injury risk ({pv} vs {av})")
    elif av < pv:
        stmts.append(f"{a} has the lower injury risk ({av} vs {pv})")

    # survival_prob — only when both are present
    ps, as_ = pick.get("survival_prob"), alt.get("survival_prob")
    if ps is not None and as_ is not None:
        if ps > as_:
            stmts.append(
                f"{p} has a higher survival probability than {a} ({ps} vs {as_})"
            )
        elif as_ > ps:
            stmts.append(
                f"{a} has a higher survival probability than {p} ({as_} vs {ps})"
            )

    return stmts


# ---------------------------------------------------------------------------
# Template fallback
# ---------------------------------------------------------------------------

def _template_text(pick: dict, alt: dict, comparisons: list[str]) -> str:
    """Deterministic explanation from the first two pre-computed comparisons."""
    if comparisons:
        return ". ".join(comparisons[:2]) + "."
    return (
        f"{pick['name']} ranks {pick['pos_rank']} at {pick['position']} "
        f"with a draft value of {pick['draft_value']}."
    )


# ---------------------------------------------------------------------------
# Model construction
# ---------------------------------------------------------------------------

def _build_model() -> tuple[Any, str]:
    """Build a ModelInference from .env credentials. Returns (model, model_id)."""
    from dotenv import load_dotenv
    load_dotenv()
    from ibm_watsonx_ai import Credentials
    from ibm_watsonx_ai.foundation_models import ModelInference

    credentials = Credentials(
        url=os.environ["WATSONX_URL"],
        api_key=os.environ["WATSONX_APIKEY"],
    )
    model = ModelInference(
        model_id=DEFAULT_MODEL_ID,
        credentials=credentials,
        project_id=os.environ["WATSONX_PROJECT_ID"],
        params={"temperature": 0, "max_tokens": 200},
    )
    return model, DEFAULT_MODEL_ID


# ---------------------------------------------------------------------------
# Public API
# ---------------------------------------------------------------------------

def explain_pick(
    pick_row: pd.Series,
    alternatives: pd.DataFrame,
    roster_needs: list[str],
    model: Any = None,
) -> dict:
    """
    Explain a draft recommendation in 2–3 plain-English sentences.

    Parameters
    ----------
    pick_row:
        The recommended pick as a Series from the player pool.
    alternatives:
        Other available players to compare against (pool rows).
    roster_needs:
        Open starting slot types on the user's current roster.
    model:
        Pre-constructed ``ModelInference`` instance.  If ``None``, one is
        built from ``.env`` credentials.

    Returns
    -------
    dict
        ``text``          — the explanation string
        ``facts``         — the fact sheet sent to the model (or used for
                            the template)
        ``comparisons``   — pre-computed comparison statements
        ``source``        — ``"granite"`` or ``"template"``
        ``reason``        — ``"ok"``, ``"pick_not_highest"``, or
                            ``"api_error"``
        ``model_id``      — model identifier
        ``prompt_version``— ``"v1.2"``
    """
    pick = _row_fields(pick_row)

    # Best alternative = highest draft_value
    if not alternatives.empty:
        best_idx = alternatives["draft_value"].idxmax()
        alt = _row_fields(alternatives.loc[best_idx])
        all_alt_values = alternatives["draft_value"].tolist()
    else:
        alt = {
            "name": "any alternative", "position": "", "pos_rank": 0,
            "blended_points": 0.0, "por": 0.0, "injury_risk": 0.0,
            "draft_value": 0.0, "survival_prob": None,
        }
        all_alt_values = []

    comparisons = _build_comparisons(pick, alt)

    facts: dict = {
        "pick":             pick,
        "best_alternative": alt,
        "comparisons":      comparisons,
        "roster_needs":     roster_needs,
    }

    # --- Abstain in code -------------------------------------------------------
    # If the pick's draft_value is not strictly greater than every alternative,
    # return the template without calling the model.
    if any(pick["draft_value"] <= v for v in all_alt_values):
        return {
            "text":           _template_text(pick, alt, comparisons),
            "facts":          facts,
            "comparisons":    comparisons,
            "source":         "template",
            "reason":         "pick_not_highest",
            "model_id":       DEFAULT_MODEL_ID,
            "prompt_version": PROMPT_VERSION,
        }

    # --- Build model if not supplied -------------------------------------------
    model_id = DEFAULT_MODEL_ID
    if model is None:
        try:
            model, model_id = _build_model()
        except Exception:
            log.exception("Failed to build watsonx ModelInference")
            return {
                "text":           _template_text(pick, alt, comparisons),
                "facts":          facts,
                "comparisons":    comparisons,
                "source":         "template",
                "reason":         "api_error",
                "model_id":       model_id,
                "prompt_version": PROMPT_VERSION,
            }
    else:
        model_id = getattr(model, "model_id", DEFAULT_MODEL_ID)

    # --- Call the model with a 30-second timeout -------------------------------
    messages = [
        {"role": "system",  "content": _system_prompt()},
        {"role": "user",    "content": json.dumps(facts)},
    ]

    try:
        with concurrent.futures.ThreadPoolExecutor(max_workers=1) as executor:
            future = executor.submit(model.chat, messages=messages)
            response = future.result(timeout=30)

        text = response["choices"][0]["message"]["content"].strip()
        returned_model_id = response.get("model_id", model_id)

        return {
            "text":           text,
            "facts":          facts,
            "comparisons":    comparisons,
            "source":         "granite",
            "reason":         "ok",
            "model_id":       returned_model_id,
            "prompt_version": PROMPT_VERSION,
        }

    except Exception:
        log.exception("watsonx chat call failed or timed out")
        return {
            "text":           _template_text(pick, alt, comparisons),
            "facts":          facts,
            "comparisons":    comparisons,
            "source":         "template",
            "reason":         "api_error",
            "model_id":       model_id,
            "prompt_version": PROMPT_VERSION,
        }
