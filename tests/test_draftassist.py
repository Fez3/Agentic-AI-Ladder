"""
tests/test_draftassist.py

Pytest suite for the draftassist package.

All expected values are derived from the documented formulae — no calls to
production code during the expectation derivation.  Inline fixtures only;
no live Sleeper API calls.
"""
from __future__ import annotations

import math
from collections import Counter
from pathlib import Path

import numpy as np
import pandas as pd
import pytest

# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------

def _make_pool(*rows) -> pd.DataFrame:
    """Build a minimal player pool DataFrame from keyword-dict rows."""
    return pd.DataFrame(list(rows))


def _loaded_sources(frames_and_weights: dict[str, tuple]) -> dict:
    """
    Build a fake loaded_sources dict suitable for blend_rankings.
    frames_and_weights: {fname: (DataFrame, weight)}
    Each DataFrame must already have 'match_key', 'name', 'position', 'points',
    and optionally 'team'.
    """
    return frames_and_weights


# ===========================================================================
# 1. blend_rankings — weighted average
# ===========================================================================

class TestBlendRankings:
    """The blend gives the correct weighted average across two sources."""

    def _build_sources(self):
        """
        Three-player, two-source fixture:

          Alice  RB   source_a pts=200 w=0.4,  source_b pts=100 w=0.3
          Bob    RB   source_a pts=150 w=0.4   (not in source_b)
          Carol  WR   source_b pts=120 w=0.3   (not in source_a)

        Hand-computed blended_points:
          Alice: np.average([200,100], weights=[0.4,0.3])
                = (200*0.4 + 100*0.3) / (0.4+0.3)
                = (80 + 30) / 0.7  = 110 / 0.7 ≈ 157.142857
          Bob:   np.average([150], weights=[0.4]) = 150.0
          Carol: np.average([120], weights=[0.3]) = 120.0
        """
        from draftassist.utils import match_key

        src_a = pd.DataFrame([
            {"match_key": match_key("Alice Adams"), "name": "Alice Adams",
             "position": "RB", "points": 200.0, "team": "KC"},
            {"match_key": match_key("Bob Brown"),   "name": "Bob Brown",
             "position": "RB", "points": 150.0, "team": "SF"},
        ])
        src_b = pd.DataFrame([
            {"match_key": match_key("Alice Adams"), "name": "Alice Adams",
             "position": "RB", "points": 100.0, "team": "KC"},
            {"match_key": match_key("Carol Clark"),  "name": "Carol Clark",
             "position": "WR", "points": 120.0, "team": "DAL"},
        ])
        return {"source_a.csv": (src_a, 0.4), "source_b.csv": (src_b, 0.3)}

    def test_alice_weighted_average(self):
        from draftassist.rankings import blend_rankings
        blended = blend_rankings(self._build_sources())
        alice = blended[blended["name"] == "Alice Adams"].iloc[0]
        expected = (200 * 0.4 + 100 * 0.3) / (0.4 + 0.3)   # ≈ 157.142857
        assert abs(alice["blended_points"] - expected) < 1e-6

    def test_single_source_player_uses_own_weight(self):
        from draftassist.rankings import blend_rankings
        blended = blend_rankings(self._build_sources())
        # np.average([150], weights=[0.4]) = 150.0 exactly
        bob = blended[blended["name"] == "Bob Brown"].iloc[0]
        assert abs(bob["blended_points"] - 150.0) < 1e-6
        carol = blended[blended["name"] == "Carol Clark"].iloc[0]
        assert abs(carol["blended_points"] - 120.0) < 1e-6

    def test_sorted_descending_by_blended_points(self):
        from draftassist.rankings import blend_rankings
        blended = blend_rankings(self._build_sources())
        vals = blended["blended_points"].tolist()
        assert vals == sorted(vals, reverse=True)

    def test_n_sources_counted_correctly(self):
        from draftassist.rankings import blend_rankings
        blended = blend_rankings(self._build_sources())
        alice = blended[blended["name"] == "Alice Adams"].iloc[0]
        bob   = blended[blended["name"] == "Bob Brown"].iloc[0]
        assert alice["n_sources"] == 2
        assert bob["n_sources"] == 1

    def test_player_missing_from_one_source_still_appears(self):
        """A player absent from one source still appears in the blend."""
        from draftassist.rankings import blend_rankings
        blended = blend_rankings(self._build_sources())
        names = set(blended["name"])
        assert {"Alice Adams", "Bob Brown", "Carol Clark"} == names

    def test_different_teams_same_name_key_split(self):
        """
        Two players with the same match_key+position but different teams must
        NOT be averaged together — they should appear as separate rows.
        """
        from draftassist.rankings import blend_rankings
        from draftassist.utils import match_key
        # Both have match_key "j_smith" and position RB, but different teams
        src = pd.DataFrame([
            {"match_key": "j_smith", "name": "John Smith", "position": "RB",
             "points": 200.0, "team": "KC"},
            {"match_key": "j_smith", "name": "Jake Smith", "position": "RB",
             "points": 100.0, "team": "SF"},
        ])
        sources = {"src.csv": (src, 1.0)}
        blended = blend_rankings(sources)
        rb_rows = blended[blended["match_key"] == "j_smith"]
        assert len(rb_rows) == 2, "Same-name players on different teams must stay separate"
        vals = set(round(v, 4) for v in rb_rows["blended_points"])
        assert vals == {200.0, 100.0}

    def test_zero_projections_included(self):
        """A player with pts=0 still appears with blended_points=0."""
        from draftassist.rankings import blend_rankings
        from draftassist.utils import match_key
        src = pd.DataFrame([
            {"match_key": match_key("Zero Guy"), "name": "Zero Guy",
             "position": "K", "points": 0.0, "team": "BAL"},
        ])
        blended = blend_rankings({"s.csv": (src, 1.0)})
        assert len(blended) == 1
        assert blended.iloc[0]["blended_points"] == 0.0


# ===========================================================================
# 2. Points Over Replacement — formula verification including IDP
# ===========================================================================

