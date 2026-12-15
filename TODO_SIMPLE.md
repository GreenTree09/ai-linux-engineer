# Simple Todo — Need To Do

## Configuration & Setup (`P1`)
- [ ] Externalize SSH host, user, key, and Ollama model/URL into `.env` and CLI flags (`argparse`).
- [ ] Support `~/.ssh/config` aliases and a multi-server inventory file (`--target`).
- [ ] Delete leftover `*.bak` files and `backups/` directory.

## Phase 2 — Troubleshooting Agent (`P2`)
- [ ] Add `network`, `systemd`, and `OOM` diagnostic profiles plus multi-issue detection.
- [ ] Add remote tool pre-flight checks (`iostat`, `pidstat`, `journalctl`) with missing-tool hints.
- [ ] Redact secrets, tokens, and passwords from outputs before sending to the LLM.
- [ ] Abstract the LLM client to support larger local models or OpenAI-compatible APIs.
- [ ] Add non-interactive `--json` output and exit codes (`0`/`1`/`2`) for cron/CI alerts.
- [ ] Support bounded multi-step iterative hypothesis and follow-up loops.
- [ ] Upgrade `report_validator.py` to cross-check numbers, percentages, and device/mount names.
- [ ] Convert `test_*.py` scripts into offline `pytest` unit tests with mocked fixtures.

## Phase 3 — Remediation Agent (`Critical -> Medium`)
- [ ] [Critical - First] Enforce remediation allowlists, destructive-command blocklists, least-privilege SSH, and an immutable audit log.
- [ ] [High] Propose structured fixes grounded in verified evidence with risk levels, dry-run previews, and rollback steps.
- [ ] [High] Require interactive human-in-the-loop approval before running any state-changing command over SSH.
- [ ] [Medium] Re-run diagnostics after remediation to verify the issue is resolved.

## Phase 4 — Preventive Engineer (`High -> Low`)
- [ ] [High - First] Save timestamped JSON/Markdown investigation reports (`reports/`) to build baseline history.
- [ ] [Medium] Analyze saved report history to detect recurring incidents and resource trends.
- [ ] [Low] Generate syntax-checked preventive scripts, systemd checks, or Ansible playbooks.
