# Evidence Index

Maps the five IBM "Generative and Agentic AI Expert Developer" badge criteria to supporting
evidence files and commit hashes.

---

## Screenshots

| File | Contents |
|---|---|
| `ev01-bob-block1-architecture-plan.png` | IBM Bob (Claude Desktop) creating PROGRESS.md and ARCHITECTURE.md; VS Code diff on right |
| `ev02-bob-refactor-baseline-match.png` | Baseline compare showing 807 rows identical; venv Python 3.10 → 3.12 fix discussion |
| `ev03-bob-refactor-verify-zero-diff.png` | "Zero differences. Fresh run. venv Python 3.12.18" — package output matches notebook |
| `ev04-watsonx-promptlab-granite-connected.png` | watsonx.ai Prompt Lab, `granite-4-h-small` selected, "Hello?" ↔ "Hello! How may I assist you?" |
| `ev05-bob-pytest-87-pass.png` | Bob writing pytest suite; 87/87 pass in 1.74 s, coverage summary visible |
| `ev06-claude-smoke-test-granite.png` | Claude Code writing `watsonx_smoke_test.py`; Granite connected; GPT-4 hallucination noted |
| `ev07-watsonx-project-prompt-assets.png` | "Aaron's sandbox" Assets — `draft-explain-v1` and `draft-explain-v1-tests` saved 2026-12-15 |
| `ev08-promptlab-v1-normal-case.png` | Prompt Lab v1 run — Granite invents "risk-adjusted POR", misquotes Cole's value (finding) |
| `ev09-promptlab-v11-normal-case.png` | Prompt Lab v1.1 run — improved numbers; still wording drift; motivated v1.2 code-side fix |
| `ev10-pytest-module-error-then-88-pass.png` | pytest 70-failed → 88-passed after package fix; block 9 checklist in VS Code |
| `ev11-git-log-trade-fix.png` | `git log` showing trade-selection fix (`29d2c5b`) and two human-found regression commits |

---

## Criterion 1 — Gen AI used to create development work products

AI tools produced the entire `draftassist/` package, test suite, guardrails, and docs.

| Evidence | Description | Commit(s) |
|---|---|---|
| `ev01-bob-block1-architecture-plan.png` | IBM Bob plans and writes ARCHITECTURE.md and PROGRESS.md | `441e4fc` |
| `ev02-bob-refactor-baseline-match.png` | Bob refactors notebook into package; baseline verified | `441e4fc` |
| `ev03-bob-refactor-verify-zero-diff.png` | Zero-difference verification after Bob's refactor | `441e4fc` |
| `ev05-bob-pytest-87-pass.png` | Bob writes 87-test pytest suite | `72b6929` |
| `ev06-claude-smoke-test-granite.png` | Claude Code writes `scripts/watsonx_smoke_test.py` | `65ad0c4` |
| `ev10-pytest-module-error-then-88-pass.png` | Claude Code fixes package import and grows suite to 88 | `2b4f7b4` |
| `ev11-git-log-trade-fix.png` | Claude Code fixes trade-selection logic from human-found bug | `29d2c5b` |
| [docs/AI_LOG.md](../AI_LOG.md) | Full table of every AI-generated commit with reviewer action | all commits |
| [tests/test_draftassist.py](../../tests/test_draftassist.py) | 87-test suite produced by IBM Bob | `72b6929` |
| [tests/test_explain.py](../../tests/test_explain.py) | 40-test suite for explain.py produced by Claude Code | `f1c7081` |
| [tests/test_guardrails.py](../../tests/test_guardrails.py) | 20-test guardrail suite produced by Claude Code | `adce5ae`, `2ba05f1`, `a39fb1b` |

---

## Criterion 2 — watsonx or Strategic Partner use in development

IBM Bob (watsonx.ai Agentic AI) was used as the AI developer for blocks 1–5.
Claude Code (Anthropic / IBM Strategic Partner) covered blocks 6–10.

| Evidence | Description | Commit(s) |
|---|---|---|
| `ev01-bob-block1-architecture-plan.png` | IBM Bob active in Claude Desktop building the package | `441e4fc` |
| `ev02-bob-refactor-baseline-match.png` | Bob refactor output with human-review corrections noted | `441e4fc` |
| `ev05-bob-pytest-87-pass.png` | Bob writing and running the pytest suite | `72b6929` |
| `ev06-claude-smoke-test-granite.png` | Claude Code blocks 6 onwards | `65ad0c4` |
| [docs/AI_LOG.md](../AI_LOG.md) | Tool column distinguishes IBM Bob vs Claude Code for every commit | all commits |