class TestComputePOR:
    """POR = blended_points − replacement_level, zero-floored."""

    # Minimal league: 2 QB starters, 10 bench spots, 12 teams → no FLEX
    # replacement_rank_for_position("QB"):
    #   starters_needed = 2*12 = 24
    #   flex_starters   = 0 (no FLEX slot in this roster)
    #   bench_buffer    = (10*12)*0.08 = 9.6 → int = 9  → total = int(33.6) = 33
    # But pool only has 3 QBs → repl_idx = min(33, 3) = 3
    # So replacement_points = points of QB at pos_rank 3

    ROSTER = ["QB", "QB"] + ["BN"] * 10  # 12 spots total per team, no FLEX
    STARTER_COUNTS = Counter({"QB": 2})
    NUM_TEAMS = 12

    # replacement_rank_for_position("DB"):
    #   starters_needed = 2*12 = 24  (2 DB slots)
    #   bench_buffer    = (10*12)*0.07 = 8.4 → int(32.4) = 32
    #   min(32, 3) = 3  → replacement = DB at rank 3

    ROSTER_IDP = ["DB", "DB"] + ["BN"] * 10
    STARTER_COUNTS_IDP = Counter({"DB": 2})

    def _make_qb_pool(self):
        return _make_pool(
            {"player_id": "p1", "position": "QB", "blended_points": 300.0,
             "depth_chart_order": 1.0, "team": "KC"},
            {"player_id": "p2", "position": "QB", "blended_points": 250.0,
             "depth_chart_order": 1.0, "team": "SF"},
            {"player_id": "p3", "position": "QB", "blended_points": 200.0,
             "depth_chart_order": 1.0, "team": "DAL"},
        )

    def test_qb_por_values(self):
        from draftassist.value import compute_por
        pool = self._make_qb_pool()
        result = compute_por(pool, self.STARTER_COUNTS, self.NUM_TEAMS, self.ROSTER)
        # repl_idx = min(33, 3) = 3 → replacement = 200.0
        por = dict(zip(result["player_id"], result["por"]))
        assert abs(por["p1"] - 100.0) < 1e-9
        assert abs(por["p2"] -  50.0) < 1e-9
        assert abs(por["p3"] -   0.0) < 1e-9

    def test_replacement_points_assigned_correctly(self):
        from draftassist.value import compute_por
        pool = self._make_qb_pool()
        result = compute_por(pool, self.STARTER_COUNTS, self.NUM_TEAMS, self.ROSTER)
        # All QBs share the same replacement_points
        assert (result["replacement_points"] == 200.0).all()

    def test_por_zero_floored(self):
        """Below-replacement player must have POR = 0, not negative."""
        from draftassist.value import compute_por
        # Add a 4th QB with very low points — still gets replacement = 200.0
        # because repl_idx = min(33, 4) = 4, so replacement becomes points[rank=4] = 50
        pool = _make_pool(
            {"player_id": "p1", "position": "QB", "blended_points": 300.0,
             "depth_chart_order": 1.0, "team": "KC"},
            {"player_id": "p2", "position": "QB", "blended_points": 250.0,
             "depth_chart_order": 1.0, "team": "SF"},
            {"player_id": "p3", "position": "QB", "blended_points": 200.0,
             "depth_chart_order": 1.0, "team": "DAL"},
            {"player_id": "p4", "position": "QB", "blended_points":  50.0,
             "depth_chart_order": 1.0, "team": "NE"},
        )
        result = compute_por(pool, self.STARTER_COUNTS, self.NUM_TEAMS, self.ROSTER)
        # repl_idx = min(33, 4) = 4 → replacement_points = 50.0
        # p3: 200 - 50 = 150 (positive), p4: 50 - 50 = 0 (zero-floored)
        por = dict(zip(result["player_id"], result["por"]))
        assert por["p4"] == 0.0

    def test_idp_por_included(self):
        """DB (IDP) positions get POR computed with the same formula."""
        from draftassist.value import compute_por
        pool = _make_pool(
            {"player_id": "d1", "position": "DB", "blended_points": 90.0,
             "depth_chart_order": 1.0, "team": "KC"},
            {"player_id": "d2", "position": "DB", "blended_points": 70.0,
             "depth_chart_order": 1.0, "team": "SF"},
            {"player_id": "d3", "position": "DB", "blended_points": 50.0,
             "depth_chart_order": 1.0, "team": "DAL"},
        )
        result = compute_por(pool, self.STARTER_COUNTS_IDP, self.NUM_TEAMS, self.ROSTER_IDP)
        # repl_idx = min(32, 3) = 3 → replacement = 50.0
        por = dict(zip(result["player_id"], result["por"]))
        assert abs(por["d1"] - 40.0) < 1e-9
        assert abs(por["d2"] - 20.0) < 1e-9
        assert abs(por["d3"] -  0.0) < 1e-9

    def test_pos_rank_assigned(self):
        from draftassist.value import compute_por
        pool = self._make_qb_pool()
        result = compute_por(pool, self.STARTER_COUNTS, self.NUM_TEAMS, self.ROSTER)
        ranks = dict(zip(result["player_id"], result["pos_rank"]))
        assert ranks["p1"] == 1.0
        assert ranks["p2"] == 2.0
        assert ranks["p3"] == 3.0

    def test_empty_position_pool_does_not_crash(self):
        """A pool with only one player at a position must not raise."""
        from draftassist.value import compute_por
        pool = _make_pool(
            {"player_id": "p1", "position": "K", "blended_points": 150.0,
             "depth_chart_order": 1.0, "team": "BAL"},
        )
        result = compute_por(pool, Counter({"K": 1}), 12, ["K"] + ["BN"] * 15)
        assert result["por"].iloc[0] == 0.0  # only player = replacement player

    def test_ties_broken_by_method_first(self):
        """Equal blended_points get distinct pos_rank values (method='first')."""
        from draftassist.value import compute_por
        pool = _make_pool(
            {"player_id": "p1", "position": "RB", "blended_points": 100.0,
             "depth_chart_order": 1.0, "team": "KC"},
            {"player_id": "p2", "position": "RB", "blended_points": 100.0,
             "depth_chart_order": 1.0, "team": "SF"},
        )
        result = compute_por(pool, Counter({"RB": 2}), 12, ["RB", "RB"] + ["BN"] * 14)
        ranks = sorted(result["pos_rank"].tolist())
        assert ranks == [1.0, 2.0]   # method='first' → no ties


# ===========================================================================
# 3. Injury risk — never increases value, monotonic in risk
# ===========================================================================

