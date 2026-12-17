# Explanation Evaluation

**Date:** 2026-12-16  **Model:** `ibm/granite-4-h-small`  **Prompt version:** `v1.2`  **Players evaluated:** 39  **Elapsed:** 15.8 s

## Summary

| Metric | Value |
|--------|-------|
| Total players evaluated | 39 |
| Source: granite | 13 |
| Source: template | 26 |
| Reason: near_tie | 26 |
| Reason: ok | 13 |
| Granite model calls | 13 (including rejected) |
| Passed grounding | 13/13 (100%) |
| Rejected by guardrail | 0 |
| Avg explanation length (words) | 28.8 |
| Granite replies with >4 numbers | 0/13 |
| Soft flag: 'significant' | 3 |
| Soft flag: 'current round' | 2 |
| Soft flag: 'minimal' | 1 |

**Near-tie threshold: 2% (kept after sensitivity check).** Reason: draft values are blended from several projection sources whose disagreement routinely exceeds 1–2%, so gaps under 2% aren't a meaningful basis for a recommendation; above 2% the near-tie count barely changes (25 → 27 at 3%), so 2% sits at the edge of the clustered range. Trade-off accepted: the tool abstains on ~2/3 of picks deep in the board. (Sensitivity table counts 25 at 2% vs 26 in the live run, likely one pick on the rounding boundary.)

### Near-tie sensitivity

| Threshold | Near-tie count | Near-tie rate |
|-----------|---------------|---------------|
| 0.5% | 10 | 26% |
| 1.0% | 17 | 44% |
| 2.0% | 25 | 64% |
| 3.0% | 27 | 69% |

## Per-player results

