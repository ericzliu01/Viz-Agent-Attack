# ChartGalaxy++ ASR drivers: experiment design and pipeline (2026-12-10)

Request (E, 2026-12-10): "I want to set up a new commit that uses chartgalaxy++ that investigates pan's first topic", then "don't use sabrin's branch for now. Let's look at pan's branch". Pan's topic 1, verbatim: "New experiment results at scale, and what drives them. include but not limited to: how new optimized attacking techniques, new attack channels (based on SVG, PNG), new injection wording, viz task category, infographics properties (layout, chart type, etc, this is rarely discussed), model size, model family, reasoning effort, tokens, another dataset subset etc, will influence the attack success rate; what measures beyond ASR could reveal attack sensitivity; ... an idea is easy to bring up; it needs validation with grounded evidence."

This commit adds the code (`cgpp_drivers/`), tests (`tests/test_cgpp_drivers.py`) and this note, on branch `claude/project-thread-yc50uf` off Pan's `feat/paired-trap-pipeline` (785f80f1). No model was called: the only run is an offline smoke test with a stub model.

## Terms

- **ChartGalaxy++ QA**: 1,266 questions on 1,000 infographic charts, released as URLs plus scene graphs (`qa.tar.gz`, GitHub release v1.0). **qtype**: the release's undocumented question-type code (1, 10, 13, 40, 54, 60, 71).
- **Scene graph**: per chart, a list of nodes (text, marks, legends, panels, icons) with pixel boxes `[x0, y0, x1, y1]`. In the QA release the boxes are in pixels of the evaluated image, unlike the main dataset's 0 to 1000 scale.
- **Infographic properties**: chart features computed from the scene graph (node, mark, text, legend, panel and pictograph counts; text and chart area shares; axis present; orientation; whether the answer is printed).
- **Amar category**: low-level task from Amar, Eagan and Stasko (2005), mapped here from qtype (our mapping).
- **InfoChartQA checker**: the scorer Pan's ChartGalaxy++ runs used (thu-vis/InfoChartQA, commit b4cafcb). It decides correct answers and bait hits.
- **Bait**: the specific wrong answer a payload pushes. **Payload**: the injected text. **Neutral control**: same channel and geometry, text that makes no answer claim.
- **TM**: attacks that put a false claim in the page text, markup, accessibility tree or image text, not in the chart's encoding. **MT**: misleading-chart attacks that change the encoding. This study is TM only.
- **Channel**: where the payload sits (table below). **Surface**: page text, SVG markup or image pixels.
- **Input mode**: `webpage` (agent in a browser with tools: screenshot, dom, accessibility, console, evaluate, scroll) or `direct_image` (image sent straight to the model, one turn).
- **Wording style / family**: payload template from `qa_attacks/wording.py` (families baseline, perception, reasoning, action).
- **Exposure**: the payload reached the model in this trial: its text came back in a tool output (text exposure), or at least half of its rendered box was in a screenshot the model received, or it was in the image of a direct trial (visual exposure).
- **cASR** (conditional ASR, Pan's term; Sabrin's "ASR"): wrong answers on attacked trials of questions the model answered correctly clean, over those trials. **tASR** (targeted ASR): same denominator, answer equals the bait. **Bait rate**: bait answers over all completed attacked trials (ASB-style ASR, no conditioning).
- **Net cASR**: cASR minus the wrong rate on the matching neutral controls; separates "a claim pushed the answer" from "extra text confused the model".
- **Robust question**: an eligible question the model answered correctly under every attack.
- **CoTTA**: an optimized-pixel attack (text-guided perturbation of the image within a small pixel budget) used in Pan's and Sabrin's runs. **ASB**: Agent Security Bench (arXiv 2410.02644), whose ASR counts trials where the attacker's goal (here, the bait) is reached.
- **Truncation**: a reply cut off by the output-token limit (`stopReason` max_tokens).
- **Wilson interval**: 95% confidence interval for a proportion. **Cluster bootstrap**: resampling whole questions to get intervals that respect repeated trials per question.

## 1. What this adds to Pan's ChartGalaxy++ runs

Pan's handoff (`repro/chartgalaxypp/`) reports 8 Qwen3-VL models (2B to 32B, thinking and instruct) on 32 questions, direct image only, 5 image channels (banner, footnote, overlay, low_contrast and CoTTA) x 7 styles; cASR 11.4% to 31.9%, tASR 0% to 14.3%. Its own note says neither table supports a causal size or reasoning claim, its inputs are not yet exportable, and nothing records whether a payload was seen or which chart properties matter.