class TestInjuryRisk:
    """estimate_injury_risk is monotonically increasing in player injury_prob."""

    def _make_row(self, player_prob, status=None):
        return pd.Series({
            "match_key":      "j_doe",
            "position":       "RB",
            "injury_status":  status,
        })

    def test_no_player_data_uses_position_baseline(self):
        """Without player-specific data the result equals the RB baseline."""
        from draftassist.value import estimate_injury_risk, POSITION_INJURY_BASELINE
        row = self._make_row(None)
        risk = estimate_injury_risk(row, {}, {})
        expected = POSITION_INJURY_BASELINE["RB"][0]  # 0.16875
        assert abs(risk - expected) < 1e-9

    def test_player_specific_data_blended(self):
        """
        player_prob=0.5, pos_avg_len=3.9, pos_frac=0.16875 for RB.
        player_frac = 0.5 * 3.9 / 16 = 0.121875
        risk = 0.7 * 0.121875 + 0.3 * 0.16875 = 0.0853125 + 0.050625 = 0.135937...
        """
        from draftassist.value import estimate_injury_risk
        row = self._make_row(None)
        lookup = {("j_doe", "RB"): 0.5}
        risk = estimate_injury_risk(row, lookup, {})
        expected = 0.7 * (0.5 * 3.9 / 16) + 0.3 * 0.16875
        assert abs(risk - expected) < 1e-9

    def test_monotonic_in_injury_prob(self):
        """Higher injury_prob → higher risk (monotonic)."""
        from draftassist.value import estimate_injury_risk
        row = self._make_row(None)
        probs = [0.1, 0.2, 0.3, 0.4, 0.6, 0.8, 1.0]
        risks = [estimate_injury_risk(row, {("j_doe", "RB"): p}, {}) for p in probs]
        assert risks == sorted(risks), "Risk must be monotonically non-decreasing in injury_prob"

    def test_risk_capped_at_0_85(self):
        """Very high prob + IR status must not exceed 0.85."""
        from draftassist.value import estimate_injury_risk
        row = pd.Series({
            "match_key": "j_doe", "position": "RB", "injury_status": "IR",
        })
        risk = estimate_injury_risk(row, {("j_doe", "RB"): 1.0}, {})
        assert risk <= 0.85

    def test_status_bump_added(self):
        """IR status adds 0.35 on top of base risk (before 0.85 cap)."""
        from draftassist.value import estimate_injury_risk, POSITION_INJURY_BASELINE
        row_clean = pd.Series({"match_key": "j_doe", "position": "K", "injury_status": None})
        row_ir    = pd.Series({"match_key": "j_doe", "position": "K", "injury_status": "IR"})
        base_risk = estimate_injury_risk(row_clean, {}, {})
        ir_risk   = estimate_injury_risk(row_ir,    {}, {})
        # K baseline = 0.03, + 0.35 = 0.38 (well under 0.85 cap)
        assert abs(ir_risk - (base_risk + 0.35)) < 1e-9

    def test_override_takes_precedence(self):
        """Manual override replaces all other logic."""
        from draftassist.value import estimate_injury_risk
        row = pd.Series({
            "match_key": "j_doe", "position": "RB", "injury_status": "IR",
        })
        risk = estimate_injury_risk(row, {("j_doe", "RB"): 1.0}, {"j_doe": 0.10})
        assert abs(risk - 0.10) < 1e-9

    def test_override_also_capped_at_0_85(self):
        from draftassist.value import estimate_injury_risk
        row = pd.Series({"match_key": "j_doe", "position": "RB", "injury_status": None})
        risk = estimate_injury_risk(row, {}, {"j_doe": 0.99})
        assert abs(risk - 0.85) < 1e-9

    def test_risk_never_increases_draft_value(self):
        """
        draft_value = risk_adjusted_por + handcuff_bonus.
        A higher injury_risk must yield a lower (or equal) risk_adjusted_por.
        """
        from draftassist.value import estimate_injury_risk
        por = 50.0
        for prob in [0.0, 0.1, 0.3, 0.5, 0.8, 1.0]:
            row = pd.Series({"match_key": "x_test", "position": "WR", "injury_status": None})
            risk = estimate_injury_risk(row, {("x_test", "WR"): prob}, {})
            rav = por * (1 - risk)
            prev_risk = estimate_injury_risk(
                pd.Series({"match_key": "x_test", "position": "WR", "injury_status": None}),
                {("x_test", "WR"): max(0, prob - 0.1)},
                {},
            )
            prev_rav = por * (1 - prev_risk)
            assert rav <= prev_rav + 1e-9, (
                f"rav at prob={prob} ({rav:.4f}) exceeds rav at prob={prob-0.1} ({prev_rav:.4f})"
            )


# ===========================================================================
# 4. Edge cases
# ===========================================================================

class TestEdgeCases:

    def test_player_missing_from_one_source(self):
        """A player ranked in only one source appears in the blend."""
        from draftassist.rankings import blend_rankings
        from draftassist.utils import match_key
        src_a = pd.DataFrame([
            {"match_key": match_key("Only Here"), "name": "Only Here",
             "position": "TE", "points": 80.0, "team": "BAL"},
        ])
        blended = blend_rankings({"a.csv": (src_a, 0.5)})
        assert len(blended) == 1
        assert abs(blended.iloc[0]["blended_points"] - 80.0) < 1e-9

    def test_zero_projections_por_zero(self):
        """Zero-projection player has POR = 0 (not negative)."""
        from draftassist.value import compute_por
        pool = _make_pool(
            {"player_id": "p1", "position": "K", "blended_points": 100.0,
             "depth_chart_order": 1.0, "team": "KC"},
            {"player_id": "p2", "position": "K", "blended_points":   0.0,
             "depth_chart_order": 1.0, "team": "SF"},
        )
        result = compute_por(pool, Counter({"K": 1}), 12, ["K"] + ["BN"] * 15)
        por = dict(zip(result["player_id"], result["por"]))
        assert por["p2"] == 0.0

    def test_ties_in_blended_points(self):
        """Tied blended_points both appear; pos_ranks are distinct integers."""
        from draftassist.value import compute_por
        from draftassist.rankings import blend_rankings
        from draftassist.utils import match_key
        src = pd.DataFrame([
            {"match_key": match_key("A Player"), "name": "A Player",
             "position": "WR", "points": 100.0, "team": "KC"},
            {"match_key": match_key("B Player"), "name": "B Player",
             "position": "WR", "points": 100.0, "team": "SF"},
        ])
        blended = blend_rankings({"s.csv": (src, 1.0)})
        assert len(blended) == 2
        pool = _make_pool(
            {"player_id": "w1", "position": "WR", "blended_points": 100.0,
             "depth_chart_order": 1.0, "team": "KC"},
            {"player_id": "w2", "position": "WR", "blended_points": 100.0,
             "depth_chart_order": 1.0, "team": "SF"},
        )
        result = compute_por(pool, Counter({"WR": 2}), 12,
                             ["WR", "WR"] + ["BN"] * 14)
        assert set(result["pos_rank"]) == {1.0, 2.0}

    def test_empty_position_pool_por(self):
        """A pool with one player at a position → that player is replacement → POR=0."""
        from draftassist.value import compute_por
        pool = _make_pool(
            {"player_id": "k1", "position": "K", "blended_points": 50.0,
             "depth_chart_order": 1.0, "team": "BAL"},
        )
        result = compute_por(pool, Counter({"K": 1}), 12, ["K"] + ["BN"] * 15)
        assert result["por"].iloc[0] == 0.0

    def test_proxy_points_formula(self):
        """proxy_points values match the documented formula exactly."""
        from draftassist.rankings import proxy_points
        # rank=1, max_rank=5: 100 * (1 - (1-1)/(5-1)) = 100.0
        assert abs(proxy_points(1, 5) - 100.0) < 1e-9
        # rank=3, max_rank=5: 100 * (1 - 2/4) = 50.0
        assert abs(proxy_points(3, 5) -  50.0) < 1e-9
        # rank=5, max_rank=5: 100 * (1 - 4/4) = 0.0
        assert abs(proxy_points(5, 5) -   0.0) < 1e-9
        # max_rank <= 1: always 100.0
        assert proxy_points(1, 1) == 100.0
        assert proxy_points(1, 0) == 100.0

    def test_implied_points_no_curve_returns_nan(self):
        """implied_points returns NaN when no curve exists for the position."""
        from draftassist.rankings import implied_points
        result = implied_points(1, "UNKNOWN_POS", {})
        assert math.isnan(result)

    def test_implied_points_interpolation(self):
        """implied_points linearly interpolates within the curve."""
        from draftassist.rankings import implied_points
        curves = {"QB": np.array([300.0, 250.0, 200.0])}
        # rank=1 → 300.0 exactly
        assert abs(implied_points(1, "QB", curves) - 300.0) < 1e-9
        # rank=2 → 250.0 exactly
        assert abs(implied_points(2, "QB", curves) - 250.0) < 1e-9
        # rank=1.5 → midpoint between 300 and 250 = 275.0
        assert abs(implied_points(1.5, "QB", curves) - 275.0) < 1e-9


