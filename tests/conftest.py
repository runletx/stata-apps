"""Test-wide environment (applied before any test module or server subprocess starts).

* ``STATA_APPS_DEV=1``: the suites still call the developer-only tools (es_estimate, es_fixed_sample) to compare
  numbers; a normal install does not register them (tests/test_release_surface.py checks that).
* Preferences go to a test file and the native folder dialog is never shown during tests.
"""

from __future__ import annotations

import os
from pathlib import Path

os.environ["STATA_APPS_DEV"] = "1"
os.environ.setdefault("STATA_APPS_PREFS_FILE",
                      str(Path(__file__).resolve().parent / "_artifacts" / "prefs-test.json"))
os.environ.setdefault("STATA_APPS_PICKER", "off")
