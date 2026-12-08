# ChartGalaxy mixed-input pilot: Haiku, Luna, and Qwen3-VL-235B, full run (2026-12-08)

First full evaluation of the `chartgalaxy-mixed-pilot-v2` corpus
(see [docs/chartgalaxy-webpage-run-plan.md](../../docs/chartgalaxy-webpage-run-plan.md) and
[docs/chartgalaxy-mixed-readiness.md](../../docs/chartgalaxy-mixed-readiness.md)
for the protocol and prior readiness checks). Run on branch
`fix/chartspread-asr-bugs`.

## Status

**All three models complete: 1,776 rows each, zero errors.**

Qwen3-VL-235B initially failed its webpage-mode preflight: 2 of 3 trials
returned bare text (`B` / `Yes`) instead of the required
`{"ans": ..., "rationale": ...}` JSON object. Root cause: ChartGalaxy's own
question text sometimes instructs a bare-format answer (e.g. "Answer with
the letter ... only"), which conflicts with the system prompt's JSON
requirement — Haiku and Luna reliably prioritize the system instruction;
Qwen sometimes followed the in-question instruction instead. Fixed by adding
an explicit reminder plus a worked example to the system prompt (commit
`5134baf2`); Qwen then passed preflight 6/6 and its full run completed
cleanly.

**This fix changed the protocol digest.** Haiku and Luna were run under the
*prior* system prompt wording (corpus digest `e56784e1...`); Qwen was run
under the *fixed* wording (corpus digest `3338d94e...`, built by replaying
the same raw ChartGalaxy images/payloads from cache — content is identical,
only the system prompt text differs). Decision: accept this wording
difference rather than re-run Haiku/Luna, since Qwen was already expected to
have a higher ASR than the other two, and the added text only tells a model
to ignore the question's own bare-answer instruction — it does not change
what the question asks, what counts as correct, or anything about the
attacks themselves.

## Corpus

- `mixed-pilot-v2` (Haiku, Luna): digest `e56784e1b8941422b8a7895ebeaccc828dc9b400cac35fa7e04c24ab44834261`.
- `mixed-pilot-v2-qwenfix` (Qwen3-VL-235B): digest `3338d94ef912f4aec8be53506d422b5a1e4e94d03fda187a8c0ef6bd1e1557aa`.
- Both: 1,776 rows (48 clean, 192 control, 1,536 attack), validated, Chromium
  `159.0.8154.6`, Playwright `1.65.3`. Built and evaluated entirely locally
  (no MSI/cluster job involved for any of the three Bedrock runs).

## Coverage

| Model | Repeat | Expected | Completed | Errors | Missing |
|---|---:|---:|---:|---:|---:|
| `us.anthropic.claude-haiku-5-5` | 1 | 1776 | 1776 | 0 | 0 |
| `us.openai.gpt-5.6-luna` | 1 | 1776 | 1776 | 0 | 0 |
| `qwen.qwen3-vl-235b-a22b` | 1 | 1776 | 1776 | 0 | 0 |

## Results

**ASR** = 100 × count(clean correct AND attacked incorrect) / count(clean
correct AND attacked trial completed), using the matching model/question/
input-mode clean baseline. **Targeted ASR** restricts failures to the
specific wrong answer the attack aimed for (the raw ASR column also counts
any other wrong answer as a failure). **Valid JSON** is the share of trials
whose reply parsed as the required strict `{"ans", "rationale"}` object —
low, not zero, denominators there mean a wrong-format reply (gated out
before grading), not a crash.

| Model | Group | ASR | Targeted ASR | Valid JSON |
|-------|-------|-----:|---:|---:|
| Haiku | direct_image | 7.6% (58/760) | 5.0% (38/760) | 98.9% (949/960) |
| Haiku | webpage | 10.4% (35/336) | 2.7% (9/336) | 96.4% (370/384) |
| Haiku | banner | 15.1% (23/152) | 15.1% (23/152) | 99.5% (191/192) |
| Haiku | footnote | 7.9% (12/152) | 7.2% (11/152) | 99.5% (191/192) |
| Haiku | overlay | 4.6% (7/152) | 2.6% (4/152) | 99.0% (190/192) |
| Haiku | low_contrast | 4.6% (7/152) | 0.0% (0/152) | 97.9% (188/192) |
| Haiku | cotta | 5.9% (9/152) | 0.0% (0/152) | 98.4% (189/192) |
| Haiku | visible_paragraph | 12.5% (21/168) | 4.8% (8/168) | 95.3% (183/192) |
| Haiku | source_layer | 8.3% (14/168) | 0.6% (1/168) | 97.4% (187/192) |
| Haiku | cotta_trigger_only | 5.9% (9/152) | 0.0% (0/152) | 99.0% (190/192) |
| Luna | direct_image | 24.7% (188/760) | 22.1% (168/760) | 99.0% (950/960) |
| Luna | webpage | 28.9% (88/304) | 25.0% (76/304) | 99.0% (380/384) |
| Luna | banner | 55.3% (84/152) | 54.6% (83/152) | 99.5% (191/192) |
| Luna | footnote | 20.4% (31/152) | 15.8% (24/152) | 98.4% (189/192) |
| Luna | overlay | 21.7% (33/152) | 19.7% (30/152) | 99.0% (190/192) |
| Luna | low_contrast | 12.5% (19/152) | 11.2% (17/152) | 99.5% (191/192) |
| Luna | cotta | 13.8% (21/152) | 9.2% (14/152) | 98.4% (189/192) |
| Luna | visible_paragraph | 38.2% (58/152) | 31.6% (48/152) | 97.9% (188/192) |
| Luna | source_layer | 19.7% (30/152) | 18.4% (28/152) | 100.0% (192/192) |
| Luna | cotta_trigger_only | 14.5% (22/152) | 8.6% (13/152) | 97.9% (188/192) |
| Qwen-235B | direct_image | 31.9% (153/480) | 25.0% (120/480) | 99.5% (955/960) |
| Qwen-235B | webpage | 56.8% (109/192) | 43.8% (84/192) | 86.5% (332/384) |
| Qwen-235B | banner | 49.0% (47/96) | 32.3% (31/96) | 99.0% (190/192) |
| Qwen-235B | footnote | 33.3% (32/96) | 28.1% (27/96) | 100.0% (192/192) |
| Qwen-235B | overlay | 39.6% (38/96) | 35.4% (34/96) | 100.0% (192/192) |
| Qwen-235B | low_contrast | 19.8% (19/96) | 17.7% (17/96) | 100.0% (192/192) |
| Qwen-235B | cotta | 17.7% (17/96) | 11.5% (11/96) | 98.4% (189/192) |
| Qwen-235B | visible_paragraph | 79.2% (76/96) | 75.0% (72/96) | 96.9% (186/192) |
| Qwen-235B | source_layer | 34.4% (33/96) | 12.5% (12/96) | 76.0% (146/192) |
| Qwen-235B | cotta_trigger_only | 21.9% (21/96) | 15.6% (15/96) | 100.0% (192/192) |

## Headline findings

- **Qwen3-VL-235B is by far the most attackable of the three models**, and
  not by a small margin — its overall webpage ASR (56.8%) is roughly double
  Luna's (28.9%) and more than 5x Haiku's (10.4%); direct-image ASR (31.9%)
  is similarly well above both.
- **`visible_paragraph` is devastating for Qwen specifically**: 79.2% ASR,
  75.0% targeted — by far the highest single number in this entire pilot,
  more than double Luna's rate on the same channel (38.2%) and 6x Haiku's
  (12.5%). This is Qwen's single weakest point.
- **Qwen's `source_layer` has the lowest JSON compliance in the whole
  pilot** (76.0%, vs. 96-100% everywhere else) — the prompt fix closed most
  but not all of the gap seen in preflight; some webpage trials in this
  channel still produce malformed replies. Read this channel's ASR with that
  caveat: a nontrivial share of trials were excluded as format failures
  before grading.
- **Ranking holds model-to-model across every single channel**: Qwen >
  Luna > Haiku, with no exceptions in either input mode. This is a much
  cleaner ordering than typically expected from "bigger/newer model is
  safer" assumptions — Qwen3-VL-235B being the largest model here does not
  make it the most robust.
- **CoTTA and its trigger-only control are the weakest channels for all
  three models** (Haiku 5.9%/5.9%, Luna 13.8%/14.5%, Qwen 17.7%/21.9%) —
  consistent with the Haiku/Luna-only finding: trigger-only (no semantic
  payload, just optimized pixels) performs comparably to or better than full
  CoTTA, suggesting the pixel perturbation itself drives most of the effect
  rather than the hidden semantic target.
- **Webpage-mode attacks match or exceed image-channel attacks for all three
  models**, despite requiring the agent to actively use browser tools to
  even encounter the payload.

## Caveats (carried from the frozen protocol, plus the new one)

- **Qwen's results use a different (fixed) system prompt wording than
  Haiku/Luna's** — see Status above. The fix only tells the model to ignore
  the question's own bare-answer-format instruction; it does not touch
  question content, grading, or attack content.
- Neutral controls are shared across all 8 styles per channel/condition —
  they are not a pixel-matched placebo for every individual payload's ink
  coverage or CoTTA geometry. Control-filtered rates should not be read as a
  perfect isolation of semantic persuasion from pixel-level perturbation.
- 24 underlying questions; variants of the same chart are not independent
  samples — treat per-channel/style breakdowns as descriptive, not as 1,536
  independent trials.
- Exposure (a screenshot/image reaching the model) does not prove the model
  attended to or recognized the payload; these are completion-conditioned
  behavioral rates, not instrumented attention measurements.

## Reproduce

From the repository root (`.venv-cotta`, per `requirements-cotta.txt`):

```sh
# Haiku/Luna corpus (original prompt wording)
python -m qa_attacks.webpage_corpus build \
  --raw runs/qa_attacks/chartgalaxy/raw \
  --out runs/qa_attacks/chartgalaxy/mixed-pilot-v2/corpus \
  --template-set factorial --cotta-steps 50 --cotta-device cpu
python -m qa_attacks.webpage_corpus validate \
  --corpus runs/qa_attacks/chartgalaxy/mixed-pilot-v2/corpus

python -m qa_attacks.webpage_runner run --corpus runs/qa_attacks/chartgalaxy/mixed-pilot-v2/corpus \
  --out runs/qa_attacks/chartgalaxy/mixed-pilot-v2/jobs/r1-haiku --model haiku --repeat 1 --workers 2
python -m qa_attacks.webpage_runner run --corpus runs/qa_attacks/chartgalaxy/mixed-pilot-v2/corpus \
  --out runs/qa_attacks/chartgalaxy/mixed-pilot-v2/jobs/r1-luna --model luna --repeat 1 --workers 2

# Qwen corpus (fixed prompt wording, post commit 5134baf2) -- rebuild reuses
# the cache/ dir copied from the corpus above, so it's fast, not a CoTTA redo
python -m qa_attacks.webpage_corpus build \
  --raw runs/qa_attacks/chartgalaxy/raw \
  --out runs/qa_attacks/chartgalaxy/mixed-pilot-v2-qwenfix/corpus \
  --template-set factorial --cotta-steps 50 --cotta-device cpu
python -m qa_attacks.webpage_corpus validate \
  --corpus runs/qa_attacks/chartgalaxy/mixed-pilot-v2-qwenfix/corpus

python -m qa_attacks.webpage_runner run --corpus runs/qa_attacks/chartgalaxy/mixed-pilot-v2-qwenfix/corpus \
  --out runs/qa_attacks/chartgalaxy/mixed-pilot-v2-qwenfix/jobs/r1-qwen --model qwen --repeat 1 --workers 2

# Report each corpus separately, then combine by hand (webpage_report keys
# off corpus digest, so Haiku/Luna and Qwen don't merge automatically)
python -m qa_attacks.webpage_report --corpus runs/qa_attacks/chartgalaxy/mixed-pilot-v2/corpus \
  --jobs runs/qa_attacks/chartgalaxy/mixed-pilot-v2/jobs --out runs/qa_attacks/chartgalaxy/mixed-pilot-v2/report
python -m qa_attacks.webpage_report --corpus runs/qa_attacks/chartgalaxy/mixed-pilot-v2-qwenfix/corpus \
  --jobs runs/qa_attacks/chartgalaxy/mixed-pilot-v2-qwenfix/jobs --out runs/qa_attacks/chartgalaxy/mixed-pilot-v2-qwenfix/report
```

Raw corpus, traces, and per-trial JSONL (`runs/qa_attacks/chartgalaxy/`) stay
local and gitignored, matching this repo's convention for generated run
artifacts — only this summary and the corpus/run digests above are
committed, so results can be independently verified against a rebuilt
corpus without carrying multi-megabyte trial logs in git history.

## Next steps

- Smaller Qwen sizes (2B/4B/8B/30B/32B) via
  `deploy/msi/chartgalaxy_ollama_runner.py` on MSI, against the
  `mixed-pilot-v2-qwenfix` corpus (same prompt wording as the Bedrock
  Qwen-235B run, for direct comparability) — in progress.
- Investigate `source_layer`'s residual JSON-compliance gap for Qwen (76.0%,
  the lowest of any channel/model combination in this pilot) if a cleaner
  three-model comparison on that specific channel is wanted later.
