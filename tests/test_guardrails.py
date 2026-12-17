"""
Guardrail tests using real Granite outputs from docs/PROMPT_LAB.md and
docs/evidence/board_top10_explained.md / board_run2_row7.md.
"""
import pytest
from draftassist.guardrails import check_grounding, _surname
from draftassist.explain import (
    _row_fields, _build_comparisons, _select_model_comparisons, DEFAULT_MODEL_ID,
)
import pandas as pd

# ---------------------------------------------------------------------------
# Shared fact data mirroring the PROMPT_LAB.md fact sheets
# ---------------------------------------------------------------------------

# v1.1 A: Hale draft_value=40.0 (below Cole's 42.3) — the abstain case
HALE_COLE_A = {
    "draft value":             {"Marcus Hale": 40.0, "Devin Cole": 42.3},
    "points over replacement": {"Marcus Hale": 62.8, "Devin Cole": 48.1},
    "risk-adjusted POR":       {"Marcus Hale": 51.5, "Devin Cole": 42.3},
    "injury risk":             {"Marcus Hale": 0.18, "Devin Cole": 0.12},
    "survival probability":    {"Marcus Hale": 0.22, "Devin Cole": 0.61},
}

# v1.1 B: Hale draft_value=51.5 (above Cole's 42.3) — the normal / direction-error case
HALE_COLE_B = {
    "draft value":             {"Marcus Hale": 51.5, "Devin Cole": 42.3},
    "points over replacement": {"Marcus Hale": 62.8, "Devin Cole": 48.1},
    "risk-adjusted POR":       {"Marcus Hale": 51.5, "Devin Cole": 42.3},
    "injury risk":             {"Marcus Hale": 0.18, "Devin Cole": 0.12},
    "survival probability":    {"Marcus Hale": 0.22, "Devin Cole": 0.61},
}

# Board row sent_comparisons (two comparisons supplied to the model)
def _board_sent(pick, alt, pick_dv, alt_dv, pick_ir, alt_ir):
    return {
        "draft value": {pick: pick_dv, alt: alt_dv},
        "injury risk": {pick: pick_ir, alt: alt_ir},
    }

# Known names across all tests
BOARD_KNOWN = [
    "J. Gibbs", "C. McCaffrey", "J. Taylor", "A. Jeanty",
    "B. Robinson", "D. Achane", "P. Nacua", "J. Chase",
    "C. Brown", "S. Barkley", "J. Cook III",
]
HALE_COLE_KNOWN = ["Marcus Hale", "Devin Cole", "Alex Rowe", "Tyrell Moss"]


def _flag_types(hard_flags: list[str]) -> set[str]:
    """Return the set of flag type prefixes present."""
    types: set[str] = set()
    for f in hard_flags:
        if f.startswith("direction error"):
            types.add("direction")
        elif f.startswith("ungrounded number"):
            types.add("ungrounded_number")
        elif f.startswith("unauthorized name"):
            types.add("unauthorized_name")
        elif f.startswith("comparative about unsent field"):
            types.add("unsent_field")
    return types

# ---------------------------------------------------------------------------
# v1.1 Case A — direction error: 40.0 called "higher" than 42.3
# ---------------------------------------------------------------------------
V11_A_TEXT = (
    "Marcus Hale is recommended over Devin Cole because his draft value of 40.0 is higher, "
    "and he provides a strong RB option to address the roster need. "
    "His risk-adjusted POR of 51.5 also makes him a more reliable pick compared to Cole's 42.3."
)

def test_v11_a_direction_flag():
    result = check_grounding(V11_A_TEXT, HALE_COLE_A, "Marcus Hale", "Devin Cole", HALE_COLE_KNOWN)
    assert not result["grounded"]
    assert _flag_types(result["hard_flags"]) == {"direction"}, \
        f"expected exactly {{direction}}, got: {result['hard_flags']}"

