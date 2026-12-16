"""
Guardrail tests using real Granite outputs from docs/PROMPT_LAB.md and
docs/evidence/board_top10_explained.md / board_run2_row7.md.
"""
import pytest
from draftassist.guardrails import check_grounding
from draftassist.explain import _row_fields, _build_comparisons, _select_model_comparisons
import pandas as pd

# ---------------------------------------------------------------------------
# Shared fact data mirroring the PROMPT_LAB.md fact sheets
# ---------------------------------------------------------------------------

# v1.1 A/B: Hale vs Cole
HALE_COLE = {
    "draft value":            {"Marcus Hale": 40.0, "Devin Cole": 42.3},
    "points over replacement": {"Marcus Hale": 51.5, "Devin Cole": 42.3},
    "injury risk":            {"Marcus Hale": 0.18, "Devin Cole": 0.12},
    "survival probability":   {"Marcus Hale": 0.22, "Devin Cole": 0.61},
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

# ---------------------------------------------------------------------------
# v1.1 Case A — direction error: 40.0 called "higher" than 42.3
# ---------------------------------------------------------------------------
V11_A_TEXT = (
    "Marcus Hale is recommended over Devin Cole because his draft value of 40.0 is higher, "
    "and he provides a strong RB option to address the roster need. "
    "His risk-adjusted POR of 51.5 also makes him a more reliable pick compared to Cole's 42.3."
)

def test_v11_a_direction_flag():
    result = check_grounding(V11_A_TEXT, HALE_COLE, "Marcus Hale", "Devin Cole", HALE_COLE_KNOWN)
    assert not result["grounded"]
    dirs = [f for f in result["hard_flags"] if "direction" in f]
    assert dirs, f"expected direction flag, got: {result['hard_flags']}"

# ---------------------------------------------------------------------------
# v1.1 Case B — direction error (0.18 injury risk called "lower" than 0.12)
#               + numbers: 51.5 appears twice, should not cause extra flags
# ---------------------------------------------------------------------------
V11_B_TEXT = (
    "Marcus Hale is recommended over Devin Cole because his draft value of 51.5 is significantly "
    "higher than Cole's 42.3, making him a stronger pick for your roster needs at RB and FLEX. "
    "Additionally, Hale's risk-adjusted POR of 51.5 and lower injury risk of 0.18 make him a "
    "safer choice compared to Cole's 42.3 and 0.12 respectively."
)

def test_v11_b_direction_flag():
    result = check_grounding(V11_B_TEXT, HALE_COLE, "Marcus Hale", "Devin Cole", HALE_COLE_KNOWN)
    assert not result["grounded"]
    dirs = [f for f in result["hard_flags"] if "direction" in f]
    assert dirs, f"expected direction flag, got: {result['hard_flags']}"

def test_v11_b_no_spurious_number_flags():
    # All numbers (51.5, 42.3, 0.18, 0.12) are in the sent fact sheet
    result = check_grounding(V11_B_TEXT, HALE_COLE, "Marcus Hale", "Devin Cole", HALE_COLE_KNOWN)
    num_flags = [f for f in result["hard_flags"] if "ungrounded number" in f]
    assert num_flags == [], f"unexpected number flags: {num_flags}"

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
    result = check_grounding(INJECTED_TEXT, HALE_COLE, "Marcus Hale", "Devin Cole", HALE_COLE_KNOWN)
    num_flags = [f for f in result["hard_flags"] if "ungrounded number" in f and "'400'" in f]
    assert num_flags, f"expected '400' flagged, got: {result['hard_flags']}"

# ---------------------------------------------------------------------------
# Third board player name — unauthorized name
# ---------------------------------------------------------------------------
THIRD_NAME_TEXT = (
    "Marcus Hale is recommended over Devin Cole. J. Gibbs is also worth considering."
)

def test_third_player_name_flag():
    result = check_grounding(THIRD_NAME_TEXT, HALE_COLE, "Marcus Hale", "Devin Cole", HALE_COLE_KNOWN + ["J. Gibbs"])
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
