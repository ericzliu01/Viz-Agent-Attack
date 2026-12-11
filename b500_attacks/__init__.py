"""MT and TM attacks built inside ChartGalaxy bench500 SVGs.

bench500 (github.com/ChartGalaxy/ChartGalaxy, ``code_generation_benchmark/``)
ships ``chart.svg``, ``chart.png`` and ``data.json`` for 500 infographic
charts. This package turns the tables into multiple-choice tasks (Amar, Eagan
and Stasko categories), finds the SVG marks that encode the table, and builds:

* MT edits on the SVG itself (resized marks, truncated axis, rescaled axis,
  swapped legend colors), each aimed at a bait answer computed from the table;
* TM claims hidden in the SVG markup (``<desc>``, ARIA on a mark, invisible
  SVG text, CSS-hidden SVG text).

Rows use the ``cgpp_drivers`` corpus layout, so ``cgpp_drivers.runner`` runs
them unchanged. See ``notes/b500-svg-attacks-2026-12-11.md``.
"""