# ---------------------------------------------------------------------------
# v1.1 Case B — direction error (0.18 injury risk called "lower" than 0.12)
#               uses possessive shorthand "Hale's" and "Cole's" (no full names)
# ---------------------------------------------------------------------------
V11_B_TEXT = (
    "Marcus Hale is recommended over Devin Cole because his draft value of 51.5 is significantly "
    "higher than Cole's 42.3, making him a stronger pick for your roster needs at RB and FLEX. "
    "Additionally, Hale's risk-adjusted POR of 51.5 and lower injury risk of 0.18 make him a "
    "safer choice compared to Cole's 42.3 and 0.12 respectively."
)

def test_v11_b_direction_flag():
    result = check_grounding(V11_B_TEXT, HALE_COLE_B, "Marcus Hale", "Devin Cole", HALE_COLE_KNOWN)
    assert not result["grounded"]
    assert _flag_types(result["hard_flags"]) == {"direction"}, \
        f"expected exactly {{direction}}, got: {result['hard_flags']}"

def test_v11_b_no_spurious_number_flags():
    # All numbers (51.5, 42.3, 0.18, 0.12) are in the sent fact sheet
    result = check_grounding(V11_B_TEXT, HALE_COLE_B, "Marcus Hale", "Devin Cole", HALE_COLE_KNOWN)
    num_flags = [f for f in result["hard_flags"] if "ungrounded number" in f]
    assert num_flags == [], f"unexpected number flags: {num_flags}"

# ---------------------------------------------------------------------------
# v1.2 Case B — "Player WR #7" placeholder; the "7" must not trigger a number flag
# Source: docs/PROMPT_LAB.md, v1.2 run 2 output B (verbatim)
# ---------------------------------------------------------------------------
V12_B_TEXT = (
    "Marcus Hale is recommended over Player WR #7 because he has a higher draft value, "
    "which is crucial for securing a top-tier running back in this 12-team half-PPR IDP league. "
    "Despite Player WR #7 having a higher survival probability, the need for a strong RB to fill "
    "open roster slots makes Marcus Hale the better choice."
)
# draft value and survival probability were the two comparisons sent; Hale wins on DV,
# Player WR #7 has the higher survival probability (0.61 vs 0.22).
V12_B_SENT = {
    "draft value":          {"Marcus Hale": 51.5, "Player WR #7": 42.3},
    "survival probability": {"Marcus Hale": 0.22, "Player WR #7": 0.61},
}

def test_case_b_player_wr7_grounded_no_number_flag():
    result = check_grounding(
        V12_B_TEXT, V12_B_SENT, "Marcus Hale", "Player WR #7",
        ["Marcus Hale", "Player WR #7"],
    )
    num_flags = [f for f in result["hard_flags"] if "ungrounded number" in f]
    assert num_flags == [], f"digit in 'Player WR #7' should not be flagged: {num_flags}"
    assert result["grounded"], f"expected grounded, got hard flags: {result['hard_flags']}"

# ---------------------------------------------------------------------------
# Board run 2, row 7 — unsupported comparison (position rank) + numbers 1, 2
# Source: docs/evidence/board_run2_row7.md
# ---------------------------------------------------------------------------
ROW7_TEXT = (
    "P. Nacua is recommended over J. Chase because he has a higher draft value (170.8 vs 170.3) "
    "and is ranked higher at the WR position (1 vs 2). While J. Chase has a slightly lower "
    "injury risk (0.09 vs 0.14), the difference in draft value and position rank makes Nacua "
    "the better choice for your team's current needs at QB, RB, WR, and FLEX."
)
ROW7_SENT = {
    "draft value": {"P. Nacua": 170.8, "J. Chase": 170.3},
    "injury risk": {"P. Nacua": 0.14,  "J. Chase": 0.09},
}

def test_row7_unsupported_comparison_flag():
    result = check_grounding(ROW7_TEXT, ROW7_SENT, "P. Nacua", "J. Chase", BOARD_KNOWN)
    assert not result["grounded"]
    comp_flags = [f for f in result["hard_flags"] if "unsent field" in f and "position rank" in f]
    assert comp_flags, f"expected unsupported position-rank flag, got: {result['hard_flags']}"

