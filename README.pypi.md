# stata-apps

**The interactive Stata workbench for AI agents.** Run Stata, explore models, and export publication-ready
results directly inside your AI chat or browser.

<img src="https://raw.githubusercontent.com/runletx/stata-apps/v0.1.0/docs/demo/event-study-browser.gif" width="860" alt="Event Study Lab in the companion browser workbench">

*Event Study Lab in the companion browser workbench, with live Stata and synthetic data.*

> **Not affiliated with StataCorp.** stata-apps is an independent open-source project. Stata is a registered
> trademark of StataCorp LLC. You need your own licensed Stata installation; this package does not ship any
> StataCorp files.

## Install

Python 3.11 or 3.12; tested on Windows 11 with Stata 18 MP. The demo below, which needs no Stata, has
also been checked on Ubuntu 24.04.

```bash
uv tool install --python 3.11 stata-apps
# or
pipx install --python 3.11 stata-apps
```

## Try it without Stata

```bash
stata-apps demo --open
```

This opens Event Study Lab in your browser on results recorded earlier with real Stata. Only the recorded
specifications are available and the page is labelled "Mock". Without `--open` it prints a link to open
yourself; press Ctrl+C to quit.

## Connect your AI client

```bash
stata-apps doctor          # finds Stata, checks the setup
stata-apps setup           # preview: what would change in each client's config
stata-apps setup --apply   # write it
```

`setup --apply` adds a `stata-apps` entry to Claude Desktop, Claude Code, Codex, Antigravity and OpenCode,
keeps backups and leaves other entries untouched; `stata-apps setup --rollback` undoes it. Then quit the client
completely and open a new conversation.

## Security

Once connected, the AI client can run any Stata code in your session through `stata_run`, with your
permissions. Enable stata-apps only in AI clients you trust. See
[SECURITY.md](https://github.com/runletx/stata-apps/blob/v0.1.0/SECURITY.md).

## Documentation

- [README on GitHub](https://github.com/runletx/stata-apps/blob/v0.1.0/README.md): features, chart gallery,
  demos, manual configuration and limitations
- [VALIDATION.md](https://github.com/runletx/stata-apps/blob/v0.1.0/VALIDATION.md): how results are checked
  against Stata
- [SECURITY.md](https://github.com/runletx/stata-apps/blob/v0.1.0/SECURITY.md): security model and reporting
- [CHANGELOG.md](https://github.com/runletx/stata-apps/blob/v0.1.0/CHANGELOG.md)

MIT License. Third-party notices: [NOTICE](https://github.com/runletx/stata-apps/blob/v0.1.0/NOTICE).
