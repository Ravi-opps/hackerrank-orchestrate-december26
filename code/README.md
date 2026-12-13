# Campaign planner for HackerRank Orchestrate

The planner recommends placements and spending for each marketing request. It can leave budget unspent, propose a test, or suggest an edit. Each decision links to campaign evidence available at the request's `as_of` date.

## Setup

Extract `code.zip` into a directory named `code` beside the original `dataset` directory. Run all commands from their parent directory using Python 3.12. The supplied SQLite files are read directly. No database server is required.

    python -m pip install -r code/requirements.txt

## Reproduce the submitted CSV offline

    python code/reproduce.py

This command re-evaluates the packaged decisions against the supplied requests and writes `output.csv` in the parent directory. If the CSV exists, the command compares it byte for byte and preserves it on mismatch. It uses temporary files for the reports and leaves the packaged evidence intact. It requires no credentials or model calls.

## Submitted results

| Artifact | Contents |
| --- | --- |
| `output.csv` (separate upload) | One allocation record per scored request |
| `evaluation/traces/` | 500 JSON files containing requests, decisions and supporting steps |
| `evaluation/evaluation.md` | 470 PASS, 30 REVIEW and 0 FAIL under the local evaluator |
| `evaluation/usage_report.md` | 581 returned calls, 2,523,090 tokens and an estimated USD 7.99 |

The estimate uses proxy prices. Actual billing depends on the deployment. The saved run includes targeted retries, local benchmark recalculations, 275 cases with visual evidence and 15 local fallbacks. Usage covers returned calls behind the submitted decisions, including retries. Superseded experiments and errors without usage are excluded.

## Generate fresh decisions with the model

Use a clean checkout to avoid reusing local checkpoints. Install FFmpeg and ffprobe on PATH. Copy `code/.env.example` to `.env` in the parent directory and set `URL` to the full HTTPS Responses endpoint and `KEY` to its credential. The default model is `gpt-6.2-sol`. Set `MODEL` to override it. Keep credentials outside the archive.

    python code/scored.py --workers 4 --publish

This sends scored text and selected media to the configured provider. The adaptive API runs evidence retrieval and an initial optimization locally, then asks the model to finish or call the optimizer again. Published output can vary with the model and cached observations. Policy declines use a local plan with a review warning. Rerun the command after a transport failure to resume incomplete cases. Checkpoints in sample_benchmark/scored_v2 are specific to this dataset and configuration. Use a fresh checkout to start over. Publication verifies the full set and backs up earlier outputs before replacing them. Use python code/publish.py only for the local scored_v2 checkpoints. Use python code/reproduce.py for the submitted traces. Run on a trusted local workspace only.

## Offline baseline and interactive API

Use Python 3.12 with the supplied dataset beside the code directory. From the repository root run:

    python -m pip install -r code/requirements.txt
    python -m unittest discover -s code
    python code/main.py --sample
    python code/main.py

The last command runs the Python run_case API for every scored request and replaces output.csv, evaluation reports and traces. For HTTP access run python -m uvicorn main:create_app --factory --app-dir code and GET /plan/case_01.

The agent reads SQLite in read-only mode. It uses reported and effective dates, rejects pending individual rates, and takes eligibility from the case scopes. HiGHS maximizes expected outcomes per dollar times spending for flexible cost-efficiency requests, assuming proportional returns and deployment of supported funds. This is not general ratio minimization with optional spending. Fixed offers use binary variables and whole projected outcomes. The signed combined-rate bundle uses projected numerator and denominator counts. Signed individual alternatives are assumed mutually exclusive. Positive contribution is measured after media and applicable incentives.

The evaluator checks funded records, dates, cost, individual rates, limits and budget. Sample comparison covers allocations only. REVIEW marks cases needing additional interpretation and PASS covers only implemented checks. The parser recognizes selected wording. The planner pools matching experiment arms with compatible windows and assignment evidence. Unresolved cohorts remain under review. Brief text is retrieved for audit, not fully interpreted. Peer comparability, audit corrections, creative clearance, forecasts, test pricing and timing need individual review. Completed comparisons report arm-level records without causal inference. Creative suggestions use copy and segment counts. Optional media_notes.json maps catalog media paths to reviewed objects with element, proposed_change and reference. No pixel or audio model is run. No inference fees. Equivalent LP optima may differ between solver versions.

## Text model agent

Install requirements as above. Put KEY and URL (full HTTPS Responses endpoint) in the root .env. MODEL optionally overrides gpt-6.2-sol. Set INPUT_USD_PER_MILLION and OUTPUT_USD_PER_MILLION to the deployment rates for an estimate. Never package .env.

    python code/main.py --model --sample --case case_01

This sends one case's brief, ad text, reports and decision to the configured provider and prints the result without updating the scored files. Only use with records authorized for that provider. The equivalent local HTTP route is POST /agent/case_01. Keep the server local. The default GET and CLI remain offline. Running --model without --sample or --case sends the entire scored set, incurs charges and replaces scored artifacts. Model outputs can vary. A failed batch may leave partial traces.

Tools read the current brief, retrieve dated evidence, inspect comparison assignments, invoke the numerical planner and finish with grounded source IDs. The model can narrow the candidate set, impose a supported minimum or require a single choice. The solver keeps the request objective, budget, limits and allocation amounts. Tool arguments and tokens are recorded in scored traces. Text-only mode omits media processing. Review model explanations and additional constraints before relying on them. The evaluator does not verify every natural-language claim.

## Optional visual tool

Local extraction only, without a provider request:

    python code/media_tool.py case_71

To send a single authorized case including its eligible stills or timestamped video frames to the configured deployment:

    python code/main.py --model --media --case case_78

The default is text only. Video sampling requires ffmpeg on PATH. It uses the reported windows available by the cutoff, with up to three samples per segment. No audio is analyzed. Without a reported window, ffprobe supplies the duration for at most ten preview frames. These cannot establish what played. Inspect the manifest and results under sample_benchmark for local checks.

## Batch media and quality checks

Add --media to a --model batch to enable automatic routing by question, placement instructions and available assets. POST /agent/{case_id}?media=true uses the same routing. A single CLI --case with --media forces inspection. Enable only for authorized records. The default remains offline. The standalone benchmark script uses its original text-only cache.

The local sample_benchmark/cache directory indexes FFmpeg samples by media hash, interval and sampling step. Frame descriptions keyed by image hash are model observations, not verified facts. Delete the cache to force fresh analysis. No audio analysis. ffprobe must accompany ffmpeg for source previews. Visual suitability and causal reasoning still require review where automated checks cannot establish them.

experiments.py structures A/B proposals, arm records, eligibility windows, signed slot choices and fee arithmetic. Pricing and date parsing covers recognized quote formats. Unrecognized terms and semantic claims require review. evaluation/checks.py checks record membership, citation coverage, arm results, secondary rates, media timestamps, incompatible selections, peer comparability and test arithmetic. It shares the quote parser with planning. REVIEW signals uncertainty, not a correctness score. Run python -m unittest discover -s code for local regression tests.

## Interpreting verdicts

The evaluator independently parses signed contribution options, enumerates overlapping booking choices, checks both local and combined caps, and tests the routing handoff against the fixed denominator. It checks explicit allocation statements against funded placements. Model comments remain in traces. Evidence gaps, missing scope-specific observations and unresolved decision risks trigger review, while general caveats and keywords alone do not. A pass covers implemented checks only. Text matching cannot prove every claim or independently verify image interpretation.