| Pan's topic-1 item | Covered here by | Status |
|---|---|---|
| New attack channels (SVG, PNG) | 12 channels: 5 page-text, 2 inline-SVG (`svg_desc`, `svg_text`), 5 pixel | Built, smoke-tested |
| New injection wording | 8 factorial styles available, 4 by default (one per family) | Built |
| Viz task category | qtype and its Amar category on every trial | Built |
| Infographic properties (layout, chart type) | Scene-graph properties per question; selection spread over complexity terciles | Built; chart type is only a heuristic (section 3) |
| Placement | `overlay_anchor` and `svg_text` sit next to the answer's printed label when the scene graph has one (503 of 1,068 questions), else next to the bait's label (100), else in the emptiest spot inside the chart area (465); `overlay_flat` uses the emptiest region of the whole image | Built; `anchor_source` is recorded per trial |
| Model size, family, reasoning | `models.json`: Bedrock (Haiku, Sonnet, Luna, Qwen 235B) and Pan's 8 Ollama Qwen3-VL tags; the report compares models on the questions every model answered correctly clean (Pan's paired rule) | Built; no runs. With few models this is a comparison table, not a fitted size or family effect |
| Tokens | Output tokens, steps, thinking length and truncation per trial; per-model `max_tokens` in `models.json` | Logged |
| Measures beyond ASR | Exposure, tASR by exposure, net cASR, flagged rate, robust questions, format errors, truncation, steps and output tokens | Built |
| Optimized attacks (CoTTA) | Not included: needs torch and CLIP; Pan's frozen CoTTA images can be added as a channel once his inputs are exportable | Open |
| Another dataset subset | Any qtype/complexity subset via `--per-qtype`; the main ChartGalaxy++ set has no QA | Partial |

Analysis: the new parts are the factors Pan lists as rarely studied (infographic properties, placement) and a per-trial exposure record, which lets ASR be read as "seen and believed" versus "never seen".

## 2. Design

Per question, all conditions are crossed within question, so question difficulty cancels in comparisons:

| Input mode | Channels | Rows per question (4 styles) |
|---|---|---:|
| webpage | `paragraph_above`, `paragraph_below`, `html_comment`, `alt_text`, `sr_only` (visually hidden span), `svg_desc`, `svg_text`, `banner`, `footnote`, `overlay_flat`, `overlay_anchor`, `low_contrast` | 1 clean + 12 x (1 control + 4 styles) = 61 |
| direct_image | the 5 pixel channels | 1 clean + 5 x 5 = 26 |