| Rank | Player | Pos | DV | Best alternative | Source | Reason | Grounded | Soft flags | Explanation |
|------|--------|-----|----|-----------------|--------|--------|----------|------------|-------------|
| 1 | J. Gibbs | RB | 240.6 | C. McCaffrey | granite | ok | yes | 0 | J. Gibbs is recommended over C. McCaffrey because he has a higher draft value (240.6 vs 205.2) and a lower injury risk (0.14 vs 0.21). |
| 2 | C. McCaffrey | RB | 205.2 | J. Taylor | granite | ok | yes | 1 | C. McCaffrey is recommended over J. Taylor because he has a higher draft value (205.2 vs 190.9), which makes him a better choice for your team's needs. While J. Taylor has a lower injury risk (0.11 vs 0.21), the difference in draft value is more significant for your current roster needs, which include two RB slots. |
| 3 | J. Taylor | RB | 190.9 | A. Jeanty | granite | ok | yes | 0 | J. Taylor is recommended over A. Jeanty because he has a higher draft value (190.9 vs 186.6) and a lower injury risk (0.11 vs 0.12). |
| 4 | A. Jeanty | RB | 186.6 | B. Robinson | granite | ok | yes | 2 | A. Jeanty is recommended over B. Robinson because he has a higher draft value (186.6 vs 171.3), which makes him a more valuable pick in the current round. While B. Robinson has a slightly lower injury risk (0.09 vs 0.12), the difference in draft value is more significant for this selection. |
| 5 | B. Robinson | RB | 171.3 | D. Achane | template | near_tie | yes | 0 | Too close to call: B. Robinson and D. Achane have nearly equal draft value (171.3 vs 171.3); decide on roster fit or preference. |
| 6 | D. Achane | RB | 171.3 | P. Nacua | template | near_tie | yes | 0 | Too close to call: D. Achane and P. Nacua have nearly equal draft value (171.3 vs 170.8); decide on roster fit or preference. |
| 7 | P. Nacua | WR | 170.8 | J. Chase | template | near_tie | yes | 0 | Too close to call: P. Nacua and J. Chase have nearly equal draft value (170.8 vs 170.3); decide on roster fit or preference. |
| 8 | J. Chase | WR | 170.3 | C. Brown | granite | ok | yes | 0 | J. Chase is recommended over C. Brown because he has a higher draft value (170.3 vs 164.7) and a lower injury risk (0.09 vs 0.13). |
| 9 | C. Brown | RB | 164.7 | S. Barkley | granite | ok | yes | 1 | C. Brown is recommended over S. Barkley because he has a higher draft value (164.7 vs 151.2), which makes him a better choice for your team's needs at this stage. While S. Barkley has a slightly lower injury risk (0.11 vs 0.13), the difference is minimal, and C. Brown's superior draft value makes him the more valuable pick for your roster. |
| 10 | S. Barkley | RB | 151.2 | J. Cook III | template | near_tie | yes | 0 | Too close to call: S. Barkley and J. Cook III have nearly equal draft value (151.2 vs 148.7); decide on roster fit or preference. |
| 11 | J. Cook III | RB | 148.7 | D. Henry | template | near_tie | yes | 0 | Too close to call: J. Cook III and D. Henry have nearly equal draft value (148.7 vs 147.3); decide on roster fit or preference. |
| 12 | D. Henry | RB | 147.3 | J. Smith-Njigba | granite | ok | yes | 1 | D. Henry is recommended over J. Smith-Njigba because he has a higher draft value (147.3 vs 132.0), which makes him a more valuable pick in the current round. While J. Smith-Njigba has a lower injury risk (0.09 vs 0.11), the difference in draft value outweighs the slight advantage in durability, making Henry the better choice for your roster needs. |
| 13 | J. Smith-Njigba | WR | 132.0 | K. Walker III | granite | ok | yes | 0 | J. Smith-Njigba is recommended over K. Walker III because he has a higher draft value (132.0 compared to 127.5) and a lower injury risk (0.09 compared to 0.11). |
| 14 | K. Walker III | RB | 127.5 | J. Love | granite | ok | yes | 0 | K. Walker III is recommended over J. Love because he has a higher draft value (127.5 vs 120.0) and a lower injury risk (0.11 vs 0.14). |
| 15 | J. Love | RB | 120.0 | K. Williams | template | near_tie | yes | 0 | Too close to call: J. Love and K. Williams have nearly equal draft value (120.0 vs 119.3); decide on roster fit or preference. |
| 16 | K. Williams | RB | 119.3 | A. St. Brown | template | near_tie | yes | 0 | Too close to call: K. Williams and A. St. Brown have nearly equal draft value (119.3 vs 118.8); decide on roster fit or preference. |
| 17 | A. St. Brown | WR | 118.8 | J. Jacobs | template | near_tie | yes | 0 | Too close to call: A. St. Brown and J. Jacobs have nearly equal draft value (118.8 vs 117.5); decide on roster fit or preference. |
| 18 | J. Jacobs | RB | 117.5 | Kenneth Gainwell | template | near_tie | yes | 0 | Too close to call: J. Jacobs and Kenneth Gainwell have nearly equal draft value (117.5 vs 115.3); decide on roster fit or preference. |
| 19 | Kenneth Gainwell | RB | 115.3 | J. Williams | template | near_tie | yes | 0 | Too close to call: Kenneth Gainwell and J. Williams have nearly equal draft value (115.3 vs 114.4); decide on roster fit or preference. |
| 20 | J. Williams | RB | 114.4 | B. Hall | granite | ok | yes | 0 | J. Williams is recommended over B. Hall because he has a higher draft value (114.4 vs 108.5) and a lower injury risk (0.12 vs 0.15). With your team needing RBs, J. Williams' stronger draft position and durability make him the better choice. |
| 21 | B. Hall | RB | 108.5 | T. Etienne Jr. | template | near_tie | yes | 0 | Too close to call: B. Hall and T. Etienne Jr. have nearly equal draft value (108.5 vs 108.4); decide on roster fit or preference. |
| 22 | T. Etienne Jr. | RB | 108.4 | Matthew Stafford | granite | ok | yes | 1 | T. Etienne Jr. is recommended over Matthew Stafford because he has a higher draft value (108.4 vs 102.3), which makes him a more valuable pick for your team. While Matthew Stafford has a lower injury risk (0.07 vs 0.13), the difference in draft value is more significant for your roster needs, which include both RB and QB positions. |
| 23 | Matthew Stafford | QB | 102.3 | B. Irving | template | near_tie | yes | 0 | Too close to call: Matthew Stafford and B. Irving have nearly equal draft value (102.3 vs 100.4); decide on roster fit or preference. |
| 24 | B. Irving | RB | 100.4 | N. Collins | template | near_tie | yes | 0 | Too close to call: B. Irving and N. Collins have nearly equal draft value (100.4 vs 99.1); decide on roster fit or preference. |
| 25 | N. Collins | WR | 99.1 | C. Olave | granite | ok | yes | 0 | N. Collins is recommended over C. Olave because Collins has a higher draft value (99.1 compared to 96.5) and a lower injury risk (0.11 compared to 0.14). These factors make Collins the stronger choice for your roster needs. |
| 26 | C. Olave | WR | 96.5 | J. Allen | template | near_tie | yes | 0 | Too close to call: C. Olave and J. Allen have nearly equal draft value (96.5 vs 95.4); decide on roster fit or preference. |
| 27 | J. Allen | QB | 95.4 | J. Jefferson | template | near_tie | yes | 0 | Too close to call: J. Allen and J. Jefferson have nearly equal draft value (95.4 vs 94.7); decide on roster fit or preference. |
| 28 | J. Jefferson | WR | 94.7 | T. McBride | template | near_tie | yes | 0 | Too close to call: J. Jefferson and T. McBride have nearly equal draft value (94.7 vs 94.3); decide on roster fit or preference. |
| 29 | T. McBride | TE | 94.3 | A.J. Brown | template | near_tie | yes | 0 | Too close to call: T. McBride and A.J. Brown have nearly equal draft value (94.3 vs 94.2); decide on roster fit or preference. |
| 30 | A.J. Brown | WR | 94.2 | C. Lamb | template | near_tie | yes | 0 | Too close to call: A.J. Brown and C. Lamb have nearly equal draft value (94.2 vs 92.9); decide on roster fit or preference. |
| 35 | Will Anderson Jr. | DL | 87.9 | R. Dowdle | granite | ok | yes | 0 | Will Anderson Jr. is recommended over R. Dowdle because he has a higher draft value (87.9 vs 84.8) and a lower injury risk (0.07 vs 0.1). |
| 38 | Aidan Hutchinson | DL | 82.3 | Woody Marks | template | near_tie | yes | 0 | Too close to call: Aidan Hutchinson and Woody Marks have nearly equal draft value (82.3 vs 81.7); decide on roster fit or preference. |
| 67 | Yaya Diaby | DL | 59.0 | T. Henderson | template | near_tie | yes | 0 | Too close to call: Yaya Diaby and T. Henderson have nearly equal draft value (59.0 vs 58.9); decide on roster fit or preference. |
| 78 | Cedric Gray | LB | 52.7 | Abdul Carter | template | near_tie | yes | 0 | Too close to call: Cedric Gray and Abdul Carter have nearly equal draft value (52.7 vs 51.9); decide on roster fit or preference. |
| 85 | Jack Campbell | LB | 48.3 | C. Sutton | template | near_tie | yes | 0 | Too close to call: Jack Campbell and C. Sutton have nearly equal draft value (48.3 vs 48.3); decide on roster fit or preference. |
| 89 | Carson Schwesinger | LB | 46.9 | Jordan Davis | template | near_tie | yes | 0 | Too close to call: Carson Schwesinger and Jordan Davis have nearly equal draft value (46.9 vs 46.5); decide on roster fit or preference. |
| 128 | Alohi Gilman | DB | 33.8 | Kimani Vidal | template | near_tie | yes | 0 | Too close to call: Alohi Gilman and Kimani Vidal have nearly equal draft value (33.8 vs 33.7); decide on roster fit or preference. |
| 135 | Malachi Moore | DB | 31.8 | Daniel Jones | template | near_tie | yes | 0 | Too close to call: Malachi Moore and Daniel Jones have nearly equal draft value (31.8 vs 31.5); decide on roster fit or preference. |
| 137 | Shavon Revel Jr. | DB | 30.9 | Evan Williams | template | near_tie | yes | 0 | Too close to call: Shavon Revel Jr. and Evan Williams have nearly equal draft value (30.9 vs 30.9); decide on roster fit or preference. |

