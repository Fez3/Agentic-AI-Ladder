# Fantasy Football Draft Assistant

A Python package for real-time draft decisions in a 12-team, half-PPR, IDP Sleeper league.
Also used as a lab demonstration of AI-assisted software development for the IBM "Generative and Agentic AI Expert Developer" badge.

---

## Architecture

See [docs/ARCHITECTURE.md](docs/ARCHITECTURE.md) for data sources, ranking blend, POR derivation, injury-risk model, draft recommendation engine, and waiver/trade tools.

**`draftassist/` modules:**

| Module | Purpose |
|--------|---------|
| `utils.py` | String normalisation: team codes, positions, name match keys |
| `data.py` | Sleeper API calls and player database cache |
| `rankings.py` | CSV loading, multi-source weighted blend, ADP |
| `value.py` | POR, injury risk, handcuff bonuses, recommendation engine |
| `inseason.py` | Waiver and trade tools |
| `explain.py` | Granite/watsonx.ai explanation feature with abstain and near-tie logic |
| `guardrails.py` | Grounding check (numbers, names, directions) and template fallback |

---

## Setup

```bash
uv venv --python 3.12 && source .venv/bin/activate
pip install -e . "ibm-watsonx-ai==1.9.1" pytest python-dotenv
```

`.env` in repo root (git-ignored):

```
WATSONX_URL=https://us-south.ml.cloud.ibm.com
WATSONX_APIKEY=<your IBM Cloud API key>
WATSONX_PROJECT_ID=<your watsonx.ai project ID>
```

---

## Usage

```bash
# Live draft board with AI explanations
.venv/bin/python scripts/run_board_explained.py

# Run the three prompt-lab test cases (normal / abstain / injection)
.venv/bin/python scripts/try_explain.py

# Grounding evaluation over board top-30 + IDP fills → docs/EVAL.md
.venv/bin/python scripts/eval_explanations.py

# Full test suite (156 tests)
.venv/bin/python -m pytest -q
```

---

## How explanations work

1. **Code decides the pick** — `explain_pick` in `value.py` selects the top-ranked available player
   and computes comparison statements (draft value, POR, injury risk, survival probability)
   entirely in Python. The model never chooses the numbers.

2. **Granite only phrases** — the fact sheet (JSON with the pick, best alternative, computed
   comparisons, and open roster positions) is sent to `ibm/granite-4-h-small` via watsonx.ai.
   The model is asked to write 2–3 sentences using only those numbers.
   Prompt: `draftassist/prompts/explain_v1_2.txt`.

3. **Grounding check** — `guardrails.check_grounding` scans the reply for ungrounded numbers,
   unauthorised player names, comparatives about fields not in the fact sheet, and directional
   errors (e.g. claiming a higher value is lower). Failures set hard flags.

4. **Template fallback** — any hard flag replaces the model reply with a deterministic sentence
   built from the fact sheet. The source (`granite` or `template`) and reason are recorded in
   `logs/explanations.jsonl`.

---

## Responsible AI

**Abstain and near-tie rules.** The model is not called when the pick lacks the highest draft
value (`pick_not_highest`), or when the gap to the best alternative is under 2% (`near_tie`).
Both return a deterministic template.

**Comparisons computed in code.** Direction statements are built from pool data before the prompt
is sent; the model cannot invent direction claims it was not given.

**Name sanitisation.** Names are screened for injection indicators before the prompt; flagged
names are replaced with `"Player <pos> #<pos_rank>"`.

**Grounding guardrail.** `check_grounding` raises hard flags for ungrounded numbers (not within
±0.05 of any sent value), unauthorised player names, comparatives about unsent fields, and
direction errors. Soft flags catch vague phrases ("elite", "significant", "current round").
Any hard flag replaces the model reply with a template.

**Audit log.** Every call appends one JSON line to `logs/explanations.jsonl` (timestamp, model
ID, prompt version, player, grounded, hard flags, source). The API key is never written to the
log. The log file is git-ignored.

**Human review.** All AI-generated code was reviewed before commit; see
[docs/AI_LOG.md](docs/AI_LOG.md). Explanation samples were graded in [docs/EVAL.md](docs/EVAL.md).

**Known limitations.** The 2% near-tie threshold means the model is called on roughly one third
of board positions; the remainder receive template output. Some Granite replies contain soft-flagged
phrases that are logged but not blocked.

---

## Tools used

| Tool | Role |
|------|------|
| IBM Bob (watsonx.ai) | Architecture design, notebook refactor into `draftassist/` package, pytest suite |
| watsonx.ai Prompt Lab + `ibm/granite-4-h-small` | Explanation prompt design and iteration (v1 → v1.2) |
| Claude Code | watsonx.ai integration, `explain.py`, `guardrails.py`, `eval_explanations.py`, test suites |

Full history in [docs/AI_LOG.md](docs/AI_LOG.md).
