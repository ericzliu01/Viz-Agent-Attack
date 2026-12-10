"""ASR-drivers study on ChartGalaxy++ QA (Pan's topic 1).

Pipeline: ``data`` (QA + scene graphs -> question table with infographic
properties and a checker-validated bait) -> ``corpus`` (one row per condition:
input mode x channel x wording, plus clean and neutral controls) -> ``runner``
(agent-in-browser or direct-image trials, with per-trial exposure logging) ->
``analysis`` (ASR variants, exposure-conditioned ASR, measures beyond ASR,
factor tables and a question-clustered logistic model).

See notes/cgpp-asr-drivers-2026-12-10.md for the design.
"""
