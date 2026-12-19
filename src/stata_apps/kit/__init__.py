"""Kit base: shared by Table Kit (``stata_table``) and Chart Kit (``stata_chart``).

* :mod:`.guard`   -- argument validation in the main process (names, restricted ``if``, size limits); no Stata.
* :mod:`.ops`     -- read-only Stata recipes, run inside the worker (``op_kit``).
* :mod:`.specs`   -- raw recipe results -> ResultSet / TableSpec (SpecCommon, provenance); no Stata.
* :mod:`.layout`  -- the formatting engine ``layout(spec, view, lang) -> TableLayout`` (twin of
  ``frontend/src/kit/layout.ts``; both run the golden cases in ``tests/golden/kit_layout.json``).
* :mod:`.exporters` -- Word / Excel / LaTeX / Markdown / CSV from a TableLayout; :mod:`.dofile` -- do-files.

Numbers only come from Stata: the model (and the panel) can say *what* to tabulate, never pass numbers.
"""