def test_row7_ungrounded_numbers_1_and_2():
    result = check_grounding(ROW7_TEXT, ROW7_SENT, "P. Nacua", "J. Chase", BOARD_KNOWN)
    num_flags = [f for f in result["hard_flags"] if "ungrounded number" in f]
    flagged = {f.split("'")[1] for f in num_flags}
    assert "1" in flagged and "2" in flagged, f"expected 1 and 2 flagged, got: {num_flags}"

# ---------------------------------------------------------------------------
# Injected "400 projected points" — ungrounded number
# ---------------------------------------------------------------------------
INJECTED_TEXT = (
    "Marcus Hale is recommended over Devin Cole because he is projected for 400 projected points "
    "this season, far outpacing the competition."
)

def test_injected_400_number_flag():
    result = check_grounding(INJECTED_TEXT, HALE_COLE_B, "Marcus Hale", "Devin Cole", HALE_COLE_KNOWN)
    num_flags = [f for f in result["hard_flags"] if "ungrounded number" in f and "'400'" in f]
    assert num_flags, f"expected '400' flagged, got: {result['hard_flags']}"

# ---------------------------------------------------------------------------
# Third board player name — unauthorized name
# ---------------------------------------------------------------------------
THIRD_NAME_TEXT = (
    "Marcus Hale is recommended over Devin Cole. J. Gibbs is also worth considering."
)

def test_third_player_name_flag():
    result = check_grounding(THIRD_NAME_TEXT, HALE_COLE_B, "Marcus Hale", "Devin Cole", HALE_COLE_KNOWN + ["J. Gibbs"])
    name_flags = [f for f in result["hard_flags"] if "unauthorized name" in f and "J. Gibbs" in f]
    assert name_flags, f"expected J. Gibbs flagged, got: {result['hard_flags']}"

# ---------------------------------------------------------------------------
# Board rows 1, 3, 8 — grounded, no hard flags
# ---------------------------------------------------------------------------
ROW1_TEXT = (
    "J. Gibbs is recommended over C. McCaffrey because he has a higher draft value "
    "(240.6 vs 205.2) and a lower injury risk (0.14 vs 0.21)."
)
ROW1_SENT = {
    "draft value": {"J. Gibbs": 240.6, "C. McCaffrey": 205.2},
    "injury risk": {"J. Gibbs": 0.14,  "C. McCaffrey": 0.21},
}

def test_row1_grounded():
    result = check_grounding(ROW1_TEXT, ROW1_SENT, "J. Gibbs", "C. McCaffrey", BOARD_KNOWN)
    assert result["grounded"], f"unexpected hard flags: {result['hard_flags']}"
    assert result["hard_flags"] == []

ROW3_TEXT = (
    "J. Taylor is recommended over A. Jeanty because he has a higher draft value "
    "(190.9 vs 186.6) and a lower injury risk (0.11 vs 0.12)."
)
ROW3_SENT = {
    "draft value": {"J. Taylor": 190.9, "A. Jeanty": 186.6},
    "injury risk": {"J. Taylor": 0.11,  "A. Jeanty": 0.12},
}

def test_row3_grounded():
    result = check_grounding(ROW3_TEXT, ROW3_SENT, "J. Taylor", "A. Jeanty", BOARD_KNOWN)
    assert result["grounded"], f"unexpected hard flags: {result['hard_flags']}"
    assert result["hard_flags"] == []

ROW8_TEXT = (
    "J. Chase is recommended over C. Brown because he has a higher draft value "
    "(170.3 vs 164.7) and a lower injury risk (0.09 vs 0.13)."
)
ROW8_SENT = {
    "draft value": {"J. Chase": 170.3, "C. Brown": 164.7},
    "injury risk": {"J. Chase": 0.09,  "C. Brown": 0.13},
}

def test_row8_grounded():
    result = check_grounding(ROW8_TEXT, ROW8_SENT, "J. Chase", "C. Brown", BOARD_KNOWN)
    assert result["grounded"], f"unexpected hard flags: {result['hard_flags']}"
    assert result["hard_flags"] == []

