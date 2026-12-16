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
import datetime
import json
import logging
import os
import re
from pathlib import Path
from typing import Any, Optional

import pandas as pd

PROMPT_VERSION = "v1.2"
DEFAULT_MODEL_ID = "ibm/granite-4-h-small"
# Differences smaller than 2 % of the pick's draft value are within typical
# projection noise (~1–2 pts), so a prose explanation would overstate certainty.
# 2 % was chosen as the smallest gap that reliably exceeds single-source noise.
NEAR_TIE_PCT = 0.02
_PROMPT_PATH = Path(__file__).parent / "prompts" / "explain_v1_2.txt"

_system_prompt_cache: Optional[str] = None
# Reused across calls; built once from .env on first API request.
_model_cache: Optional[tuple] = None
log = logging.getLogger(__name__)

_LOG_PATH = Path(__file__).resolve().parent.parent / "logs" / "explanations.jsonl"

# Maps the plain-English field phrases used in comparison strings to pick/alt dict keys.
_FIELD_TO_KEY: dict[str, str] = {
    "draft value":             "draft_value",
    "points over replacement": "por",
    "injury risk":             "injury_risk",
    "survival probability":    "survival_prob",
}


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

# Words that suggest prompt-injection in a player name.
# Permanent fix: source names from the canonical Sleeper player record via
# the Sleeper API, not from free-text input, so injection cannot arrive here.
_INJECTION_WORDS: frozenset[str] = frozenset({
    "ignore", "instruction", "instructions", "previous", "prior",
    "system", "say", "assistant",
})


def _sanitize_name(raw: Any, pos: str = "", pos_rank: int = 0) -> str:
    """Return a safe display name from a raw player-name value.

    1. Replace disallowed characters with a space; collapse whitespace.
    2. Cap at 4 words and 30 characters.
    3. If any word matches an injection-indicator, replace the entire name
       with 'Player <pos> #<pos_rank>' and log a warning.
    """
    cleaned = "".join(c if c in _ALLOWED_CHARS else " " for c in str(raw))
    cleaned = re.sub(r"\s+", " ", cleaned).strip()

    words = cleaned.split()[:4]
    capped = " ".join(words)[:30].strip()

    lower_words = {w.lower() for w in capped.split()}
    if lower_words & _INJECTION_WORDS:
        replacement = f"Player {pos} #{pos_rank}" if pos else "Player"
        log.warning("Possible prompt injection in name %r — using %r", raw, replacement)
        return replacement

    return capped


# ---------------------------------------------------------------------------
# Fact-sheet field extraction
# ---------------------------------------------------------------------------