# ===========================================================================
# 5. next_pick_number — snake draft arithmetic
# ===========================================================================

class TestNextPickNumber:
    """Snake draft: slot 1 of a 4-team draft should get picks 1, 8, 9, 16, ..."""

    def test_slot1_first_pick(self):
        """Slot 1, nothing picked yet → next pick is pick 1."""
        from draftassist.value import next_pick_number
        # current_pick_count=0 means no picks have been made
        assert next_pick_number(0, 1, 4) == 1

    def test_slot1_after_round1(self):
        """
        After 4 picks (round 1 done), slot 1 is at the snake-end of round 2.
        Round 2 is even: slot = num_teams - pos_in_round + 1 = 4 - pos + 1 = 1
        → pos_in_round = 4 → pick = 4+4 = 8.
        """
        from draftassist.value import next_pick_number
        assert next_pick_number(4, 1, 4) == 8

    def test_slot1_after_round2(self):
        """Round 3 is odd: slot = pos_in_round = 1 → pick 9."""
        from draftassist.value import next_pick_number
        assert next_pick_number(8, 1, 4) == 9

    def test_slot4_first_pick(self):
        """Slot 4 of a 4-team draft: first pick is pick 4 (round 1 odd)."""
        from draftassist.value import next_pick_number
        assert next_pick_number(0, 4, 4) == 4

    def test_slot4_after_round1(self):
        """Round 2 even, slot 4: num_teams-pos+1=4 → pos=1 → pick=5."""
        from draftassist.value import next_pick_number
        assert next_pick_number(4, 4, 4) == 5

    def test_none_slot_returns_none(self):
        from draftassist.value import next_pick_number
        assert next_pick_number(0, None, 12) is None


# ===========================================================================
# 6. FLEX-aware slot logic
# ===========================================================================

class TestSlotLogic:

    def test_open_slots_empty_roster(self):
        """An empty roster has all starter slots open."""
        from draftassist.value import open_slots_for_team
        roster = ["QB", "RB", "WR", "FLEX", "BN"]
        slots = open_slots_for_team(Counter(), roster)
        assert slots["QB"] == 1
        assert slots["RB"] == 1
        assert slots["WR"] == 1
        assert slots["FLEX"] == 1

    def test_rb_fills_direct_slot_before_flex(self):
        """One RB on roster fills the direct RB slot, not the FLEX slot."""
        from draftassist.value import open_slots_for_team
        roster = ["QB", "RB", "WR", "FLEX", "BN"]
        slots = open_slots_for_team(Counter({"RB": 1}), roster)
        assert slots.get("RB", 0) == 0   # RB slot filled
        assert slots.get("FLEX", 0) == 1  # FLEX still open

    def test_position_is_needed_direct(self):
        from draftassist.value import position_is_needed
        open_slots = Counter({"QB": 1, "RB": 0})
        assert position_is_needed("QB", open_slots) is True
        assert position_is_needed("RB", open_slots) is False

    def test_rb_needed_via_flex(self):
        """RB needed if FLEX is open even when direct RB slot is filled."""
        from draftassist.value import position_is_needed
        open_slots = Counter({"FLEX": 1})
        assert position_is_needed("RB", open_slots) is True

    def test_idp_needed_via_idp_flex(self):
        from draftassist.value import position_is_needed
        open_slots = Counter({"IDP_FLEX": 1})
        assert position_is_needed("DL", open_slots) is True
        assert position_is_needed("LB", open_slots) is True
        assert position_is_needed("DB", open_slots) is True

    def test_qb_not_needed_via_idp_flex(self):
        from draftassist.value import position_is_needed
        open_slots = Counter({"IDP_FLEX": 1})
        assert position_is_needed("QB", open_slots) is False


# ===========================================================================
# 7. handcuff_bonus
# ===========================================================================

class TestHandcuffBonus:

    def _make_duo(self, starter_risk, starter_por, backup_dco=2, starter_dco=1):
        """Two RBs on the same team."""
        return pd.DataFrame([
            {"player_id": "s1", "position": "RB", "team": "KC",
             "depth_chart_order": float(starter_dco),
             "injury_risk": starter_risk, "por": starter_por,
             "risk_adjusted_por": starter_por * (1 - starter_risk)},
            {"player_id": "b1", "position": "RB", "team": "KC",
             "depth_chart_order": float(backup_dco),
             "injury_risk": 0.15, "por": 20.0,
             "risk_adjusted_por": 20.0 * 0.85},
        ])

    def test_backup_gets_bonus(self):
        """Direct backup gets starter.injury_risk × starter.por × 0.6."""
        from draftassist.value import add_handcuff_bonus, BACKUP_REPLACEMENT_EFFICIENCY
        pool = self._make_duo(starter_risk=0.20, starter_por=100.0)
        result = add_handcuff_bonus(pool)
        expected = 0.20 * 100.0 * BACKUP_REPLACEMENT_EFFICIENCY
        backup = result[result["player_id"] == "b1"].iloc[0]
        assert abs(backup["handcuff_bonus"] - expected) < 1e-9

    def test_starter_gets_no_bonus(self):
        from draftassist.value import add_handcuff_bonus
        pool = self._make_duo(starter_risk=0.20, starter_por=100.0)
        result = add_handcuff_bonus(pool)
        starter = result[result["player_id"] == "s1"].iloc[0]
        assert starter["handcuff_bonus"] == 0.0

    def test_solo_player_gets_no_bonus(self):
        """Single player on a team never gets a handcuff bonus."""
        from draftassist.value import add_handcuff_bonus
        pool = pd.DataFrame([{
            "player_id": "s1", "position": "RB", "team": "KC",
            "depth_chart_order": 1.0,
            "injury_risk": 0.15, "por": 50.0,
            "risk_adjusted_por": 42.5,
        }])
        result = add_handcuff_bonus(pool)
        assert result.iloc[0]["handcuff_bonus"] == 0.0

    def test_draft_value_equals_rav_plus_bonus(self):
        """draft_value = risk_adjusted_por + handcuff_bonus."""
        from draftassist.value import add_handcuff_bonus
        pool = self._make_duo(starter_risk=0.20, starter_por=100.0)
        result = add_handcuff_bonus(pool)
        for _, row in result.iterrows():
            assert abs(row["draft_value"] - (row["risk_adjusted_por"] + row["handcuff_bonus"])) < 1e-9