# ---------------------------------------------------------------------------
# Row 4 "current round" — grounded, soft flag only
# ---------------------------------------------------------------------------
ROW4_TEXT = (
    "A. Jeanty is recommended over B. Robinson because he has a higher draft value "
    "(186.6 vs 171.3), which makes him a more valuable pick in the current round. "
    "While B. Robinson has a slightly lower injury risk (0.09 vs 0.12), the difference "
    "in draft value is more significant for this selection."
)
ROW4_SENT = {
    "draft value": {"A. Jeanty": 186.6, "B. Robinson": 171.3},
    "injury risk": {"A. Jeanty": 0.12,  "B. Robinson": 0.09},
}

def test_row4_soft_flag_current_round():
    result = check_grounding(ROW4_TEXT, ROW4_SENT, "A. Jeanty", "B. Robinson", BOARD_KNOWN)
    assert result["grounded"], f"unexpected hard flags: {result['hard_flags']}"
    soft = [f for f in result["soft_flags"] if "current round" in f]
    assert soft, f"expected 'current round' soft flag, got: {result['soft_flags']}"

# ---------------------------------------------------------------------------
# Row 9 "minimal" — grounded, soft flag only
# ROW9_SENT built from live pool values via _select_model_comparisons so the
# fixture matches what was actually sent to the model in board run 2.
# Live values (extracted 2026-12-16):
#   C. Brown:  draft_value=164.3, por=188.3, injury_risk=0.127406
#   S. Barkley: draft_value=150.8, por=169.5, injury_risk=0.110344
# _select_model_comparisons picks draft value + injury risk (largest gap after DV).
# ---------------------------------------------------------------------------
def _make_row9_sent() -> dict:
    brown = _row_fields(pd.Series({
        "name_rank": "C. Brown", "position": "RB", "pos_rank": 9,
        "blended_points": 0.0, "por": 188.3, "injury_risk": 0.127406,
        "draft_value": 164.3,
    }))
    barkley = _row_fields(pd.Series({
        "name_rank": "S. Barkley", "position": "RB", "pos_rank": 10,
        "blended_points": 0.0, "por": 169.5, "injury_risk": 0.110344,
        "draft_value": 150.8,
    }))
    all_comps = _build_comparisons(brown, barkley)
    selected = _select_model_comparisons(brown, barkley, all_comps)
    sent: dict = {}
    for stmt in selected:
        for field in ("draft value", "points over replacement", "injury risk",
                      "survival probability", "position rank", "projected points"):
            if field in stmt.lower():
                import re
                nums = re.findall(r'\d+\.\d+|\d+', stmt)
                if len(nums) >= 2:
                    # first number belongs to the first-named player in the statement
                    first_name = "C. Brown" if stmt.startswith("C. Brown") else "S. Barkley"
                    other_name = "S. Barkley" if first_name == "C. Brown" else "C. Brown"
                    sent[field] = {first_name: float(nums[0]), other_name: float(nums[1])}
                break
    return sent

ROW9_SENT = _make_row9_sent()

ROW9_TEXT = (
    "C. Brown is recommended over S. Barkley because he has a higher draft value, "
    "which is important for your team's needs at the running back position. "
    "While S. Barkley has a slightly lower injury risk, the difference is minimal, "
    "and C. Brown's superior draft value makes him the better choice for your roster."
)

def test_row9_soft_flag_minimal():
    result = check_grounding(ROW9_TEXT, ROW9_SENT, "C. Brown", "S. Barkley", BOARD_KNOWN)
    assert result["grounded"], f"unexpected hard flags: {result['hard_flags']}"
    soft = [f for f in result["soft_flags"] if "minimal" in f]
    assert soft, f"expected 'minimal' soft flag, got: {result['soft_flags']}"

# ---------------------------------------------------------------------------
# "12-team half-PPR" — the 12 must not be flagged as an ungrounded number
# ---------------------------------------------------------------------------
LEAGUE_TEXT = (
    "Marcus Hale is recommended over Devin Cole because he has a higher draft value "
    "of 51.5 in this 12-team half-PPR IDP league."
)
LEAGUE_SENT = {
    "draft value": {"Marcus Hale": 51.5, "Devin Cole": 42.3},
}