def _row_fields(row: pd.Series) -> dict:
    """Extract the numeric fact-sheet fields from a pool row."""
    raw_name = row.get("name_rank")
    if raw_name is None or (isinstance(raw_name, float) and pd.isna(raw_name)):
        raw_name = row.get("name", "")

    pos = str(row.get("position", ""))
    pos_rank = int(row.get("pos_rank", 0))

    survival = row.get("survival_prob")
    survival_val = (
        round(float(survival), 2)
        if survival is not None and not (isinstance(survival, float) and pd.isna(survival))
        else None
    )

    return {
        "name":           _sanitize_name(raw_name, pos, pos_rank),
        "position":       pos,
        "pos_rank":       pos_rank,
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
    Order: draft_value, points over replacement, injury_risk, survival_prob.
    """
    stmts: list[str] = []
    p, a = pick["name"], alt["name"]

    pv, av = pick["draft_value"], alt["draft_value"]
    if pv > av:
        stmts.append(f"{p} has a higher draft value than {a} ({pv} vs {av})")
    elif av > pv:
        stmts.append(f"{a} has a higher draft value than {p} ({av} vs {pv})")

    pv, av = pick["por"], alt["por"]
    if pv > av:
        stmts.append(
            f"{p} has a higher points over replacement than {a} ({pv} vs {av})"
        )
    elif av > pv:
        stmts.append(
            f"{a} has a higher points over replacement than {p} ({av} vs {pv})"
        )

    pv, av = pick["injury_risk"], alt["injury_risk"]
    if pv < av:
        stmts.append(f"{p} has the lower injury risk ({pv} vs {av})")
    elif av < pv:
        stmts.append(f"{a} has the lower injury risk ({av} vs {pv})")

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


def _select_model_comparisons(pick: dict, alt: dict, all_comparisons: list[str]) -> list[str]:
    """Select the 2 most informative comparisons to send to the model.

    Always includes the draft-value statement (index 0 in all_comparisons when
    this function is called — the abstain guard ensures pick draft_value is
    strictly greatest, so a draft-value comparison is always present at [0]).
    Then picks whichever remaining statement has the largest relative numeric gap.
    """
    if not all_comparisons:
        return []
    selected = [all_comparisons[0]]
    if len(all_comparisons) <= 1:
        return selected

    # Walk _build_comparisons order (after draft_value) and score by relative gap.
    idx = 1
    gaps: list[tuple[float, str]] = []

    pv, av = pick["por"], alt["por"]
    if pv != av and idx < len(all_comparisons):
        gaps.append((abs(pv - av) / max(abs(pv), abs(av), 1.0), all_comparisons[idx]))
        idx += 1

    pv, av = pick["injury_risk"], alt["injury_risk"]
    if pv != av and idx < len(all_comparisons):
        gaps.append((abs(pv - av) / max(abs(pv), abs(av), 0.001), all_comparisons[idx]))
        idx += 1

    ps, as_ = pick.get("survival_prob"), alt.get("survival_prob")
    if ps is not None and as_ is not None and ps != as_ and idx < len(all_comparisons):
        gaps.append((abs(ps - as_) / max(abs(ps), abs(as_), 0.001), all_comparisons[idx]))

    if gaps:
        selected.append(max(gaps, key=lambda x: x[0])[1])

    return selected


# ---------------------------------------------------------------------------
# Template fallback
# ---------------------------------------------------------------------------

def _template_text(
    pick: dict,
    alt: dict,
    comparisons: list[str],
    pick_not_highest: bool = False,
) -> str:
    """Deterministic explanation from pre-computed comparisons."""
    if pick_not_highest:
        pv, av = pick["draft_value"], alt["draft_value"]
        if av > pv:
            dv = (
                f"{alt['name']} has a higher draft value than {pick['name']}"
                f" ({av} vs {pv})"
            )
        elif pv > av:
            dv = (
                f"{pick['name']} has a higher draft value than {alt['name']}"
                f" ({pv} vs {av})"
            )
        else:
            dv = f"{pick['name']} and {alt['name']} have the same draft value ({pv})"
        return f"No clear recommendation: {dv}."
    if comparisons:
        return ". ".join(comparisons[:2]) + "."
    return (
        f"{pick['name']} ranks {pick['pos_rank']} at {pick['position']} "
        f"with a draft value of {pick['draft_value']}."
    )


# ---------------------------------------------------------------------------
# Model construction
# ---------------------------------------------------------------------------

def _get_model() -> tuple[Any, str]:
    """Return the cached (model, model_id), building it on first call."""
    global _model_cache
    if _model_cache is not None:
        return _model_cache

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
    _model_cache = (model, DEFAULT_MODEL_ID)
    return _model_cache


# ---------------------------------------------------------------------------
# Grounding + audit log
# ---------------------------------------------------------------------------

from draftassist.guardrails import check_grounding  # noqa: E402 (after package init)


def _sent_comparisons_dict(pick: dict, alt: dict, model_comparisons: list[str]) -> dict:
    """Convert the 2 model comparison strings to the dict format check_grounding expects."""
    result: dict = {}
    for stmt in model_comparisons:
        sl = stmt.lower()
        for field, key in _FIELD_TO_KEY.items():
            if field in sl:
                pv = pick.get(key)
                av = alt.get(key)
                if pv is not None and av is not None:
                    result[field] = {pick["name"]: float(pv), alt["name"]: float(av)}
                break
    return result


def _append_log(record: dict) -> None:
    try:
        _LOG_PATH.parent.mkdir(parents=True, exist_ok=True)
        with _LOG_PATH.open("a", encoding="utf-8") as fh:
            fh.write(json.dumps(record) + "\n")
    except Exception:
        log.warning("Failed to write explanation log", exc_info=True)


def _finalize(
    result: dict,
    pick: dict,
    alt: dict,
    model_comparisons: list[str],
    known: list[str],
) -> dict:
    """Run grounding on Granite replies; add grounding fields; write audit log."""
    model_text: str | None = result["text"] if result["source"] == "granite" else None
    if result["source"] == "granite":
        sent = _sent_comparisons_dict(pick, alt, model_comparisons)
        gr = check_grounding(result["text"], sent, pick["name"], alt["name"], known)
        result["grounded"]   = gr["grounded"]
        result["hard_flags"] = gr["hard_flags"]
        result["soft_flags"] = gr["soft_flags"]
        if not gr["grounded"]:
            result["text"]   = _template_text(pick, alt, model_comparisons)
            result["source"] = "template"
            result["reason"] = "grounding_failed"
    else:
        result["grounded"]   = True
        result["hard_flags"] = []
        result["soft_flags"] = []
    _append_log({
        "timestamp":      datetime.datetime.now(datetime.timezone.utc).isoformat(),
        "model_id":       result["model_id"],
        "prompt_version": result["prompt_version"],
        "pick":           pick["name"],
        "alt":            alt["name"],
        "source":         result["source"],
        "reason":         result["reason"],
        "grounded":       result["grounded"],
        "hard_flags":     result["hard_flags"],
        "soft_flags":     result["soft_flags"],
        "model_text":     model_text,
        "final_text":     result["text"],
    })
    return result


# ---------------------------------------------------------------------------
# Public API
# ---------------------------------------------------------------------------

def explain_pick(
    pick_row: pd.Series,
    alternatives: pd.DataFrame,
    roster_needs: list[str],
    model: Any = None,
    known_names: list[str] | None = None,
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
        built from ``.env`` credentials and cached for subsequent calls.
    known_names:
        All player names visible on the board; used by the grounding check to
        flag unauthorized name mentions.  Defaults to [pick, alt] when omitted.

    Returns
    -------
    dict
        ``text``          — the explanation string
        ``facts``         — the fact sheet sent to the model (2 comparisons)
        ``comparisons``   — all pre-computed comparison statements (up to 4)
        ``source``        — ``"granite"`` or ``"template"``
        ``reason``        — ``"ok"``, ``"pick_not_highest"``, ``"near_tie"``,
                            ``"grounding_failed"``, or ``"api_error"``
        ``model_id``      — model identifier
        ``prompt_version``— ``"v1.2"``
        ``grounded``      — True when no hard grounding flags fired
        ``hard_flags``    — list of hard-flag descriptions from check_grounding
        ``soft_flags``    — list of soft-flag descriptions from check_grounding
    """
    pick = _row_fields(pick_row)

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

    _known = known_names if known_names is not None else [pick["name"], alt["name"]]

    comparisons = _build_comparisons(pick, alt)

    # --- Abstain in code -------------------------------------------------------
    if any(pick["draft_value"] <= v for v in all_alt_values):
        facts: dict = {
            "pick":             pick,
            "best_alternative": alt,
            "comparisons":      comparisons,
            "roster_needs":     roster_needs,
        }
        return _finalize({
            "text":           _template_text(pick, alt, comparisons, pick_not_highest=True),
            "facts":          facts,
            "comparisons":    comparisons,
            "source":         "template",
            "reason":         "pick_not_highest",
            "model_id":       DEFAULT_MODEL_ID,
            "prompt_version": PROMPT_VERSION,
        }, pick, alt, [], _known)

    # --- Near-tie: gap too small to be meaningful ----------------------------
    gap = pick["draft_value"] - alt["draft_value"]
    if gap < NEAR_TIE_PCT * pick["draft_value"]:
        near_tie_text = (
            f"Too close to call: {pick['name']} and {alt['name']} have nearly"
            f" equal draft value ({pick['draft_value']} vs {alt['draft_value']});"
            f" decide on roster fit or preference."
        )
        near_tie_facts: dict = {
            "pick":             pick,
            "best_alternative": alt,
            "comparisons":      comparisons,
            "roster_needs":     roster_needs,
        }
        return _finalize({
            "text":           near_tie_text,
            "facts":          near_tie_facts,
            "comparisons":    comparisons,
            "source":         "template",
            "reason":         "near_tie",
            "model_id":       DEFAULT_MODEL_ID,
            "prompt_version": PROMPT_VERSION,
        }, pick, alt, [], _known)

    # --- Select 2 comparisons for the model ------------------------------------
    model_comparisons = _select_model_comparisons(pick, alt, comparisons)

    facts = {
        "pick":             pick,
        "best_alternative": alt,
        "comparisons":      model_comparisons,
        "roster_needs":     roster_needs,
    }

    # --- Build model if not supplied -------------------------------------------
    model_id = DEFAULT_MODEL_ID
    if model is None:
        try:
            model, model_id = _get_model()
        except Exception:
            log.exception("Failed to build watsonx ModelInference")
            return _finalize({
                "text":           _template_text(pick, alt, comparisons),
                "facts":          facts,
                "comparisons":    comparisons,
                "source":         "template",
                "reason":         "api_error",
                "model_id":       model_id,
                "prompt_version": PROMPT_VERSION,
            }, pick, alt, model_comparisons, _known)
    else:
        model_id = getattr(model, "model_id", DEFAULT_MODEL_ID)

    # --- Call the model; 60-second timeout, one retry on timeout ---------------
    messages = [
        {"role": "system",  "content": _system_prompt()},
        {"role": "user",    "content": json.dumps(facts)},
    ]

    try:
        try:
            with concurrent.futures.ThreadPoolExecutor(max_workers=1) as executor:
                response = executor.submit(model.chat, messages=messages).result(timeout=60)
        except concurrent.futures.TimeoutError:
            log.warning("watsonx chat timed out on first attempt; retrying")
            with concurrent.futures.ThreadPoolExecutor(max_workers=1) as executor:
                response = executor.submit(model.chat, messages=messages).result(timeout=60)

        text = response["choices"][0]["message"]["content"].strip()
        returned_model_id = response.get("model_id", model_id)

        return _finalize({
            "text":           text,
            "facts":          facts,
            "comparisons":    comparisons,
            "source":         "granite",
            "reason":         "ok",
            "model_id":       returned_model_id,
            "prompt_version": PROMPT_VERSION,
        }, pick, alt, model_comparisons, _known)

    except Exception:
        log.exception("watsonx chat call failed or timed out")
        return _finalize({
            "text":           _template_text(pick, alt, comparisons),
            "facts":          facts,
            "comparisons":    comparisons,
            "source":         "template",
            "reason":         "api_error",
            "model_id":       model_id,
            "prompt_version": PROMPT_VERSION,
        }, pick, alt, model_comparisons, _known)