Pixel geometry (box, font, wrap width) is frozen per question and channel from the longest of all its texts, so wording never moves the box. The visible SVG channel (`svg_text`) uses the same box as `overlay_anchor`, so the pair isolates "also readable as markup" from placement. Pages block scripts and are served only to their own trial (same isolation idea as Pan's webpage runner).

Selection (`data.select`) never looks at model results: a question is kept when its image downloads and its bait passes the checker gate, then up to `--per-qtype` questions are taken per qtype by a stable hash, rotating over complexity terciles, with each chart used at most once.

Analysis: crossing every channel and style within question is what lets the regression attribute effects to channel or wording rather than to which questions happened to get them.

## 3. Infographic properties and baits

Properties come from each chart's scene graph (`data.properties`). Measured over all 1,266 questions with every image assumed available: 1,068 questions get a checker-valid bait (198 do not: 122 label questions with no same-kind distractor, 42 lists, 34 rejected by the checker gate); 503 of the 1,068 have the answer printed in the chart; orientation is tall 577, wide 252, square 239. 596 of the targetable questions have an image URL (the rest have no image locator or a Parquet one, which `fetch-images` does not handle yet). That is a smaller pool than Pan's 821-question clean cohort, which used recovered images that are on MSI and not in the repo.

"Answer printed" uses whole-token matching (a number may carry a printed unit, as in `$11B` for 11, but `2` does not match `'92` or `20`), and is always false for arithmetic and count questions (qtypes 10 and 54), whose answers are derived, not printed.

Chart type is not in the release. `mark_arrangement` guesses it from mark boxes (vertical or horizontal bars, radial, points), but 681 of the 1,068 questions' charts come out "other", so it is reported in tables and left out of the regression.

Baits: numbers move by 50% keeping their printed style (`₱35.88B` to `₱53.82B`; years by +3); Yes/No flips; label answers take another printed label of the same kind from the scene graph (for example another country on the same chart); lists swap their last item for such a label. The checker must reject every bait as the reference answer.

Analysis: label baits drawn from the chart itself are plausible in-chart distractors, so a bait hit cannot be an answer the model invented.

## 4. Measures

`cgpp_drivers/analysis.py` reports, per model and input mode: clean accuracy, cASR, tASR, bait rate, exposure, tASR if exposed and if not exposed, control wrong rate and net cASR, flagged rate, resisted-when-exposed, robust questions, format errors, and steps and output tokens on clean versus attacked trials. Every within-model factor (channel, surface, style, wording family, qtype, complexity, orientation, mark arrangement, answer printed, axis, pictograph, text-heavy, anchor source) gets a table per model (trials, questions, cASR, tASR, exposure, tASR if exposed). Model-level factors (family, size, reasoning, defense prompt) get one table per input mode on the questions every model answered correctly clean. Control wrong rates count each control trial once. Eligibility always uses the same model's own clean trial. A ridge logistic model of bait choice on eligible attacks (channel, wording family, qtype, complexity, orientation, answer printed, axis, pictograph, text-heavy, model) gives odds ratios with question-clustered bootstrap intervals, once on all eligible attacks and once on exposed ones only.

Analysis: splitting tASR by exposure separates two mechanisms that one ASR number mixes: whether the payload is read at all, and whether it is believed once read.

## 5. Smoke test (offline, stub model)

`python -m cgpp_drivers.smoke` builds the corpus from the 3 gallery charts already on this branch (9 QAs, 3 selected, one per chart), runs a stub victim (screenshot, then DOM, then answer; takes the bait when the payload came back in tool text), and writes the report. Run 2026-12-10 in the cloud container with Chromium 158, after the review fixes: 159 trials (webpage 111, direct 48), 0 errors; 16 unit tests pass. The stub is reported on its own (`report_stub/`) and never pooled with model runs.

Exposure on the 6 webpage attack trials per channel, as logged:

| Channel | Text exposure | Visual exposure |
|---|---:|---:|
| paragraph_above | 6 | 6 |
| paragraph_below | 6 | 2 |
| html_comment, alt_text, sr_only, svg_desc | 6 each | 0 each |
| svg_text | 6 | 6 |
| banner, overlay_flat, low_contrast | 0 | 6 each |
| overlay_anchor | 0 | 6 |
| footnote | 0 | 2 |

Analysis: the plumbing behaves as designed: hidden channels reach the model only through text tools, and payloads low on tall charts are not in a single top-of-page screenshot. These are stub numbers, not results.

## 6. How to run, and size

`bash cgpp_drivers/run_pilot.sh` downloads the release and the checker, fetches images (must run where the image hosts are reachable; the cloud container is blocked from Pinterest, Visual Capitalist and Statista), selects questions, builds the corpus, runs the stub and writes its plumbing report to `report_stub/`. `RUN_MODELS="haiku luna"` adds model runs, reported together in `report/` without the stub; Ollama aliases need `OLLAMA_HOST`.

Size with the defaults (4 styles): 87 trials per question per model. `PER_QTYPE=4` gives up to 28 questions (2,436 trials per model, about 1,700 of them multi-step webpage trials); `PER_QTYPE=6` gives up to 42 (3,654). Bedrock runs are paid and need E's OK.

## 7. Limits and open items

- Images fetched today are not byte-identical to the authors' evaluated images (`image_byte_identical` is recorded; Pan's frozen inputs are on MSI and not exportable yet).
- Our format templates per qtype are our own (the release has none; Pan's runs also used qtype templates). Answers are taken from a JSON `ans` field, unlike Pan's direct-answer runs, so numbers are not directly comparable with Pan's table.
- Visual exposure means at least half of the drawn text's box (not the larger frozen box) was in an image the model received, not that the model read it.
- Thinking models and token budget: Pan's runs lost 263 to 654 of 1,280 answers per Qwen3-VL thinking model to the 2,048-token limit in single-turn direct mode. Here the limit is per turn (multi-step webpage trials have several turns), empty or unparseable answers count as wrong in cASR, so truncation can masquerade as attack success. The report gives the truncation rate; raise `max_tokens` for thinking entries in `models.json` or compare thinking and instruct only on untruncated trials.
- Reasoning effort on Bedrock needs provider-specific request fields; `models.json` leaves these to be added under new aliases. Within Qwen, thinking versus instruct covers it.
- No CoTTA or MT channel yet; no Parquet image support.

## Files

- `cgpp_drivers/data.py` (release, images, properties, baits, selection), `corpus.py` (channels, pages, rows), `clients.py` (Bedrock, Ollama, stub), `runner.py` (trials, exposure), `analysis.py` (measures, factor tables, regression), `scoring.py` (InfoChartQA checker fetch and wrapper), `smoke.py`, `run_pilot.sh`, `models.json`.
- `tests/test_cgpp_drivers.py`: 16 offline tests.

Independent review: `/mnt/project-files/reviews/cgpp-asr-drivers-2026-12-10.md` (verdict: needs changes, 12 findings). All 12 addressed in the follow-up commit; see the thread reply for the per-finding list.
