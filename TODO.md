# AI Linux Operations Engineer — Todo List

Actionable checklist of everything **still needed to be done**, ordered by priority, importance, and phase ([README.md](README.md)).

---

## 1. Configuration & Setup (`P1 — High Priority`)

- [ ] **Externalize SSH & LLM config + add CLI flags (`argparse` + `.env`)** (`ssh_connector.py`, `ai_analyzer.py`, `investigation_planner.py`, `linux_agent.py`)
  - *Why necessary:* Replace hardcoded `HOST`, `USERNAME`, `KEY_PATH`, `MODEL`, and Ollama URL with `.env` defaults and CLI flags (`--host`, `--user`, `--port`, `--key`, `--model`, `--ollama-host`, `--question`, `--profile`) so GitHub users don't have to edit source code.
- [ ] **Support `~/.ssh/config` aliases & multi-server inventory** (`ssh_connector.py`, `inventory.yaml`)
  - *Why important:* Lets operators target named hosts (`--target web-01`) instead of typing raw IPs/keys every time.
- [ ] **Remove leftover backup clutter from disk** (`*.bak`, `backups/`)
  - *Why recommended:* Already ignored in `.gitignore`, so deleting them keeps the local working tree clean.

---

## 2. Finish Phase 2 — Troubleshooting Agent (`P2 — Medium Priority`)

- [ ] **Add `network`, `systemd` & `OOM` profiles + multi-issue detection** (`diagnostic_profiles.py`, `metric_validator.py`, `evidence_engine.py`)
  - *Why important:* Real incidents often involve network sockets (`ss -tulnp`, `ip -s link`), failed services (`systemctl --failed`, `journalctl -p err`), OOM kills (`dmesg -T`), or combined CPU + memory pressure.
- [ ] **Add remote tool pre-flight checks** (`diagnostic_collector.py`, `ssh_connector.py`)
  - *Why important:* Detect missing utilities (`iostat`, `pidstat`, `journalctl`) cleanly and show actionable install/permission hints.
- [ ] **Redact secrets before sending outputs to LLMs** (`redactor.py`, `ai_analyzer.py`, `investigation_planner.py`)
  - *Why necessary for safety:* Masks tokens, passwords, and private keys from logs/process args before LLM calls.
- [ ] **Abstract LLM client for model/provider flexibility** (`ai_analyzer.py`, `investigation_planner.py`)
  - *Why recommended:* Allows switching easily from `qwen3:1.7b` to stronger local models (`qwen3:8b`, `llama3.1`) or OpenAI-compatible APIs via config.
- [ ] **Add non-interactive `--json` output & exit codes (`0`/`1`/`2`)** (`linux_agent.py`)
  - *Why recommended:* Enables running health checks inside cron jobs, CI pipelines, and alert webhooks.
- [ ] **Support multi-step iterative hypothesis loops** (`linux_agent.py`, `investigation_planner.py`, `investigation_executor.py`)
  - *Why important:* Allows bounded multi-turn investigation (hypothesis → follow-up → re-evaluate) beyond a single 2-command round.
- [ ] **Upgrade `report_validator.py` with numeric & entity cross-checking** (`report_validator.py`)
  - *Why important:* Verifies numbers, percentages, and device/mount names cited by the LLM directly against `validated_metrics`.
- [ ] **Convert `test_*.py` into offline `pytest` unit tests** (`test_validator.py`, `test_planner.py`, `test_evidence.py`, `diagnostics.json`)
  - *Why necessary for maintainability:* Uses mocked SSH/Ollama fixtures so tests run offline without passphrases.

---

## 3. Build Phase 3 — Remediation Agent (`Safety-First Order`)

- [ ] **[Critical / Necessary First] Remediation allowlist, destructive-command blocklist, least-privilege SSH & immutable audit log** (`remediation_policy.py`, `audit_logger.py`, `docs/`)
  - *Why necessary:* Must exist *before* any state-changing command can run—blocks destructive commands (`rm -rf`, `mkfs`, `dd`, `shutdown`), documents non-root permissions, and logs every action (`timestamp`, `host`, `root_cause`, `command`, `approved_by`, `exit_code`).
- [ ] **[High / Essential] Structured remediation proposals** (`remediation_planner.py`)
  - *Why important:* Proposes fixes tied strictly to `verified_evidence` with risk levels (`low`/`medium`/`high`), dry-run previews, and rollback steps.
- [ ] **[High / Necessary] Interactive human-in-the-loop approval & execution** (`remediation_executor.py`, `linux_agent.py`)
  - *Why necessary:* Requires explicit operator confirmation before executing any fix command over SSH.
- [ ] **[Medium / Important] Post-remediation health re-verification** (`linux_agent.py`, `evidence_engine.py`)
  - *Why important:* Re-runs diagnostics after a fix to verify recovery or warn to roll back.

---

## 4. Build Phase 4 — Preventive Engineer (`Dependency Order`)

- [ ] **[High / Necessary Foundation] Investigation report persistence & baseline history** (`report_writer.py`, `linux_agent.py`)
  - *Why necessary:* Trend detection and automation depend on stored history; saves timestamped JSON/Markdown reports (`reports/<host>_<timestamp>.json|.md`).
- [ ] **[Medium / Important] Recurring incident & trend detection** (`incident_analyzer.py`)
  - *Why important:* Scans saved reports to detect repeated bottlenecks, disk growth trends, or chronic service failures.
- [ ] **[Low / Recommended] Preventive script & Ansible playbook generation** (`automation_generator.py`)
  - *Why recommended:* Generates syntax-checked (`ansible-lint` / `bash -n`) Ansible playbooks, systemd timers, or monitoring scripts for recurring issues.
