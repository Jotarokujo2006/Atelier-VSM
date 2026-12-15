# Meeting extraction benchmark results — 10 December 2026

Target met on this sample: every reserved validation meeting scores at least 80%.
Pooled score: **72/75 = 96.0%**. Lowest meeting score: **86.7%**.

| Reserved meeting | Correct / scored checks | Accuracy | Missing | Invented fields | First inference (s) |
|---|---:|---:|---:|---:|---:|
| validation_dossiers | 13/15 | 86.7% | 2 | 0 | 50.828 |
| validation_bocaux | 16/16 | 100.0% | 0 | 0 | 60.397 |
| validation_correction | 11/11 | 100.0% | 0 | 0 | 128.853 |
| validation_chemises | 13/13 | 100.0% | 0 | 0 | 69.852 |
| validation_flux | 12/13 | 92.3% | 0 | 1 | 45.088 |
| validation_incomplet | 7/7 | 100.0% | 0 | 0 | 25.036 |

## Method

Four development meetings informed fixes, then six reserved meetings were evaluated with the extraction code frozen. Gold labels were written before inference and were never passed to the model. The first validation calls used the actual local qwen3:4b-instruct model, with zero cached chunks in the original traces. A later replay of those same responses checked the final, stricter scoring calculation; it is not a second independent inference trial.

The score excludes correct empty defaults and penalizes invented unmentioned fields in its denominator. Explicit observed zeros count as data. Operation order, duplicate operations, and information flow endpoints/counts are checked. The acceptance rule is 80% for each meeting rather than only an average.

## Changes supported by development failures

- Parse spoken implicit seconds, such as une minute quinze, as 75 seconds.
- Scope other-product exclusions to the relevant statement and preceding reference, rather than unrelated later text in a paragraph.
- Remove duplicate context from model requests and request only facts from the target block.
- Bound small-block output to 12 facts with a 3,000-token allowance, while retaining splitting and explicit failure for incomplete output.

## Remaining observed errors

- Conversational dossiers meeting: client Agence Atlas and demand 85/day were missed.
- Information-flow meeting: output stock 10 was also incorrectly assigned as stock before emballage.

The 80% target allows these errors; this is not a claim that every generated VSM is correct. The sample contains synthetic French transcripts with two sequential operations. It does not establish an accuracy guarantee for arbitrary real meetings, transcription errors, longer routing graphs, or repeated independent runs. The model weights were not trained.

## Reproduction

Run `./run-benchmark.ps1 -Split both` from PowerShell in the project directory. See `tests/BENCHMARK_REUNIONS.md` for the scoring and cache policy. Full traces, annotated checks, first-pass outputs and generated projects are retained under `instance/benchmark-reunions-v1/`.

All 78 automated regression and scoring tests passed in the final check.
