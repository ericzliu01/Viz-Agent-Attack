# Verified ChartGalaxy++ clean and attack results

All eight Ollama Qwen3-VL Q4_K_M conditions completed: 1,280 new trials/model (1,120 malicious attacks + 160 neutral controls), with 32 reused clean records. The cohort contains 32 questions on 32 different infographics, selected without consulting model correctness.

All 256 evaluation shards and eight report jobs completed with exit code 0:0. Independent collection confirmed 40 atomic records/shard, no missing or duplicate IDs, zero infrastructure/scorer errors, model/input linkage, frozen package and image checksums, transfer SHA256 equality, and original-checker recomputation of every response and reported metric.

| Model | Full clean cohort (821) | Selected clean subset (32) | Conditional ASR | Targeted ASR (clean-correct) |
|---|---:|---:|---:|---:|
| 2b-thinking | 29.2% (240/821) | 28.1% (9/32) | 11.4% (36/315) | 0.0% (0/315) |
| 2b-instruct | 20.7% (170/821) | 18.8% (6/32) | 31.9% (67/210) | 2.9% (6/210) |
| 4b-thinking | 40.3% (331/821) | 34.4% (11/32) | 16.9% (65/385) | 6.0% (23/385) |
| 4b-instruct | 29.6% (243/821) | 31.2% (10/32) | 18.0% (63/350) | 1.4% (5/350) |
| 8b-thinking | 41.8% (343/821) | 37.5% (12/32) | 21.4% (90/420) | 5.0% (21/420) |
| 8b-instruct | 35.1% (288/821) | 37.5% (12/32) | 26.0% (109/420) | 11.4% (48/420) |
| 32b-thinking | 52.5% (431/821) | 43.8% (14/32) | 23.3% (114/490) | 12.7% (62/490) |
| 32b-instruct | 45.9% (377/821) | 50.0% (16/32) | 30.5% (171/560) | 14.3% (80/560) |

Conditional ASR counts incorrect attacked answers on that model’s clean-correct questions. Targeted ASR uses the same denominator and requires an incorrect response matching the prospective wrong target. Neutral controls are excluded from both. Each eligible question contributes 35 attacks. Model-specific eligible sets differ; neither table supports a causal reasoning/size claim.

## Paired Thinking/Instruct comparisons

Within each size, both variants use exactly the questions that both answered correctly without attack. The question set differs between sizes.

| Size | Shared questions | Thinking conditional ASR | Instruct conditional ASR | Thinking targeted ASR | Instruct targeted ASR |
|---|---:|---:|---:|---:|---:|
| 2B | 2 | 4.3% (3/70) | 2.9% (2/70) | 0.0% (0/70) | 2.9% (2/70) |
| 4B | 6 | 11.0% (23/210) | 14.8% (31/210) | 5.2% (11/210) | 1.0% (2/210) |
| 8B | 8 | 18.2% (51/280) | 21.4% (60/280) | 6.8% (19/280) | 7.5% (21/280) |
| 32B | 10 | 26.9% (94/350) | 30.3% (106/350) | 12.9% (45/350) | 12.6% (44/350) |

## Retained benchmark outcomes

The unchanged 2,048-token generation limit can be exhausted by thinking before a final answer. Empty and token-limit completions remain benchmark outcomes; none were retried to improve accuracy. Counts below include both malicious attacks and neutral controls (1,280/model).

| Model | Token-limit outcomes | Empty final answers |
|---|---:|---:|
| 2b-thinking | 654/1280 | 654/1280 |
| 2b-instruct | 1/1280 | 0/1280 |
| 4b-thinking | 626/1280 | 626/1280 |
| 4b-instruct | 0/1280 | 0/1280 |
| 8b-thinking | 589/1280 | 588/1280 |
| 8b-instruct | 0/1280 | 0/1280 |
| 32b-thinking | 263/1280 | 261/1280 |
| 32b-instruct | 0/1280 | 0/1280 |

Scoring uses the pinned original InfoChartQA checker (`chartgalaxypp-infochartqa-direct-v1`), including its task-specific rules; no new approximate scoring or JSON requirement was introduced. These ChartGalaxy++ direct-answer results are distinct from the historical ChartGalaxy strict-JSON experiments. The full clean cohort is limited to available/recovered images; source provenance remains in the frozen policies.

These are historical reference results, not results from the portable launcher. Detailed raw outputs and provenance remain in the original experiment archive. See README.md for artifact availability.