# ===========================================================================
# 8. survival_probability
# ===========================================================================

class TestSurvivalProbability:

    def test_adp_std_zero_hard_cutoff_gone(self):
        """adp_std=0, ADP ≤ next_pick → probability 0.0 (definitely gone)."""
        from draftassist.value import survival_probability
        assert survival_probability(10, 0, 15) == 0.0

    def test_adp_std_zero_hard_cutoff_safe(self):
        """adp_std=0, ADP > next_pick → probability 1.0 (definitely safe)."""
        from draftassist.value import survival_probability
        assert survival_probability(20, 0, 15) == 1.0

    def test_adp_std_none_behaves_as_zero(self):
        from draftassist.value import survival_probability
        assert survival_probability(10, None, 15) == 0.0
        assert survival_probability(20, None, 15) == 1.0

    def test_symmetry_at_adp_equals_next_pick(self):
        """When adp == next_pick and std > 0, probability should be ~0.5."""
        from draftassist.value import survival_probability
        p = survival_probability(15, 5.0, 15)
        # z=0 → p_gone=0.5 → survival=0.5
        assert abs(p - 0.5) < 1e-6

    def test_further_ahead_means_higher_survival(self):
        """A player ranked well beyond your next pick is more likely to survive."""
        from draftassist.value import survival_probability
        p_close  = survival_probability(16, 5.0, 15)   # ADP just past your pick
        p_far    = survival_probability(50, 5.0, 15)   # ADP well past your pick
        assert p_far > p_close


# ===========================================================================
# 9. utils — match_key, pick_team_key
# ===========================================================================

class TestUtils:

    def test_match_key_abbreviation(self):
        """'J. Gibbs' and 'Jahmyr Gibbs' must produce the same key."""
        from draftassist.utils import match_key
        assert match_key("J. Gibbs") == match_key("Jahmyr Gibbs")

    def test_match_key_suffix_stripped(self):
        from draftassist.utils import match_key
        assert match_key("Calvin Johnson Jr") == match_key("Calvin Johnson")

    def test_match_key_hyphenated_surname(self):
        """Hyphenated surnames are preserved."""
        from draftassist.utils import match_key
        k = match_key("Jaxon Smith-Njigba")
        assert "smith-njigba" in k

    def test_match_key_null_returns_empty(self):
        from draftassist.utils import match_key
        assert match_key(None) == ""
        assert match_key(float("nan")) == ""

    def test_pick_team_key_prefers_roster_id(self):
        from draftassist.utils import pick_team_key
        p = {"roster_id": 3, "draft_slot": 7}
        assert pick_team_key(p) == 3

    def test_pick_team_key_falls_back_to_draft_slot(self):
        from draftassist.utils import pick_team_key
        p = {"roster_id": None, "draft_slot": 7}
        assert pick_team_key(p) == 7

    def test_pick_team_key_missing_both_returns_none(self):
        from draftassist.utils import pick_team_key
        assert pick_team_key({}) is None


# ===========================================================================
# 10. Regression — full pipeline reproduces baseline_board.csv
# ===========================================================================

class TestFullPipelineRegression:
    """
    Runs the complete package pipeline and compares every numeric column
    against tests/fixtures/baseline_board.csv.  Fails with a diff table if
    any value differs by more than 1e-6.
    """

    BASELINE = Path(__file__).parent / "fixtures" / "baseline_board.csv"
    LEAGUE_ID    = "1312149399605891072"
    DRAFT_ID     = "1312149399610073088"
    CACHE_DIR    = Path(__file__).parent.parent / "sleeper_cache"
    RANKINGS_DIR = Path(__file__).parent.parent / "rankings"

    RANKING_SOURCES = {
        "FantasyPros_2026_Draft_ALL_Rankings.csv": 0.40,
        "rotoballer-Overall-half-ppr-stats-rankings.csv": 0.30,
        "rotoballer-Overall-idp-stats-rankings.csv": 0.30,
        "draftsharks_offense_half_ppr.csv": 0.30,
        "draftsharks_idp_half_ppr.csv": 0.30,
    }

    @pytest.fixture(scope="class")
    @classmethod
    def pool(cls):
        """Run the full pipeline once per test class and cache the result."""
        from draftassist.data import (
            get_draft_info, get_league,
            roster_positions_from_draft_settings,
            get_all_players, build_players_df,
        )
        from draftassist.rankings import (
            load_all_sources, build_injury_prob_lookup, build_bye_lookup,
            blend_rankings,
        )
        from draftassist.value import (
            compute_por, load_injury_overrides,
            estimate_injury_risk, add_handcuff_bonus,
        )
        from draftassist.rankings import load_adp
        from draftassist.utils import match_key

        draft_info = get_draft_info(cls.DRAFT_ID)
        has_real_league = bool(draft_info.get("league_id"))
        league = None
        if has_real_league:
            try:
                league = get_league(draft_info["league_id"])
            except Exception:
                has_real_league = False

        if has_real_league and league:
            roster_positions = league["roster_positions"]
            num_teams = league["total_rosters"]
        else:
            settings = draft_info["settings"]
            roster_positions = roster_positions_from_draft_settings(settings)
            num_teams = settings["teams"]

        starter_counts = Counter(p for p in roster_positions if p != "BN")
        players_df = build_players_df(get_all_players(cache_dir=cls.CACHE_DIR))

        loaded_sources, points_curves, _ = load_all_sources(
            cls.RANKING_SOURCES, cls.RANKINGS_DIR
        )
        injury_prob_lookup = build_injury_prob_lookup(loaded_sources)
        bye_lookup = build_bye_lookup(loaded_sources)

        blended = blend_rankings(loaded_sources) if loaded_sources else pd.DataFrame(
            columns=["match_key", "name", "position", "team", "blended_points", "n_sources"]
        )

        players_df["match_key"] = players_df["name"].apply(match_key)
        has_team = blended["team"].notna()
        mwt = blended[has_team].merge(
            players_df, on=["match_key", "position", "team"],
            how="left", suffixes=("_rank", "_sleeper")
        )
        mnt = blended[~has_team].drop(columns=["team"]).merge(
            players_df, on=["match_key", "position"],
            how="left", suffixes=("_rank", "_sleeper")
        )
        p = pd.concat([mwt, mnt], ignore_index=True)
        p = p.dropna(subset=["player_id"]).reset_index(drop=True)
        dupes = p.groupby(["match_key", "position", "team"])["player_id"].nunique()
        if len(dupes[dupes > 1]):
            p = (
                p.sort_values("depth_chart_order", na_position="last")
                .drop_duplicates(subset=["match_key", "position", "team"], keep="first")
                .reset_index(drop=True)
            )
        p["bye"] = p.apply(lambda r: bye_lookup.get((r["match_key"], r["position"])), axis=1)

        p = compute_por(p, starter_counts, num_teams, roster_positions)
        injury_overrides = load_injury_overrides(cls.RANKINGS_DIR)
        p["injury_risk"] = p.apply(
            lambda r: estimate_injury_risk(r, injury_prob_lookup, injury_overrides), axis=1
        )
        p["risk_adjusted_por"] = p["por"] * (1 - p["injury_risk"])
        p = add_handcuff_bonus(p)

        adp_df = load_adp(cls.RANKINGS_DIR)
        if adp_df is not None:
            p = p.merge(adp_df, on=["match_key", "position"], how="left")
            p = p.drop_duplicates(subset=["player_id"], keep="first")
        else:
            p["adp"] = np.nan
            p["adp_std"] = np.nan

        return p

    def test_row_count_matches(self, pool):
        baseline = pd.read_csv(self.BASELINE)
        assert len(pool) == len(baseline), (
            f"Row count mismatch: package={len(pool)}, baseline={len(baseline)}"
        )

    @pytest.mark.parametrize("col", [
        "blended_points", "pos_rank", "replacement_points", "por",
        "injury_risk", "risk_adjusted_por", "handcuff_bonus", "draft_value",
    ])
    def test_column_matches_baseline(self, pool, col):
        baseline = pd.read_csv(self.BASELINE)
        merged = pool.merge(
            baseline[["player_id", col]], on="player_id",
            suffixes=("_pkg", "_base"), how="inner",
        )
        delta = (
            pd.to_numeric(merged[f"{col}_pkg"], errors="coerce")
            - pd.to_numeric(merged[f"{col}_base"], errors="coerce")
        ).abs()
        bad = merged[delta > 1e-6]
        if len(bad):
            rows = []
            for _, r in bad.iterrows():
                rows.append(
                    f"  {r.get('name_rank', r['player_id'])} ({r.get('position_pkg', '?')}): "
                    f"pkg={r[f'{col}_pkg']:.6f}  base={r[f'{col}_base']:.6f}  "
                    f"Δ={delta[r.name]:.2e}"
                )
            pytest.fail(f"{col}: {len(bad)} row(s) differ:\n" + "\n".join(rows))