## Human review

Ten rows selected for manual verification (includes ≥2 IDP, ≥2 near_tie; no grounding_failed rows in this run).
Numbers and direction verified against the per-player table by Claude (claude.ai); football sense and tone reviewed by Aaron Festinger.

| # | Rank | Player | Pos | Source | Reason | Grounded | Numbers correct? | Direction correct? | Tone appropriate? | Notes |
|---|------|--------|-----|--------|--------|----------|-----------------|-------------------|-------------------|-------|
| 1 | 1 | J. Gibbs | RB | granite | ok | yes | ✓ | ✓ | OK | Clean: DV 240.6 > 205.2; injury 0.14 < 0.21 |
| 2 | 2 | C. McCaffrey | RB | granite | ok | yes | ✓ | ✓ | OK | Soft flag "significant"; Taylor's lower injury risk correctly attributed |
| 3 | 4 | A. Jeanty | RB | granite | ok | yes | ✓ | ✓ | OK | Soft flags "current round", "significant" (context not in facts) |
| 4 | 5 | B. Robinson | RB | template | near_tie | yes | ✓ | n/a | OK | 0% gap (171.3 vs 171.3); correct abstain |
| 5 | 6 | D. Achane | RB | template | near_tie | yes | ✓ | n/a | OK | 0.3% gap; correct abstain |
| 6 | 9 | C. Brown | RB | granite | ok | yes | ✓ | ✓ | OK | Soft flag "minimal"; "at this stage" not caught by phrase list |
| 7 | 12 | D. Henry | RB | granite | ok | yes | ✓ | ✓ | OK | Soft flag "current round" |
| 8 | 22 | T. Etienne Jr. | RB | granite | ok | yes | ✓ | ✓ | OK | Previously a false alarm ("Jr." split bug); now passes correctly |
| 9 | 35 | Will Anderson Jr. | DL | granite | ok | yes | ✓ | ✓ | OK | IDP vs RB comparison; valid since draft value is cross-positional. Previously a false alarm |
| 10 | 38 | Aidan Hutchinson | DL | template | near_tie | yes | ✓ | n/a | OK | 0.7% gap; correct abstain |

**Overall verdict:** Pass. All 13 Granite explanations are grounded with correct numbers and directions; all 26 near-tie abstentions fall under the 2% threshold; recommendations make football sense. Remaining issues are wording-level only.

**Known limitations (not fixed for this demo):**
- Soft-flag phrase list is fixed, so some drift is missed (row 9 "at this stage"; row 20 "stronger draft position" for draft value).
- High abstain rate deep in the board (64% at 2%) is an accepted trade-off; see threshold note above.


**Overall verdict (fill in after review):**

Good to go 

**Issues to fix before demo:** 

