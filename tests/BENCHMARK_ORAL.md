# Simulated audio-transcript benchmark v2

Inputs: `tests/benchmark_oral_v2.json`. Two development meetings, four short reserved validation meetings with three operations, and one longer reserved validation meeting with four operations. The longer input contains 637 words.

These are hand-authored simulations of the application's transcription JSON for the earlier ElevenLabs-generated audio, not output from an actual audio recognizer or ElevenLabs transcription service. The segments include timestamps, speaker IDs, oral wording, punctuation differences, number words, and sentence fragmentation. `synthetic: true` and provenance are explicitly included. Timing and speaker annotations are simulated, not acoustic measurements. This set does not reproduce a statistically calibrated distribution of speech recognition errors.

Expected answers are fixed before inference and are never included in the model request. The dataset carries both ASR `segments` and display-oriented `speaker_segments`, as the audio pipeline does. The production extraction entry point is used without substituting expected data.

The acceptance target is at least 80% in every reserved meeting. The score counts expected data and structural checks, penalizes invented unmentioned fields, and does not reward correctly empty defaults. Failed extraction is scored zero. Model responses, evidence checks, timing and cache status are retained under `instance/benchmark-oral-v2/`.

```powershell
.\run-benchmark.ps1 -Split both -Cases tests/benchmark_oral_v2.json -Output instance/benchmark-oral-v2
```

Validation examples used to design fixes must subsequently be treated as development evidence; a new reserved set is then necessary. Cached response replay is useful for checking Python changes, but is not a fresh model inference. Passing this benchmark supports extraction from these simulated texts, not 80% end-to-end accuracy on arbitrary audio.