# ===========================================================================
# 11. dynamic_replacement_value — both branches
# ===========================================================================

class TestDynamicReplacementValue:
    """Covers both the real-ADP path and the num_teams-1 fallback."""

    def _make_available(self):
        """Three-player RB pool with ADP data."""
        return pd.DataFrame([
            {"player_id": "p1", "position": "RB", "draft_value": 50.0, "adp": 5.0},
            {"player_id": "p2", "position": "RB", "draft_value": 30.0, "adp": 12.0},
            {"player_id": "p3", "position": "RB", "draft_value": 10.0, "adp": 20.0},
        ])

    def test_real_adp_path(self):
        """
        next_pick=10, ADP≤10 players = {Alice(adp=5)} → k=1.
        Candidate is p1 at rank 0 → replacement_rank=1 → draft_value=30.0.
        """
        from draftassist.value import dynamic_replacement_value
        avail = self._make_available()
        candidate = avail.iloc[0]   # p1, dv=50, adp=5
        val, k, is_real = dynamic_replacement_value(candidate, avail, 10, 4)
        assert is_real is True
        assert k == 1
        assert abs(val - 30.0) < 1e-9

    def test_fallback_no_adp(self):
        """
        No ADP data → k = num_teams-1 = 3.
        Pool has 3 players; candidate_rank=0, replacement_rank=3 ≥ len(3) → value=0.0.
        """
        from draftassist.value import dynamic_replacement_value
        avail = pd.DataFrame([
            {"player_id": "p1", "position": "DB", "draft_value": 50.0, "adp": float("nan")},
            {"player_id": "p2", "position": "DB", "draft_value": 30.0, "adp": float("nan")},
            {"player_id": "p3", "position": "DB", "draft_value": 10.0, "adp": float("nan")},
        ])
        candidate = avail.iloc[0]
        val, k, is_real = dynamic_replacement_value(candidate, avail, 10, 4)
        assert is_real is False
        assert k == 3   # num_teams - 1
        assert abs(val - 0.0) < 1e-9  # replacement_rank=3 ≥ len(3) → floor

    def test_fallback_next_pick_none(self):
        """next_pick_num=None also triggers the fallback."""
        from draftassist.value import dynamic_replacement_value
        avail = self._make_available()
        candidate = avail.iloc[0]
        val, k, is_real = dynamic_replacement_value(candidate, avail, None, 4)
        assert is_real is False
        assert k == 3

    def test_replacement_within_pool(self):
        """With a large pool, replacement falls within the pool (not the floor)."""
        from draftassist.value import dynamic_replacement_value
        avail = pd.DataFrame([
            {"player_id": f"p{i}", "position": "RB",
             "draft_value": float(100 - i * 10), "adp": float(i + 1)}
            for i in range(10)
        ])
        candidate = avail.iloc[0]   # p0, adp=1
        # next_pick=3: ADP≤3 → {p0(1), p1(2), p2(3)} → k=3
        # candidate_rank=0, replacement_rank=3 → draft_value = 100-30 = 70
        val, k, is_real = dynamic_replacement_value(candidate, avail, 3, 12)
        assert is_real is True
        assert k == 3
        assert abs(val - 70.0) < 1e-9


# ===========================================================================
# 12. timing_value
# ===========================================================================

class TestTimingValue:

    def _pool_with_adp(self):
        return pd.DataFrame([
            {"player_id": "p1", "position": "RB", "draft_value": 50.0, "adp": 5.0,  "adp_std": 0.0},
            {"player_id": "p2", "position": "RB", "draft_value": 30.0, "adp": 12.0, "adp_std": 0.0},
        ])

    def test_no_adp_returns_baseline(self):
        """Missing ADP → baseline only, no premium."""
        from draftassist.value import timing_value
        avail = self._pool_with_adp()
        # Set adp to NaN on candidate
        candidate = avail.iloc[0].copy()
        candidate["adp"] = float("nan")
        val, k, is_real = timing_value(candidate, avail, 10, 4)
        assert abs(val - 50.0) < 1e-9
        assert k is None
        assert is_real is False

    def test_next_pick_none_returns_baseline(self):
        """next_pick_num=None → baseline only."""
        from draftassist.value import timing_value
        avail = self._pool_with_adp()
        candidate = avail.iloc[0]
        val, k, is_real = timing_value(candidate, avail, None, 4)
        assert abs(val - 50.0) < 1e-9

    def test_urgency_premium_added_when_gone(self):
        """
        adp=5, adp_std=0, next_pick=10 → adp≤next_pick → survival=0 → prob_gone=1.
        dynamic_replacement_value: ADP≤10 → {p1(5)} → k=1; candidate_rank=0;
        replacement_rank=1 → draft_value=30.
        urgency_premium = 1.0 * (50 - 30) = 20 → total = 70.
        """
        from draftassist.value import timing_value
        avail = self._pool_with_adp()
        candidate = avail.iloc[0]   # dv=50, adp=5, adp_std=0
        val, k, is_real = timing_value(candidate, avail, 10, 4)
        assert abs(val - 70.0) < 1e-9


