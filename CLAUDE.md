# Project context for Claude Code

## What this repo is
A Python/Jupyter fantasy football draft assistant for a 12-team half-PPR IDP league on Sleeper:
a multi-source ranking blend, Points Over Replacement (POR) modeling, injury-weighted value,
and in-season waiver/trade tools.

## Current goal (Dec 15-16, 2026)
Use this repo as a lab demonstration for the IBM "Generative and Agentic AI Expert Developer" badge:
1. IBM Bob refactors the notebook into a `draftassist/` package, writes pytest tests, builds the
   watsonx.ai integration, guardrails and docs.
2. A Granite model on watsonx.ai (`draftassist/explain.py`) explains each draft recommendation in
   2-3 sentences, using ONLY numbers from a computed fact sheet.
3. Guardrails: grounding check with template fallback, temperature 0, prompt in
   `draftassist/prompts/explain_v1.txt`, audit log in `logs/explanations.jsonl`, eval in `docs/EVAL.md`.
4. Deliverable: a badge write-up covering the 5 criteria, backed by screenshots, git history and
   `docs/AI_LOG.md`.

The full step-by-step guide is in `docs/BUILD_GUIDE.md` (if present).

## Rules for Claude Code in this repo
- IBM Bob produces the badge work products. Do NOT write or rewrite code in `draftassist/`,
  `tests/`, `scripts/` or `docs/` unless I explicitly ask.
- Your role: environment and setup help, debugging errors, explaining code, running commands
  (tests, coverage, git), and reviewing Bob's diffs for bugs or ungrounded logic.
- If you do change any file, make it a separate commit with a message starting `Claude Code:` and
  add a row to `docs/AI_LOG.md` (tool = Claude Code, files changed, why).
- Never print, log or commit secrets. `.env` holds WATSONX_URL, WATSONX_APIKEY and
  WATSONX_PROJECT_ID and must stay in `.gitignore`.
- Python: use the project venv at `.venv` (Python 3.12, created with uv). Don't touch system Python.
- watsonx.ai: SDK `ibm-watsonx-ai==1.9.1`, model `ibm/granite-4-h-small` (or the newest available
  Granite instruct model), Dallas region, sandbox project.
- Public player data only; no client or IBM-confidential data.

## Progress
Track progress in `docs/PROGRESS.md`. When I say a block is done, update that file.
Blocks: 1 Environment, 2 Baseline + Bob orientation, 3 Refactor plan/execute, 4 Refactor verify,
5 Unit tests, 6 watsonx smoke test, 7 Explanation feature, 8 Explanation tests + demo,
9 Grounding guardrail, 10 Eval + human review, 11 Docs + evidence, 12 Draft write-up, 13 Submit.