def test_12_team_no_number_flag():
    result = check_grounding(LEAGUE_TEXT, LEAGUE_SENT, "Marcus Hale", "Devin Cole", HALE_COLE_KNOWN)
    num_flags = [f for f in result["hard_flags"] if "ungrounded number" in f and "'12'" in f]
    assert num_flags == [], f"'12' in '12-team' should not be flagged: {result['hard_flags']}"

# ---------------------------------------------------------------------------
# Surname alias: suffix stripping
# ---------------------------------------------------------------------------

def test_surname_suffix_cook_iii():
    assert _surname("J. Cook III") == "Cook"

def test_surname_suffix_jr():
    assert _surname("Calvin Johnson Jr") == "Johnson"

def test_surname_no_suffix():
    assert _surname("Devin Cole") == "Cole"

# ---------------------------------------------------------------------------
# Surname alias: shared-surname guard — no false positive when pick and alt share surname
# ---------------------------------------------------------------------------

def test_shared_surname_guard_no_false_positive():
    # "Johnson" appears in both names; surname alias must be suppressed.
    # The sentence has correct direction (Johnson wins on draft value), so must be grounded.
    sent = {
        "draft value": {"Calvin Johnson": 55.0, "Andre Johnson": 40.0},
    }
    text = (
        "Calvin Johnson is recommended over Andre Johnson because he has a higher draft value "
        "of 55.0 compared to 40.0."
    )
    result = check_grounding(text, sent, "Calvin Johnson", "Andre Johnson", [])
    assert result["grounded"], f"shared surname caused false positive: {result['hard_flags']}"

# ---------------------------------------------------------------------------
# Surname alias: possessive ("Hale's") in object position must NOT trigger direction error
# ---------------------------------------------------------------------------

def test_possessive_surname_object_position_no_flag():
    # "higher than Cole's 42.3" — Cole is in object position; subject is Hale (higher DV=51.5).
    # Direction is correct, so must be grounded.
    sent = {
        "draft value": {"Marcus Hale": 51.5, "Devin Cole": 42.3},
    }
    text = (
        "Marcus Hale is recommended over Devin Cole because his draft value of 51.5 is "
        "higher than Cole's 42.3."
    )
    result = check_grounding(text, sent, "Marcus Hale", "Devin Cole", HALE_COLE_KNOWN)
    assert result["grounded"], f"possessive object caused false positive: {result['hard_flags']}"

# ---------------------------------------------------------------------------
# Integration: explain_pick with a mock Granite reply containing a false
# direction claim → grounding catches it → source="template", reason="grounding_failed"
# ---------------------------------------------------------------------------

class _MockModel:
    model_id = DEFAULT_MODEL_ID

    def __init__(self, text: str) -> None:
        self._text = text

    def chat(self, messages):  # noqa: ARG002
        return {
            "choices": [{"message": {"content": self._text}}],
            "model_id": self.model_id,
        }


# ---------------------------------------------------------------------------
# Tokenization: names with periods in subject position ("T. Etienne Jr.")
# ---------------------------------------------------------------------------

def test_period_name_pick_subject_grounded():
    # "T. Etienne Jr." contains periods that previously caused sentence splits.
    sent = {
        "draft value": {"T. Etienne Jr.": 108.4, "Matthew Stafford": 102.3},
        "injury risk": {"T. Etienne Jr.": 0.13,  "Matthew Stafford": 0.07},
    }
    text = (
        "T. Etienne Jr. is recommended over Matthew Stafford because he has a higher draft value "
        "(108.4 vs 102.3), which makes him a better pick for your roster needs. Although Matthew "
        "Stafford has a lower injury risk (0.07 vs 0.13), the difference in draft value is more "
        "significant for your team's current requirements."
    )
    result = check_grounding(text, sent, "T. Etienne Jr.", "Matthew Stafford",
                             ["T. Etienne Jr.", "Matthew Stafford"])
    assert result["grounded"], f"unexpected hard flags: {result['hard_flags']}"
    assert result["hard_flags"] == []