---

## Criterion 3 — Alignment to an IBM gen AI offering

The runtime AI feature (draft explanations) uses `ibm/granite-4-h-small` on watsonx.ai,
developed and iterated in Prompt Lab.

| Evidence | Description | Commit(s) |
|---|---|---|
| `ev04-watsonx-promptlab-granite-connected.png` | watsonx.ai Prompt Lab, Granite model confirmed available | — |
| `ev07-watsonx-project-prompt-assets.png` | Saved prompt assets in Aaron's sandbox project | `b8ef3c8`, `57e09f2` |
| `ev08-promptlab-v1-normal-case.png` | Prompt Lab v1 run — finding: model invented metrics | `b8ef3c8` |
| `ev09-promptlab-v11-normal-case.png` | Prompt Lab v1.1 run — improved; motivated code-side v1.2 | `b8ef3c8` |
| [docs/PROMPT_LAB.md](../PROMPT_LAB.md) | Full v1 → v1.1 → v1.2 prompt iteration log with findings | `b8ef3c8` |
| [draftassist/explain.py](../../draftassist/explain.py) | watsonx.ai `ModelInference` integration with Granite | `6279445` |
| [draftassist/prompts/explain_v1_2.txt](../../draftassist/prompts/explain_v1_2.txt) | Final prompt sent to Granite at runtime | `95f306c` |
| [docs/EVAL.md](../EVAL.md) | Grounding evaluation: 13/13 Granite calls passed, 0 rejected | `a39fb1b` |

---

## Criterion 4 — Supporting tools and methods

Automated testing (pytest), grounding evaluation script, and structured human review
after every AI-generated commit.

| Evidence | Description | Commit(s) |
|---|---|---|
| `ev05-bob-pytest-87-pass.png` | pytest suite produced and verified | `72b6929` |
| `ev10-pytest-module-error-then-88-pass.png` | Failing tests caught and fixed immediately | `2b4f7b4` |
| `ev11-git-log-trade-fix.png` | Human review found pre-existing trade bug; regression test written first | `494892c`, `29d2c5b` |
| [tests/test_draftassist.py](../../tests/test_draftassist.py) | Core pipeline: blend, POR, injury risk, full regression | `72b6929` |
| [tests/test_explain.py](../../tests/test_explain.py) | Explanation: abstain, timeout, fallback, board hook | `f1c7081` |
| [tests/test_guardrails.py](../../tests/test_guardrails.py) | Guardrail: numbers, names, comparatives, direction, clean cases | `adce5ae`, `2ba05f1`, `a39fb1b` |
| [scripts/eval_explanations.py](../../scripts/eval_explanations.py) | 39-player grounding eval; near-tie sensitivity table | `a39fb1b` |
| [docs/EVAL.md](../EVAL.md) | Eval results with per-player table and human spot-check | `a39fb1b` |
| [docs/AI_LOG.md](../AI_LOG.md) | Reviewer action column documents every human review decision | all commits |

---

## Criterion 5 — Risk and trust

Grounding guardrail, abstain and near-tie rules, template fallback, audit log, and
documented human oversight prevent ungrounded or harmful model output.

| Evidence | Description | Commit(s) |
|---|---|---|
| `ev06-claude-smoke-test-granite.png` | Granite hallucinated "GPT-4" for its own identity — noted as trust/risk example | `894ed0a` |
| `ev08-promptlab-v1-normal-case.png` | v1 false comparison (invented "risk-adjusted POR") — motivated guardrail | `b8ef3c8` |
| [docs/PROMPT_LAB.md](../PROMPT_LAB.md) | Prompt iteration findings: hallucination, injection test, false comparisons | `b8ef3c8` |
| [draftassist/guardrails.py](../../draftassist/guardrails.py) | Grounding check: ungrounded numbers, unauthorized names, unsupported comparatives, direction errors | `adce5ae`, `2ba05f1`, `a39fb1b` |
| [draftassist/explain.py](../../draftassist/explain.py) | Abstain (pick_not_highest), near-tie (2%), template fallback, name sanitizer, 60 s timeout | `6279445`, `ad64b37` |
| [docs/evidence/board_top10_explained.md](board_top10_explained.md) | Live board run: 10/10 grounded, source (granite vs template) and reason per row | `8eb8ac6` |
| [docs/EVAL.md](../EVAL.md) | 39-player eval: 0 rejections, all Granite calls grounded; near-tie sensitivity; human spot-check | `a39fb1b` |
| [docs/AI_LOG.md](../AI_LOG.md) | Rows 10, 13–20 document every hallucination, false flag, and fix | all commits |
