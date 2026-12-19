# Spec: Teaching Artifact Pipeline

## Goal
Input: a business problem (.md) and a dataset (.zip).
Output: notebook, repo, deployment files, n8n workflow, mentor material, plus a validation report.
A human approves the plan before anything is generated. The problem and the dataset are never changed.

LAAJ = LLM as a judge. Deterministic = plain code rules, same input gives the same result.

---

## 1. Ingest
- **Input:** problem .md, dataset .zip
- **Output:** locked copy of both, file hashes, dataset profile (shape, types, nulls, samples)
- **Use:** makes the inputs a fixed source of truth
- **Deterministic:** safe unzip; SHA-256 hashes; files set read-only; hashes re-checked after every phase
- **LAAJ:** none

## 2. Analyze
- **Input:** problem .md, dataset profile
- **Output:** `understanding.json` (objective, learner profile, topics, LOs, dataset notes, gaps)
- **Use:** one structured reference that every later check compares against
- **Deterministic:** valid JSON (one repair retry)
- **LAAJ:** none (gap: no check that LOs match the .md)

## 3. Research (optional)
- **Input:** understanding, file list
- **Output:** web notes from Tavily (max 4 queries)
- **Use:** tells the planner what is current practice. Never a source of data
- **Deterministic:** if it fails, notes are empty and the run continues
- **LAAJ:** none

## 4. Plan draft
- **Input:** understanding, dataset profile, research notes
- **Output:** plan JSON, crisp points. Fixed order: problem_statement, setup, data_loading, preprocessing, then t1..tn, then evaluation, then business_recommendations. Also tech stack, data access, agents and tools (only if agentic), metrics, method justification
- **Use:** the blueprint all artifacts follow
- **Deterministic:** none here (checked in step 5)
- **LAAJ:** none

## 5. Plan validation
- **Input:** plan, understanding
- **Output:** pass or fail, issues, minor notes
- **Use:** catch weak plans before a human spends time on them
- **Deterministic (runs first):**
  - required fields, section order, stage order
  - every LO and topic covered
  - files exist and are all used
  - libraries match between sections, tech stack and setup
  - no obsolete library (list in `skills/obsolete_patterns.yaml`)
  - agents and tools defined and used (agentic only)
  - every metric has a business KPI, target, baseline and leakage guard
  - each modelling or agents section names a justified method
- **LAAJ (only if deterministic passes):** modern tech stack, metric to business alignment, solution lifecycle, data-to-decision flow, method justification
- **Rule:** blocker or major fails it and the plan is auto-revised (max 3 rounds). Minor goes to the human

## 6. Human approval
- **Input:** plan, validation result
- **Output:** approve plus chosen artifacts, or feedback (plan is revised and re-validated)
- **Use:** human control point
- **Deterministic:** nothing generates before approval; approval is tied to the plan hash; at least one artifact chosen
- **LAAJ:** none

## 7. Generate notebook
- **Input:** approved plan, understanding, dataset profile
- **Output:** notebook cells and requirements
- **Use:** the main deliverable
- **Deterministic:**
  - first cell is markdown
  - every plan section present, in order
  - uses `DATA_DIR`, no absolute paths
  - no `pip install`, no writes to the dataset
  - no empty cells, at least 30% markdown
- **LAAJ:** plan steps implemented, real columns and files used, no leakage, explanations suit the learner, code looks runnable (2 fix rounds)

## 8. Generate repo, deployment, n8n, mentor
- **Input:** approved plan, notebook (repo also feeds deployment and n8n)
- **Output:** repo `.py` files; Dockerfile and docs; n8n workflow JSON; mentor callouts, FAQ, discussion questions
- **Use:** the supporting deliverables
- **Deterministic:**
  - repo: compiles, installs, `main.py` runs, pytest passes
  - deployment: files non-empty, Python and YAML parse, Dockerfile has FROM, COPY sources exist (not built or run)
  - n8n: required node fields, unique names, connections valid (not run)
  - mentor: non-empty, a callouts file exists
- **LAAJ:** none

## 9. Execute and debug
- **Input:** generated artifacts, issues found
- **Output:** fixed artifacts, `attempt_N` logs
- **Use:** make sure everything actually runs
- **Deterministic:** notebook runs top to bottom with no error; repo checks from step 8; max 5 fix cycles, then status FAILED with raw files and a debugging report
- **LAAJ:** the debugger finds the root cause and writes the fix

## 10. Observations and recommendations
- **Input:** executed notebook outputs, plan
- **Output:** observations under each section, final business recommendations
- **Use:** teaching insight grounded in real results
- **Deterministic:** inserted at the right sections
- **LAAJ:** none directly (gap: not checked against actual outputs, only by the checklist in step 11)

## 11. Final notebook checklist
- **Input:** finished notebook, your checklist (`prompts/final_notebook_checklist.md`, placeholder now)
- **Output:** pass or fail per item, fixes applied
- **Use:** your own quality bar
- **Deterministic:** none (round limit of 2, then delivered with gaps flagged)
- **LAAJ:** every checklist item is judged by the LLM

## 12. Package
- **Input:** final artifacts and the run state
- **Output:** `07_deliverables`
  - success: notebook, repo.zip, deployment, n8n workflow, mentor, execution and validation report
  - failed: raw files and a debugging report
- **Use:** what you hand over
- **Deterministic:** only the selected artifacts are packaged; final integrity check
- **LAAJ:** none

---

## Basic tests
| Input | Expected |
|---|---|
| Valid .md and .zip, all artifacts, approved | COMPLETED with all deliverables |
| Only the notebook selected | Other artifacts skipped |
| Not approved | Stops at approval, nothing generated |
| Human feedback on the plan | New plan version, re-validated, approval needed again |
| Plan missing evaluation or using an obsolete library | Structure check fails, plan is auto-revised |
| Plan with only minor issues | Passes, minor notes shown to the human |
| Notebook with a fixable bug | Fixed by the debugger, COMPLETED |
| Notebook that cannot be fixed | FAILED after 5 tries, raw files and report |
| Failed checklist item | Fix round, then re-check |
| Dataset file changed after ingest | Run fails on the integrity check |
| Notebook writes to the dataset or uses `!pip` | Notebook check flags it |
| Prompt file edited | Replay tests fail until cassettes are re-recorded |

35 automated tests cover these (offline, recorded LLM answers).

## Open items
- Give the real final checklist.
- Confirm the "GPT-6 Luna" model id in `.env`.
- Re-record test cassettes with the real model.
- Decide if deployment and n8n should be built or run in a sandbox.
