# Fantasy Football Draft Assistant

A Python package and Jupyter notebook for real-time draft decisions in a 12-team, half-PPR, IDP Sleeper league. Blends rankings from multiple sources into a Points Over Replacement (POR) model, weights each player's value by injury risk, and recommends picks with ADP-based urgency scoring. Includes in-season waiver and trade tools.

A Granite model on watsonx.ai explains each top recommendation in plain English, grounded in the numbers the model itself computed.

---

## Architecture

See [docs/ARCHITECTURE.md](docs/ARCHITECTURE.md) for a full description of data sources, the ranking blend pipeline, POR derivation, injury-risk discounting, the draft recommendation engine, and the waiver and trade tools.

**Package layout:**

```
draftassist/
  utils.py       — string normalisation helpers (team codes, positions, name keys)
  data.py        — Sleeper API calls and player database
  rankings.py    — CSV loading, multi-source blend, ADP
  value.py       — POR, injury risk, handcuff bonuses, recommendation engine
  inseason.py    — waiver and trade tools
  explain.py     — Granite/watsonx.ai explanation feature  [block 7]
  guardrails.py  — grounding check and fallback logic       [block 9]
  prompts/
    explain_v1.txt — system prompt for the explanation model
scripts/
  watsonx_smoke_test.py  — verify watsonx.ai credentials and model access
  eval_explanations.py   — run grounding evaluation across 30 players [block 10]
tests/
  test_draftassist.py    — 87-test pytest suite
  fixtures/
    baseline_board.csv   — pre-refactor output snapshot for regression tests
logs/
  explanations.jsonl     — per-call audit log (timestamp, model, grounding result)
docs/
  ARCHITECTURE.md        — full architecture reference
  AI_LOG.md              — log of all AI-generated changes with reviewer notes
  EVAL.md                — grounding evaluation results              [block 10]
  PROGRESS.md            — badge block checklist
```

---

## Setup

### Prerequisites

- Python 3.12
- A watsonx.ai project (IBM Cloud or TechZone sandbox) with an API key
- The project venv created with `uv` (already committed as `.venv/`)

### Install dependencies

```bash
# From repo root — activate the project venv
source .venv/bin/activate

pip install "ibm-watsonx-ai==1.9.1" pytest pytest-cov python-dotenv
```

### Environment variables

Create a `.env` file in the repo root (it is already in `.gitignore`):

```
WATSONX_URL=https://us-south.ml.cloud.ibm.com
WATSONX_APIKEY=<your IBM Cloud API key>
WATSONX_PROJECT_ID=<your watsonx.ai project ID>
```

Verify the connection:

```bash
.venv/bin/python scripts/watsonx_smoke_test.py
```

Expected output: a list of available chat models and a reply from `ibm/granite-4-h-small`.

### Ranking CSV files

Place the ranking CSV files in the `rankings/` directory. See [docs/ARCHITECTURE.md](docs/ARCHITECTURE.md#1-data-sources) for the expected filenames and weights. The Sleeper player database is cached automatically to `sleeper_cache/players_nfl.json` on first run.

---

## Running the draft board

Open `sleeper_idp_draft_assistant_11.ipynb` in Jupyter and run all cells top to bottom. The config cell at the top contains the only values you need to set:

```python
LEAGUE_ID    = "<your Sleeper league ID>"
DRAFT_ID     = "<your Sleeper draft ID>"
MY_USER_ID   = "<your Sleeper user ID>"   # run get_user_id() once to find this
MY_DRAFT_SLOT = 4                          # your snake-draft position (1-based)
```

The notebook then:
1. Loads the Sleeper player database and ranking CSVs
2. Blends rankings, computes POR and injury risk
3. Enters a live refresh loop (every 15 s) that calls `recommend_picks` and prints the top-15 recommendations for your next turn

**Without explanations** (current default): the board shows `name`, `position`, `team`, `draft_value`, `pick_reason`, `final_score`, `adp`, `likely_gone`, and `bye_conflict`.

**With AI explanations** (available after block 7): pass `explain=True` to the board function and set your watsonx.ai credentials in `.env`. An `Explanation` column is added for the top N picks, each containing 2–3 sentences grounded in the fact sheet for that player:

```python
recommend_picks(..., explain=True, explain_top_n=10)
```

If the watsonx.ai call fails or the grounding check rejects the output, a template fallback explanation is shown instead and the event is recorded in `logs/explanations.jsonl`.

---

## Running the tests

```bash
# Unit tests
.venv/bin/python -m pytest tests/test_draftassist.py -v

# With coverage
.venv/bin/python -m pytest tests/test_draftassist.py --cov=draftassist --cov-report=term-missing
```

The suite has 87 tests covering the ranking blend, POR, injury risk, slot logic, ADP timing, handcuff bonuses, and a full-pipeline regression against `tests/fixtures/baseline_board.csv`.

---

## Running the evaluation

```bash
.venv/bin/python scripts/eval_explanations.py
```

Runs `explain_pick` on 30 players spread across positions (IDP included) and writes results to `docs/EVAL.md`. Reports: grounding pass rate, fallback rate, average explanation length, and any explanation that names a player other than the one being explained. Human review notes are added directly to `docs/EVAL.md`.

---

## Responsible AI

### Grounding

The Granite model receives a structured JSON fact sheet built from computed columns only — blended rank, projected points, POR, injury weight, adjusted value, top 3 alternatives, and open roster positions. The system prompt instructs it to use only those numbers, never to invent stats, news, or injuries, and to reply "insufficient data" if the facts do not support a clear reason.

After each call, `guardrails.check_grounding(text, fact_sheet)` extracts every number and player name from the explanation and flags anything that does not appear in the fact sheet (within rounding). Flagged outputs are replaced with a deterministic template built from the fact sheet.

### Fallback behavior

If the watsonx.ai API call fails (timeout, quota, unavailable model) or the grounding check flags the output, `explain_pick` falls back to a template string of the form:

> "{name} ranks {pos_rank} at {position} with a POR of {por:.1f} and an adjusted draft value of {draft_value:.1f}. Top alternatives at this position: {alt1}, {alt2}, {alt3}."

The draft board always displays something; a failed API call never crashes the recommendation loop.

### Logging

Every call to `explain_pick` appends a JSON line to `logs/explanations.jsonl`:

```json
{
  "timestamp": "2026-12-15T14:00:00Z",
  "model_id": "ibm/granite-4-h-small",
  "prompt_version": "explain_v1",
  "player": "...",
  "grounded": true,
  "flagged_items": [],
  "used_fallback": false
}
```

The API key is never written to the log or printed to the terminal.

### Human review

All AI-generated code (Bob blocks 1–5, Claude Code blocks 6–10) was reviewed by a human before commit. The reviewer checked each diff for correctness, security issues, and ungrounded logic. A sample of explanation outputs was read and rated in `docs/EVAL.md`. See `docs/AI_LOG.md` for the full log of changes and reviewer actions.

### Data used

All player data is sourced from public fantasy football ranking sites (FantasyPros, RotoBaller, Draft Sharks) and the public Sleeper API. No client data, IBM-confidential data, or personally identifiable information is used or stored.
