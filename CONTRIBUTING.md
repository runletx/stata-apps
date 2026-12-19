# Contributing to stata-apps

Thanks for your interest. stata-apps is a small project; issues and pull requests are welcome.

## Ground rules

- **Only claim what is verified.** Documentation and the README list an operating system, Stata version, Python
  version or client as supported only after it has actually been tested. If you test a new environment, please
  report it in an issue (what you ran and what happened); that is a valuable contribution on its own.
- **No AGPL or other copyleft code.** stata-apps is MIT. Do not copy code from projects under incompatible
  licenses (including other Stata MCP servers that use AGPL). Do not commit StataCorp files.
- **Econometric display rules are fixed** (see the README): omitted periods are never drawn as zero, no chart for
  under-identified models, the pre-trend test is never described as "passed", colour never implies a verdict.
  Changes that touch these need a discussion first.
- **Security model**: the panel's endpoints take structured parameters only. Do not add any route that runs
  arbitrary Stata code from the browser.

## Development setup

Windows, a licensed Stata (18 is the reference), [uv](https://docs.astral.sh/uv/) and Node.js 24 (only for the
front end).

```powershell
uv sync                                   # Python 3.11 environment
cd frontend; npm ci; npm run build; cd .. # builds the panel and copies it into src/stata_apps/ui/
```

Set `STATA_APPS_STATA_DIR` (for example `C:\Program Files\Stata18`) and `STATA_APPS_EDITION` if auto-detection
does not find your Stata.

## Tests

```powershell
powershell -ExecutionPolicy Bypass -File scripts\regression.ps1            # everything (needs local Stata)
powershell -ExecutionPolicy Bypass -File scripts\regression.ps1 -NoStata   # what runs without Stata (as in CI)
powershell -ExecutionPolicy Bypass -File scripts\regression.ps1 -Smoke     # plus a clean-venv wheel smoke test
```

- Python tests that need Stata are marked `real_stata`; CI runs `pytest -m "not real_stata"`.
- Front end: `npm test` (unit), `npm run e2e:mock` (Mock engine, no Stata), `npm run e2e` and
  `npm run e2e:browser` (real Stata).
- Tests must never touch real client configs or the real preferences file (use the `STATA_APPS_*` overrides).

## Pull requests

- One topic per pull request; small commits with clear messages.
- Add or update tests with behaviour changes. Run the regression script and paste its summary in the PR.
- UI changes follow `DESIGN_SYSTEM.md`; include before / after screenshots.
