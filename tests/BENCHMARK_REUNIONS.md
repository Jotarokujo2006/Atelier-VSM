# Meeting extraction benchmark v1

The dataset `benchmark_reunions_v1.json` contains four development meetings and six reserved validation meetings. Expected fields were annotated before inference. Only transcript text is passed to the model; expected values are used by the evaluator afterwards.

Run from the project directory with Ollama running:

```powershell
.\.venv\Scripts\python.exe benchmark_reunions.py --split development
.\.venv\Scripts\python.exe benchmark_reunions.py --split validation
```

The primary score is correct expected data/structural checks divided by the number of expected checks plus invented unmentioned fields. Correct empty defaults do not increase it. Explicit observed zeros do count. Missing values, wrong values/relationships and invented unmentioned fields are also reported separately. Strict checks remain available for inspection. False positives were added to the denominator after the first validation batch; this tightens the criterion and does not change extraction behavior. Original first-pass outputs are retained in `instance/benchmark-reunions-v1/validation-initial-frozen/`.

The acceptance target is at least 80% on every reserved meeting, not just a pooled average. A failed extraction scores zero. Additional invented operations are penalized by the exact-order-and-no-duplicates check. Counts of information flows and their directions are checked independently.

Results and original model traces are written incrementally to `instance/benchmark-reunions-v1/`. Completed evaluations are resumable when the extraction code has not changed. Cached model responses and repeated evaluation are not independent model runs. An altered prompt or extraction code invalidates the previous development evaluation; any validation meeting used to design a fix becomes development evidence and requires a new reserved validation set.

This is a small synthetic transcript benchmark, not an audio recognition benchmark or a guarantee for arbitrary real meetings. Passing it establishes only the stated target on this sample. The model weights are unchanged. Earlier K42 and L27 recordings remain regression tests because their failures informed implementation changes.

Normal requests retain the 1,500-token output limit. Small single-block retries allow 3,000 tokens and at most 12 facts to bound repetitive output. Dense inputs can still exceed this representation; the benchmark covers short natural-language meetings with two sequential operations, rather than arbitrary routing graphs.
