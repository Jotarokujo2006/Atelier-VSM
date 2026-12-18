# Audio pipeline evaluation — 2026-12-05

## Transcription

On five two-minute SUMM-RE development excerpts (four difficult, one medium),
the same automatic Community-1 speaker timelines were reused for both Whisper
variants. Scores are micro-averaged over reference words.

| Metric | Small / beam 1 | Large-v3 / beam 5 |
|---|---:|---:|
| WER | 41.56% | 34.45% |
| cpWER | 53.79% | 48.30% |
| DER | 31.01% | 31.01% |

## Speaker diarization

The original VBx clustering configuration is threshold 0.60, Fa 0.07, Fb 0.80,
minimum active fraction 0.20. The adaptive candidate uses only the model's
initial prediction to select the clustering configuration:

- One or no initial speakers: keep the original result.
- Exactly two initial speakers and at most 5% predicted speech overlap:
  threshold 0.60, Fa 0.12, Fb 0.40, minimum active fraction 0.10.
- Otherwise: threshold 0.65, Fa 0.12, Fb 0.80, minimum active fraction 0.20.

A guard retains the original result if a proposed clustering adds more than
two speakers on the low-overlap branch or one on the general branch, or
removes more than one speaker. This safeguard was added after the initial
validation exposed severe over-clustering on a noisy recording.

The shorter clean-speech cutoff helps preserve short interventions, while the
more conservative configuration prevents some over-clustering on noisy,
overlapping meetings. The model weights are unchanged and acoustic features
are reused for the second clustering pass. Annotated speaker counts are never
provided to the inference algorithm.

### Development recordings (5 × 120 s)

| Metric | Original | Adaptive candidate |
|---|---:|---:|
| DER | 22.09% | 18.74% |
| Exact speaker counts | 1/5 | 5/5 |
| cpWER, fixed ASR and attribution procedure | 35.80% | 31.88% |

| Recording | Annotated speakers | Original detected / DER | Adaptive detected / DER |
|---|---:|---:|---:|
| 034a_EBRH | 4 | 2 / 17.57% | 4 / 12.03% |
| 032a_EARH | 3 | 2 / 15.14% | 3 / 14.78% |
| 033a_EBRH | 3 | 2 / 19.50% | 3 / 18.34% |
| 004c_PAPH | 4 | 3 / 33.93% | 4 / 23.96% |
| 006b_EADH | 4 | 4 / 22.48% | 4 / 22.48% |

These are tuning-set results, not independent test performance.

### Additional development checks (2 × 120 s)

On 011c_ECPL and 017a_EBRZ, the original adaptive rule over-clustered the
second recording (8 speakers rather than the baseline's 5, against 3
annotated speakers). The guard retains the baseline result for this case.
The guarded version obtains 29.91% DER versus 30.14% for the original,
and the exact speaker count improves from 0/2 to 1/2. These recordings were
used to design the safeguard and are therefore not independent validation.

### Final validation (2 × 120 s, rule frozen before scoring)

| Recording | Annotated speakers | Original detected / DER | Guarded adaptive detected / DER |
|---|---:|---:|---:|
| 020c_EBPZ | 4 | 2 / 35.68% | 2 / 35.68% |
| 036c_EAPH | 4 | 2 / 43.04% | 3 / 36.18% |
| Overall | — | 39.80% | 35.96% |

The guarded adaptive rule is the release default. It reduced DER on the final
validation pair, but did not recover all speakers. Across the four additional
long recordings (including the two used to design the guard), DER was 35.28%
before and 33.13% after; exact counts were 0/4 and 1/4. The small final pair
cannot establish generalization beyond this corpus. No parameters were changed
after scoring the final validation pair.

### Short-dialogue sanity checks (4 × 30 s)

Four separately annotated contiguous audio clips were cropped from other
SUMM-RE meetings, two with one speaker and two with two speakers. The original
and adaptive profiles each obtained 14.23% DER and 3/4 exact speaker counts.
Neither correctly counted the noisy first one-speaker recording. All profiles
were scored against the same four cropped reference timelines.

### Frozen full-pipeline comparison (2026-12-06)

Six additional French meeting excerpts (12 minutes), not used to tune the
release configuration. Original Small/beam 1 and original diarization versus
Large-v3/beam 5 and guarded adaptive diarization. All six completed.

| Metric | Original | Final |
|---|---:|---:|
| WER | 34.77% | 31.71% |
| DER | 29.15% | 24.39% |
| cpWER | 51.00% | 40.57% |
| Exact speaker counts | 2/6 | 4/6 |

The final pipeline reduces cpWER by 20.5% relative, but does not improve every
recording. These are general French meetings, not industrial VSM recordings.

### Metric interpretation and limitations

DER includes overlap and has zero tolerance collar. WER tokenizes casefolded
French text and strips punctuation; number forms can still count as errors.
cpWER optimally permutes anonymized speaker labels. These recordings are all
from SUMM-RE development data, not a held-out test split or customer VSM audio.
An overlap flag does not mean overlapping voices have been transcribed
separately. Numerical values and low-confidence passages require review.
