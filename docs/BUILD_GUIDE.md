# Badge option 3: Bob + watsonx.ai build guide

Dec 14, 2026 · @Fez

## Overview

In about one working day, use IBM Bob to turn the fantasy football draft assistant into a tested Python package, then add a Granite-on-watsonx.ai feature that explains each draft recommendation in plain English. Bob writes the code, Granite writes the explanations, and you review everything.

What you end up with for the badge:

- A repo with Bob-generated work products: a refactored module, a pytest suite, a watsonx.ai client, guardrail code and a README
- A live generative AI feature on watsonx.ai (Granite), grounded in numbers your code computes
- Screenshots and Bob task logs as evidence of the development process
- A short write-up that covers each of the badge's five criteria

About the prompts: Bob reads your repo itself, so the prompts below work without exact function names. Text in `<angle brackets>` is for you to fill in. If you upload the current notebook, the prompts can be rewritten to name your actual functions and columns.

## Step 0: Prerequisites (about 30 minutes)

You need four things before starting: Bob, a watsonx.ai project with an API key, Python 3.11 or later, and the code in a git repo.

- [ ] **IBM Bob.** Install it from the internal IBM channel. Bob has been generally available since April 2026, and IBM says more than 80,000 employees use it ([IBM announcement](https://newsroom.ibm.com/2026-04-28-introducing-ibm-bob-ai-development-partner-that-takes-enterprises-from-ai-assisted-coding-to-production-ready-software)). It's a fork of VS Code, so your usual workflow carries over. Bob routes tasks across Claude, Mistral and Granite models, which lets you cite the Anthropic strategic partnership as well.
- [ ] **watsonx.ai project.** Get a watsonx.ai instance on IBM Cloud, through TechZone or an internal sandbox. Create a project, then copy the Project ID from Manage → General → Details.
- [ ] **IBM Cloud API key.** Create it under Manage → Access (IAM) → API keys. Note the region URL, for example `https://us-south.ml.cloud.ibm.com`.
- [ ] **Python 3.11 or later.** The current `ibm-watsonx-ai` SDK needs it ([PyPI](https://pypi.org/project/ibm-watsonx-ai/)). Pin `ibm-watsonx-ai==1.9.1`, because 1.9.2 was yanked.
- [ ] **Git repo.** Put the notebook and its data files under git (local is fine) so Bob's changes show up as reviewable diffs. Those diffs are part of your evidence.
- [ ] **Policy check.** Confirm that a self-directed lab demo on internal Bob and watsonx is acceptable. Use public player data only, with no client or IBM-confidential data.

## Step 1: Prep the repo and give Bob context (about 20 minutes)

Start with a clean baseline commit and a short context file, so every Bob change is a visible diff against code you wrote.

1. In a terminal:

```bash
cd <your-repo>
git init   # skip if already a repo
git add . && git commit -m "Baseline: hand-built draft assistant notebook"
git checkout -b bob-watsonx-demo
python -m venv .venv && source .venv/bin/activate
pip install "ibm-watsonx-ai==1.9.1" pytest python-dotenv
```

2. Create a `.env` file and add it to `.gitignore` before anything else:

```bash
WATSONX_URL=https://us-south.ml.cloud.ibm.com
WATSONX_APIKEY=<your key>
WATSONX_PROJECT_ID=<your project id>
```

3. Open the repo folder in Bob. Take a screenshot (evidence #1).
4. First prompt, in Bob's Ask or Plan mode, so that it plans without editing yet:

> Read this repository, especially `<notebook name>.ipynb`. It's a fantasy football draft assistant for a 12-team half-PPR IDP league on Sleeper. Summarize the architecture: data sources, how rankings are blended, how Points Over Replacement is computed, how injury risk weights value, and the waiver/trade tools. List the main functions and the data each one uses and returns. Don't change any files yet. Then save the summary as `docs/ARCHITECTURE.md`.

Check the summary against what you know the code does. Note any mistakes Bob made; they make a good human-oversight example for the risk section.

## Step 2: Refactor the notebook into a module with Bob (about 1.5 hours)

Have Bob move the logic into an importable package and keep the notebook as a thin front end. Use Bob's Plan mode first, approve the plan, then switch to Code mode.

Prompt 2a (plan):

> Plan a refactor of `<notebook name>.ipynb` into a Python package called `draftassist/`, with modules `data.py` (loading and cleaning sources), `rankings.py` (multi-source blend), `value.py` (Points Over Replacement and injury weighting) and `inseason.py` (waiver and trade tools). Keep behavior identical. Keep the notebook, but have it import from the package. List each function's new location and any shared state or globals that need to become parameters. Show me the plan before editing.

Prompt 2b (execute, after you approve):

> Carry out the approved plan. Add type hints and docstrings to every public function. Don't change any numbers, formulas or thresholds. Before you edit anything, export the current notebook's final draft board to `tests/fixtures/baseline_board.csv`, so we can check the output matches afterwards.

Prompt 2c (verify):

> Run the refactored notebook end to end and compare its draft board to `tests/fixtures/baseline_board.csv`. Report any row where the rank or POR value differs. If anything differs, explain why and fix it.

Review the diff yourself, then commit with a message like `Bob: refactor notebook into draftassist package (human-reviewed)`. Screenshot the diff view (evidence #2).

## Step 3: Generate the unit test suite with Bob (about 1 hour)

Bob writes the tests, and you check that they test real behavior rather than just echoing what the code already does.

Prompt 3a:

> Write a pytest suite in `tests/` for the `draftassist` package. Cover: (1) the ranking blend gives the right weighted average for a hand-built three-player, two-source example; (2) POR equals projected points minus the replacement-level baseline for each position, IDP positions included; (3) the injury weighting never increases a player's value and is monotonic in injury risk; (4) edge cases: a player missing from one source, zero projections, ties, an empty position pool; (5) a regression test that the full pipeline reproduces `tests/fixtures/baseline_board.csv`. Use small inline fixtures, not live data. Then run the suite and show me the results.

Prompt 3b (coverage):

> Run pytest with coverage (`pip install pytest-cov`, `pytest --cov=draftassist`). List the untested functions and branches in `value.py` and `rankings.py`, and add tests for the important ones. Don't change any production code just to make a test pass. If a test shows a real bug, stop and tell me.

Read every assertion. If Bob wrote a test whose expected value came from running the code rather than from the logic, rewrite it by hand and note it in `docs/AI_LOG.md`. Commit, then screenshot the passing test run and coverage report (evidence #3).

## Step 4: Build the Granite explanation feature with Bob (about 2 hours)

Have Bob write `draftassist/explain.py`. It sends Granite a structured fact sheet for one recommendation and gets back a 2–3 sentence explanation that may only use those facts.

Prompt 4a (smoke test first):

> Create `scripts/watsonx_smoke_test.py`. It should load `WATSONX_URL`, `WATSONX_APIKEY` and `WATSONX_PROJECT_ID` from `.env` with python-dotenv, connect with `ibm_watsonx_ai` (`Credentials` + `ModelInference`), print the available chat models (`APIClient(...).foundation_models.ChatModels.show()`), then send one chat message to `ibm/granite-4-h-small` and print the reply. Never print or log the API key.

Run it. If `granite-4-h-small` isn't on the list, choose the newest Granite instruct model shown. Screenshot the output (evidence #4).

Prompt 4b (the feature):

> Create `draftassist/explain.py` with a function `explain_pick(player_row, alternatives, roster_needs) -> dict`. Steps: (1) build a JSON fact sheet from computed fields only: name, position, blended rank, each source's rank, projected points, POR, injury weight, adjusted value, the top 3 alternatives with the same fields, and the roster's open positions; (2) call Granite on watsonx.ai through `ModelInference.chat` with temperature 0 and max\_tokens of about 200; (3) use a system prompt telling the model to explain why this pick beats the alternatives in at most 3 sentences, using ONLY the numbers in the fact sheet, never inventing stats, news or injuries, and to say 'insufficient data' if the facts don't support a clear reason; (4) return `{"text": ..., "facts": fact_sheet, "model_id": ..., "prompt_version": ...}`. Keep the system prompt in `draftassist/prompts/explain_v1.txt`, not hard-coded. Add an `explain=True` option to the draft-board function that adds an Explanation column for the top N picks.

Prompt 4c (tests):

> Add tests for `explain.py` that mock `ModelInference.chat`, so they run without network access or cost. Check that the fact sheet contains only computed fields, that the prompt file loads, and that an API error falls back to a template explanation built from the facts instead of crashing the draft board.

Reference: the shape of the core call Bob should produce, so you can check its work.

```python
from ibm_watsonx_ai import Credentials
from ibm_watsonx_ai.foundation_models import ModelInference

model = ModelInference(
    model_id="ibm/granite-4-h-small",
    credentials=Credentials(url=os.environ["WATSONX_URL"], api_key=os.environ["WATSONX_APIKEY"]),
    project_id=os.environ["WATSONX_PROJECT_ID"],
    params={"temperature": 0, "max_tokens": 200},
)
resp = model.chat(messages=[
    {"role": "system", "content": system_prompt},
    {"role": "user", "content": json.dumps(fact_sheet)},
])
text = resp["choices"][0]["message"]["content"]
```

Run the board with explanations for the top 10 picks and screenshot the results (evidence #5). See the [SDK docs](https://ibm.github.io/watsonx-ai-python-sdk/v1.9.1/fm_model_inference.html) if parameter names differ.

## Step 5: Add guardrails and a trust check with Bob (about 1 hour)

This step gives the risk-and-trust criterion something concrete: code that checks the model's output against the facts, plus a small evaluation with numbers.

Prompt 5a (grounding check):

> Add `draftassist/guardrails.py` with `check_grounding(text, fact_sheet) -> dict`. Extract every number and every player name from the explanation. Flag any number that doesn't match a fact-sheet value (within rounding) and any player not in the fact sheet. If anything is flagged, `explain_pick` should replace the text with the template fallback and set `"grounded": False`. Log each check (timestamp, model\_id, prompt\_version, pass/fail, flagged items) to `logs/explanations.jsonl`, never logging credentials. Add unit tests with one passing and two failing examples.

Prompt 5b (evaluation):

> Write `scripts/eval_explanations.py`. It runs `explain_pick` on 30 players spread across positions, IDP included, and reports: grounding pass rate, fallback rate, average length, and any explanation recommending a player other than the one being explained. Save the results to `docs/EVAL.md` as a table.

Prompt 5c (security pass):

> Review the repo for security and trust issues: hard-coded secrets, keys that could reach logs or git history, unvalidated external data going into prompts (for example, player names that could carry prompt-injection text), and missing timeouts or retries on API calls. Fix what you find and list each change.

Run the evaluation, then read 10 explanations yourself and record your own judgment next to the automated results in `docs/EVAL.md`. That human review is your strongest trust evidence. Screenshot it (evidence #6).

## Step 6: Documentation and evidence capture (about 30 minutes)

Have Bob write the docs, then collect your evidence in one folder.

Prompt 6a:

> Write a `README.md` covering: purpose, architecture (link `docs/ARCHITECTURE.md`), setup with `.env` variables, how to run the board with and without explanations, how to run the tests and the evaluation, and a "Responsible AI" section on grounding, fallback behavior, logging, human review and data used. Then create `docs/AI_LOG.md`: a table of each Bob task in this branch with the prompt summary, the files changed, and what the human reviewer changed or rejected. Fill it from the git log and leave a blank column for my notes.

Fill in your notes in `AI_LOG.md`. Even two or three rows saying "rejected Bob's X because Y" show real oversight.

Evidence checklist:

- [ ] \#1 Bob with the repo open
- [ ] \#2 Refactor diff
- [ ] \#3 Tests passing, with coverage
- [ ] \#4 watsonx.ai smoke test output
- [ ] \#5 Draft board with Granite explanations
- [ ] \#6 `docs/EVAL.md` with your review notes
- [ ] Export of Bob's task history, if your version allows it
- [ ] `docs/AI_LOG.md`
- [ ] Git log of the `bob-watsonx-demo` branch (`git log --oneline`)

## Step 7: Map the work to the badge criteria

Each badge criterion maps to specific work and evidence from the steps above.

| Badge criterion | What to say | Evidence |
| --- | --- | --- |
| Project where gen AI produced development work products | Lab demo: a decision-support tool where Bob produced the refactored package, test suite, watsonx client, guardrails and docs | #2, #3, AI\_LOG.md, git log |
| watsonx or Strategic Partner use in a development context | Bob, which orchestrates Granite, Mistral and Anthropic Claude, used as the development partner; Granite on watsonx.ai running inside the app | #1, #4, #5 |
| Alignment to an IBM gen AI offering | IBM Bob for AI-assisted development across the lifecycle; watsonx.ai for model inference; the grounded explanation pattern matches watsonx-based decision-support assistants | README, ARCHITECTURE.md |
| Supporting tools, assets, methods | Plan-then-code workflow, git diffs as review gates, baseline regression fixture, pytest with coverage, versioned prompt files, mocked LLM tests, evaluation script | #3, EVAL.md, prompts/ |
| Risks and trust | Grounding check with fallback, temperature 0, facts-only prompt, prompt-injection and secrets review, audit log, human review of all AI code and a sample of outputs, public data only | #6, guardrails.py, logs/, AI\_LOG.md |

## Sources

- [IBM newsroom: Introducing IBM Bob (Apr 28, 2026)](https://newsroom.ibm.com/2026-04-28-introducing-ibm-bob-ai-development-partner-that-takes-enterprises-from-ai-assisted-coding-to-production-ready-software)
- [IBM newsroom: IBM and Anthropic partnership (Oct 7, 2025)](https://newsroom.ibm.com/2025-10-07-2025-ibm-and-anthropic-partner-to-advance-enterprise-software-development-with-proven-security-and-governance)
- [ibm-watsonx-ai on PyPI](https://pypi.org/project/ibm-watsonx-ai/)
- [watsonx.ai Python SDK: ModelInference](https://ibm.github.io/watsonx-ai-python-sdk/v1.9.1/fm_model_inference.html)
