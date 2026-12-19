# Security policy

## Before connecting a client

Enable stata-apps only in AI clients you trust. There is no sandbox. Review commands that may
modify data or files. The example `sysuse auto, clear` replaces the dataset in memory, so save
your work first or use a fresh session.

Stata computes locally. Results returned to the AI client may be sent to its provider and are
subject to that provider’s data handling and privacy policies. Check those policies before
working with sensitive data.

## Scope and threat model

- `stata_run` is **trusted local code execution** by design: it runs arbitrary Stata code (and Stata can run
  shell commands) with your privileges. "The AI client can run code through `stata_run`" is expected behaviour,
  not a vulnerability.
- In scope: anything that lets a party **other than** the local user and their MCP client run Stata code or read
  results, for example through the companion browser server (loopback binding, Host / Origin checks, CSRF,
  single-use link, session cookie; the server opens only links it issued, only in the local default browser), the
  structured panel endpoints (variable-name validation, no free-text
  conditions), or file writes during export (confirmation, absolute paths, no overwrite by default).

## Supported versions

| Version | Supported |
|---|---|
| 0.1.x | Yes |

## Reporting a vulnerability

Please do **not** open a public issue for security problems.

Report privately via **GitHub Private vulnerability reporting** (the repository's **Security** tab ->
"Report a vulnerability"). Include the version, your OS and Stata version,
steps to reproduce, and the impact you expect. You should get a first reply within 7 days.