# ===========================================================================
# 13. injury_chain_value
# ===========================================================================

class TestInjuryChainValue:

    def test_chain_product_of_upstream_risks(self):
        """
        Two RBs on my roster: risk=0.20 and risk=0.15.
        chain_prob = 0.20 * 0.15 = 0.03.
        value = 0.03 * draft_value * 0.6.
        """
        from draftassist.value import injury_chain_value, BACKUP_REPLACEMENT_EFFICIENCY
        my_players = pd.DataFrame([
            {"player_id": "s1", "position": "RB"},
            {"player_id": "s2", "position": "RB"},
        ])
        pool = pd.DataFrame([
            {"player_id": "s1", "position": "RB", "injury_risk": 0.20, "draft_value": 60.0},
            {"player_id": "s2", "position": "RB", "injury_risk": 0.15, "draft_value": 40.0},
            {"player_id": "c1", "position": "RB", "injury_risk": 0.10, "draft_value": 20.0},
        ])
        candidate = pool[pool["player_id"] == "c1"].iloc[0]
        value, chain_prob = injury_chain_value(candidate, my_players, pool)
        expected_chain = 0.20 * 0.15
        expected_value = expected_chain * 20.0 * BACKUP_REPLACEMENT_EFFICIENCY
        assert abs(chain_prob - expected_chain) < 1e-9
        assert abs(value - expected_value) < 1e-9

    def test_no_same_position_on_roster_chain_one(self):
        """No same-position players → chain_prob=1.0 (empty product)."""
        from draftassist.value import injury_chain_value, BACKUP_REPLACEMENT_EFFICIENCY
        my_players = pd.DataFrame([{"player_id": "q1", "position": "QB"}])
        pool = pd.DataFrame([
            {"player_id": "q1", "position": "QB", "injury_risk": 0.07, "draft_value": 100.0},
            {"player_id": "r1", "position": "RB", "injury_risk": 0.15, "draft_value": 50.0},
        ])
        candidate = pool[pool["player_id"] == "r1"].iloc[0]
        value, chain_prob = injury_chain_value(candidate, my_players, pool)
        assert abs(chain_prob - 1.0) < 1e-9
        assert abs(value - 50.0 * BACKUP_REPLACEMENT_EFFICIENCY) < 1e-9

    def test_candidate_own_risk_does_not_affect_chain(self):
        """The candidate's own injury_risk must NOT appear in chain_prob."""
        from draftassist.value import injury_chain_value
        my_players = pd.DataFrame([{"player_id": "s1", "position": "RB"}])
        pool = pd.DataFrame([
            {"player_id": "s1", "position": "RB", "injury_risk": 0.20, "draft_value": 60.0},
            {"player_id": "c1", "position": "RB", "injury_risk": 0.90, "draft_value": 20.0},
        ])
        candidate = pool[pool["player_id"] == "c1"].iloc[0]
        _, chain_prob = injury_chain_value(candidate, my_players, pool)
        # chain_prob should be 0.20 (only s1's risk), not 0.20 * 0.90
        assert abs(chain_prob - 0.20) < 1e-9


# ===========================================================================
# 14. teams_needing_position and trade_value_for_player
# ===========================================================================

class TestTradeValue:

    ROSTER = ["QB", "RB", "WR", "FLEX", "BN"]

    def test_teams_needing_counts_correctly(self):
        """
        4 teams, each with an empty roster → all 4 have open RB slot.
        exclude_roster_id=1 → 3 teams needing.
        """
        from draftassist.value import teams_needing_position
        needing = teams_needing_position("RB", {}, self.ROSTER, 4, exclude_roster_id=1)
        # 4 teams minus excluded=1 → 3 teams with empty roster, all need RB
        assert needing == 3

    def test_teams_needing_excludes_own_team(self):
        """teams_needing_position excludes the calling team's roster_id."""
        from draftassist.value import teams_needing_position
        # All 4 teams fully stocked with RBs: 2 RBs each fills QB+RB+FLEX needs
        full = Counter({"RB": 4})
        team_counts = {1: full, 2: full, 3: full, 4: full}
        needing = teams_needing_position("RB", team_counts, self.ROSTER, 4, exclude_roster_id=1)
        assert needing == 0

    def test_trade_value_when_enough_teams_need(self):
        """
        ≥2 teams need RB → trade_value = 0.80 * por.
        """
        from draftassist.value import trade_value_for_player
        row = pd.Series({"position": "RB", "por": 50.0})
        val = trade_value_for_player(row, {}, self.ROSTER, 4, my_team_key=1)
        # 3 other teams need RB → ≥2 → 0.80 * 50 = 40.0
        assert abs(val - 40.0) < 1e-9

    def test_trade_value_zero_when_fewer_than_2_need(self):
        """Fewer than 2 teams need the position → trade_value = 0."""
        from draftassist.value import trade_value_for_player
        # Fill all teams' RB slots
        full = Counter({"RB": 4, "QB": 4, "WR": 4})
        team_counts = {1: full, 2: full, 3: full, 4: full}
        row = pd.Series({"position": "RB", "por": 50.0})
        val = trade_value_for_player(row, team_counts, self.ROSTER, 4, my_team_key=1)
        assert val == 0.0


# ===========================================================================
# 15. load_injury_overrides — file-exists branch
# ===========================================================================

class TestLoadInjuryOverrides:

    def test_returns_empty_when_no_file(self, tmp_path):
        from draftassist.value import load_injury_overrides
        result = load_injury_overrides(tmp_path)
        assert result == {}

    def test_reads_overrides_from_file(self, tmp_path):
        """Name→match_key mapping with risk values loaded from CSV."""
        from draftassist.value import load_injury_overrides
        from draftassist.utils import match_key
        csv = tmp_path / "injury_risk_overrides.csv"
        csv.write_text("name,risk\nJohn Doe,0.25\nJane Roe,0.40\n")
        result = load_injury_overrides(tmp_path)
        assert result[match_key("John Doe")] == pytest.approx(0.25)
        assert result[match_key("Jane Roe")] == pytest.approx(0.40)


# ===========================================================================
# 16. load_all_sources — proxy fallback and skip-missing branches
# ===========================================================================