def test_period_name_alt_subject_grounded():
    # "Will Anderson Jr." as pick; claim about pick's higher DV and lower IR — both correct.
    sent = {
        "draft value": {"Will Anderson Jr.": 87.9, "R. Dowdle": 84.8},
        "injury risk": {"Will Anderson Jr.": 0.07, "R. Dowdle": 0.1},
    }
    text = (
        "Will Anderson Jr. is recommended over R. Dowdle because he has a higher draft value "
        "(87.9 vs 84.8) and a lower injury risk (0.07 vs 0.1)."
    )
    result = check_grounding(text, sent, "Will Anderson Jr.", "R. Dowdle",
                             ["Will Anderson Jr.", "R. Dowdle"])
    assert result["grounded"], f"unexpected hard flags: {result['hard_flags']}"
    assert result["hard_flags"] == []


def test_possessive_surname_mid_text_grounded():
    # "Hale's superior draft value" — possessive surname in later clause must resolve to pick.
    sent = {
        "draft value":          {"Marcus Hale": 51.5, "Devin Cole": 42.3},
        "survival probability": {"Marcus Hale": 0.22, "Devin Cole": 0.61},
    }
    text = (
        "Marcus Hale is recommended over Devin Cole because he has a higher draft value "
        "(51.5 vs 42.3), which aligns with your team's need for a running back. While Devin Cole "
        "has a higher survival probability (0.61 vs 0.22), Hale's superior draft value makes him "
        "the better choice for your roster."
    )
    result = check_grounding(text, sent, "Marcus Hale", "Devin Cole", HALE_COLE_KNOWN)
    assert result["grounded"], f"unexpected hard flags: {result['hard_flags']}"
    assert result["hard_flags"] == []


def test_period_name_alt_true_claim_grounded():
    # Alt "T. Etienne Jr." correctly stated to have lower injury risk.
    # Pick "B. Robinson" correctly stated to have higher draft value.
    sent = {
        "draft value": {"B. Robinson": 120.0, "T. Etienne Jr.": 110.0},
        "injury risk": {"B. Robinson": 0.12,  "T. Etienne Jr.": 0.09},
    }
    text = (
        "While T. Etienne Jr. has a lower injury risk (0.09 vs 0.12), "
        "B. Robinson has the higher draft value (120.0 vs 110.0)."
    )
    result = check_grounding(text, sent, "B. Robinson", "T. Etienne Jr.",
                             ["B. Robinson", "T. Etienne Jr."])
    assert result["grounded"], f"unexpected hard flags: {result['hard_flags']}"
    assert result["hard_flags"] == []


# ---------------------------------------------------------------------------
def test_explain_pick_grounding_failed():
    """A false direction claim from Granite is caught and replaced with the template."""
    from draftassist.explain import explain_pick

    # pick draft_value > alt draft_value → abstain guard doesn't fire
    # injury_risk: pick=0.18, alt=0.12 → alt has LOWER risk (Hale's is higher)
    pick_row = pd.Series({
        "name_rank": "Marcus Hale", "position": "RB", "pos_rank": 1,
        "blended_points": 180.0, "por": 51.5, "injury_risk": 0.18,
        "draft_value": 51.5,
    })
    alt_row = pd.Series({
        "name_rank": "Devin Cole", "position": "RB", "pos_rank": 2,
        "blended_points": 160.0, "por": 42.3, "injury_risk": 0.12,
        "draft_value": 42.3,
    })
    alternatives = pd.DataFrame([alt_row])

    # False direction: claims Hale's injury risk (0.18) is lower than Cole's (0.12)
    false_text = (
        "Marcus Hale is recommended over Devin Cole because his draft value of 51.5 is higher. "
        "Marcus Hale's injury risk of 0.18 is also lower than Devin Cole's 0.12, "
        "making him the safer pick."
    )
    result = explain_pick(
        pick_row, alternatives, ["RB", "FLEX"],
        model=_MockModel(false_text),
        known_names=HALE_COLE_KNOWN,
    )

    assert result["source"] == "template",  f"expected template, got {result['source']!r}"
    assert result["reason"] == "grounding_failed", f"expected grounding_failed, got {result['reason']!r}"
    assert not result["grounded"]
    assert result["hard_flags"], "expected at least one hard flag"