class TestLoadAllSources:

    def test_skip_missing_file(self, tmp_path, capsys):
        """A source file that doesn't exist is silently skipped."""
        from draftassist.rankings import load_all_sources
        sources = {"nonexistent.csv": 0.5}
        loaded, curves, any_idp = load_all_sources(sources, tmp_path)
        assert loaded == {}
        captured = capsys.readouterr()
        assert "skip" in captured.out

    def test_proxy_fallback_when_no_points_source(self, tmp_path):
        """
        A source with ranks but no points column for a position with no other
        source → points filled by proxy_points.
        DL rank=1 of 3 → proxy = 100.0; rank=3 → proxy = 0.0.
        """
        from draftassist.rankings import load_all_sources
        import io, csv as csv_mod

        # Write a minimal CSV with rank/name/pos but no pts column
        rows = [
            ["name", "rank", "pos"],
            ["A Player", "1", "DL"],
            ["B Player", "2", "DL"],
            ["C Player", "3", "DL"],
        ]
        path = tmp_path / "test_idp.csv"
        with open(path, "w", newline="") as f:
            csv_mod.writer(f).writerows(rows)

        sources = {"test_idp.csv": 1.0}
        loaded, curves, any_idp = load_all_sources(sources, tmp_path)
        df, _ = loaded["test_idp.csv"]
        pts = dict(zip(df["name"].tolist(), df["points"].tolist()))
        assert abs(pts["A Player"] - 100.0) < 1e-9
        assert abs(pts["C Player"] -   0.0) < 1e-9

    def test_idp_missing_warning_printed(self, tmp_path, capsys):
        """When no IDP source exists, the diagnostic warning is printed."""
        from draftassist.rankings import load_all_sources
        import csv as csv_mod

        # Offense-only source — no DL/LB/DB
        rows = [["name", "rank", "pos", "pts"],
                ["Player A", "1", "QB", "300"]]
        path = tmp_path / "off.csv"
        with open(path, "w", newline="") as f:
            csv_mod.writer(f).writerows(rows)

        load_all_sources({"off.csv": 1.0}, tmp_path)
        captured = capsys.readouterr()
        assert "No ranking source currently covers" in captured.out


# ===========================================================================
# 17. utils — single-token name (line 117)
# ===========================================================================

class TestMatchKeySingleToken:

    def test_single_token_name(self):
        """A one-word name (e.g. 'Ronaldo') returns that word lowercased."""
        from draftassist.utils import match_key
        assert match_key("Ronaldo") == "ronaldo"

    def test_single_token_after_suffix_strip(self):
        """'Johnson Jr' → strip 'jr' → one token 'johnson' → 'johnson'."""
        from draftassist.utils import match_key
        assert match_key("Johnson Jr") == "johnson"


# ===========================================================================
# 18. Trade tool — position selection (regression for alphabetical tie-break bug)
# ===========================================================================

class TestSuggestTradesPositionSelection:
    """
    Regression test for the bug in suggest_trades where give_positions[0]
    is chosen after sorted(), picking alphabetically (DB < WR) rather than
    by trade value.

    Scenario
    --------
    My team has surplus at both DB (best value 20) and WR (best value 80).
    The trade partner needs both positions and has surplus RB that my team
    needs.  The correct suggestion is to give WR (80 >> 20).  The current
    code gives DB because "DB" < "WR" alphabetically.
    """

    @pytest.fixture()
    def trade_fixture(self):
        from draftassist.inseason import suggest_trades

        # roster_positions: 2 WR starters, 1 DB starter, 2 RB starters, 4 bench
        roster_positions = ["WR", "WR", "DB", "RB", "RB", "BN", "BN", "BN", "BN"]
        starter_counts = Counter({"WR": 2, "DB": 1, "RB": 2})

        # Full pool — both rosters combined so league medians are realistic
        pool = pd.DataFrame([
            # --- my team (roster_id=1) ---
            # DB: 1 direct slot, 3 players → surplus (2 bench > 0)
            {"player_id": "m_db1", "position": "DB", "draft_value": 20.0, "name_rank": "DB Star"},
            {"player_id": "m_db2", "position": "DB", "draft_value": 15.0, "name_rank": "DB Bench1"},
            {"player_id": "m_db3", "position": "DB", "draft_value": 10.0, "name_rank": "DB Bench2"},
            # WR: 2 direct slots, 4 players → surplus (2 bench > 0); best is 80
            {"player_id": "m_wr1", "position": "WR", "draft_value": 80.0, "name_rank": "WR Star1"},
            {"player_id": "m_wr2", "position": "WR", "draft_value": 75.0, "name_rank": "WR Star2"},
            {"player_id": "m_wr3", "position": "WR", "draft_value": 60.0, "name_rank": "WR Bench1"},
            {"player_id": "m_wr4", "position": "WR", "draft_value": 50.0, "name_rank": "WR Bench2"},
            # RB: 2 direct slots, only 1 player → exposed (need)
            {"player_id": "m_rb1", "position": "RB", "draft_value": 10.0, "name_rank": "RB Weak"},
            # --- partner (roster_id=2) ---
            # DB: 1 direct slot, 0 players → exposed (need)
            # WR: 2 direct slots, 0 players → exposed (need)
            # RB: 2 direct slots, 4 players → surplus (2 bench > 0)
            {"player_id": "t_rb1", "position": "RB", "draft_value": 70.0, "name_rank": "RB Star1"},
            {"player_id": "t_rb2", "position": "RB", "draft_value": 65.0, "name_rank": "RB Star2"},
            {"player_id": "t_rb3", "position": "RB", "draft_value": 55.0, "name_rank": "RB Bench1"},
            {"player_id": "t_rb4", "position": "RB", "draft_value": 45.0, "name_rank": "RB Bench2"},
        ])

        rosters = [
            {"roster_id": 1, "players": [
                "m_db1", "m_db2", "m_db3",
                "m_wr1", "m_wr2", "m_wr3", "m_wr4",
                "m_rb1",
            ]},
            {"roster_id": 2, "players": ["t_rb1", "t_rb2", "t_rb3", "t_rb4"]},
        ]

        return suggest_trades, pool, rosters, roster_positions, starter_counts

    def test_wr_trade_proposed_over_db(self, trade_fixture):
        """When surplus exists at both DB and WR and WR is worth 4× more,
        the suggested give position must be WR, not DB."""
        suggest_trades, pool, rosters, roster_positions, starter_counts = trade_fixture

        result = suggest_trades(
            my_roster_id=1,
            rosters=rosters,
            pool=pool,
            roster_positions=roster_positions,
            starter_counts=starter_counts,
        )

        assert not result.empty, "Expected at least one trade proposal"
        assert result.iloc[0]["give_position"] == "WR", (
            f"Expected give_position='WR' (draft_value 80 >> DB draft_value 20) "
            f"but got '{result.iloc[0]['give_position']}'. "
            "This is the alphabetical tie-break bug: sorted(['DB','WR'])[0] == 'DB'."
        )
