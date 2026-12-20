# AI Linux Operations Engineer

An **AI-powered Linux Operations Engineer** that operates outside a simple chat window and interacts with real Linux systems over SSH.

Instead of acting like a generic chatbot, it logs into a Linux host, collects live system diagnostics, parses and verifies key metrics deterministically, decides if targeted follow-up checks are needed, analyzes the evidence with a local LLM (via Ollama), and validates the AI report against actual measurements before showing probable root causes and safe next steps.

### Example Use Case
1. You ask: `"Why is the server slow?"` (or `"Check overall server health"`, `"Why is disk I/O slow?"`).
2. The agent classifies the issue profile (`general`, `cpu`, `memory`, or `disk`).
3. It connects over SSH, collects initial diagnostics (`uptime`, `top`, `free -m`, `df -h`, `vmstat`, `iostat`, etc.), and runs deterministic metric + evidence checks.
4. An AI investigation planner selects up to 2 safe, allowlisted follow-up commands (e.g., `pidstat`, `journalctl`, `lsblk`) if more evidence is needed.
5. An LLM analyzes the collected outputs and verified metrics to report probable root cause and safe recommended next steps, cross-checked by a report validator.

---

## Project Evolution & Roadmap Status

### Phase 1 — Command Executor (`Achieved`)
- **Achieved:**
  - Secure Paramiko SSH connector with strict host-key verification (`RejectPolicy` against `known_hosts`).
  - Single SSH session reuse across the investigation with SSH-agent support and single-prompt passphrase fallback.
  - Bounded command execution (`LC_ALL=C`, timeouts, 64 KiB output cap, and exit-code tracking).
  - Read-only diagnostic command profiles for `general`, `cpu`, `memory`, and `disk`.

### Phase 2 — Troubleshooting Agent (`Partially Achieved / Work in Progress`)
- **Achieved:**
  - Input intent guard (handles greetings like `"hi"` cleanly without running unnecessary diagnostics) and keyword-based profile detection.
  - Deterministic metric parsers (`iostat -x`, `top`, `uptime`, `nproc`, `vmstat`, `free -m`, `df -h`) and an evidence engine producing `VERIFIED DIAGNOSTIC FINDINGS`.
  - Allowlist-restricted AI investigation planner (`ALLOWED_COMMANDS`) that chooses up to 2 follow-up commands without allowing arbitrary shell generation.
  - Local LLM analysis via Ollama (`qwen3:1.7b`) paired with a post-hoc report validator (`report_validator.py`) that separates **Verified Diagnostic Findings** from **AI Analysis (Unverified)** and warns against unreviewed remediation.
- **To Do (Work in Progress):**
  - Multi-step iterative hypothesis loops (beyond initial collection + one 2-command follow-up round).
  - Expanded diagnostic profiles for **network stats** (`ss`, `ip`), **services** (`systemctl --failed`), and **OOM/application logs**, plus multi-issue detection.
  - Numeric/entity cross-checking in `report_validator.py` against `validated_metrics`.
  - Externalized configuration via `.env` and CLI flags (`--host`, `--user`, `--key`, `--model`, `--question`) instead of editing constants in source files.
  - Offline `pytest` unit tests with mocked fixtures.

### Phase 3 — Remediation Agent (`To Do / Not Started`)
- **To Do:**
  - Structured remediation proposals with risk levels, dry-run previews, and rollback notes.
  - Interactive human-in-the-loop approval workflow before running any state-changing command over SSH.
  - Post-remediation health re-verification.

### Phase 4 — Preventive Engineer (`To Do / Not Started`)
- **To Do:**
  - Persisting timestamped investigation reports (JSON / Markdown) for historical comparison.
  - Detecting recurring incidents across saved reports.
  - Generating preventive automation, systemd timers/monitors, or Ansible playbooks.

---

## Prerequisites

### 1. Local Machine (Where the Agent Runs)
- **Python 3.10+** (tested on Python 3.14)
- **Git**
- **Ollama** installed and running locally on `http://127.0.0.1:11434`
  - Pull the default model:
    ```bash
    ollama pull qwen3:1.7b
    ```

### 2. Target Linux Server (Localhost or Remote Host)
- **OpenSSH Server** running and reachable from your machine.
- Standard Linux diagnostic utilities installed:
  - Core tools: `hostname`, `uptime`, `free`, `df`, `top`, `ps`, `nproc`, `lsblk`, `vmstat`
  - `sysstat` package (for `iostat` and `pidstat`):
    ```bash
    sudo apt update && sudo apt install -y sysstat
    ```
  - `systemd` (`journalctl`) if kernel log inspection is used.

---

## Installation & Setup (From GitHub)

### 1. Clone the Repository
```bash
git clone <your-github-repo-url>
cd ai-linux-engineer
```

### 2. Create a Virtual Environment & Install Dependencies
```bash
python3 -m venv venv
source venv/bin/activate
pip install -r requirements.txt
```

### 3. Configure SSH Key & Known Hosts (Required)
This project enforces `paramiko.RejectPolicy()`, meaning the SSH connection **will reject any host not already present in `~/.ssh/known_hosts`**.

1. Generate a dedicated SSH key (if you don't have one at the configured path):
   ```bash
   ssh-keygen -t ed25519 -f ~/.ssh/ai_linux_engineer -C "ai-linux-engineer"
   ```
2. Copy the public key to the target Linux server (example for `green@127.0.0.1`):
   ```bash
   ssh-copy-id -i ~/.ssh/ai_linux_engineer.pub green@127.0.0.1
   ```
3. Add the target server's host key to `~/.ssh/known_hosts` (and test login):
   ```bash
   ssh -i ~/.ssh/ai_linux_engineer green@127.0.0.1 "hostname"
   ```
   *(Optional)* Load your key into `ssh-agent` so you aren't prompted for a passphrase each run:
   ```bash
   eval "$(ssh-agent -s)"
   ssh-add ~/.ssh/ai_linux_engineer
   ```

### 4. Configure Target Hosts, Models & Settings (Centralized Config)
All AI models, Ollama endpoints, server inventory, SSH defaults, monitoring intervals, and fault-injection guardrails are centralized in [config.py](config.py) and loaded from [config.json](config.json), [`.env.defaults`](.env.defaults), `.env`, environment variables, or CLI flags (precedence: CLI > env vars > `.env` > `.env.defaults` > `config.json` > defaults).

1. Edit [config.json](config.json) (or copy `.env.defaults` to `.env`) to change the AI model (`ai.model`), endpoint (`ai.endpoint`), monitoring intervals (`monitoring`), or add servers (`servers` with `index`, `name`, `host`, `aliases`, `environment`, `allow_fault_injection`)—no Python source edits required.

### 5. Ensure Ollama Is Running
In a separate terminal (or background service):
```bash
ollama serve
```
Verify the model is available:
```bash
ollama list
```

---

## How to Run

Activate your virtual environment and launch the agent:
```bash
source venv/bin/activate
python3 linux_agent.py
```

When prompted, enter a troubleshooting or health-check question:
```text
What would you like to investigate?
> Why is my disk slow?
```

### Example Queries (Single & Multi-Server)
- `"Check server 2."` → resolves server index `2` (`db-server`) and runs `GENERAL` profile
- `"Why is the app server CPU usage high?"` → resolves `app-server` and runs `CPU` profile
- `"Why is the DB server slow?"` → resolves `db-server` and runs `GENERAL` profile
- `"Analyze disk performance on the web server."` → resolves `web-server` and runs `DISK` profile
- `"High CPU and memory usage on app-server"` → runs `COMBINED` profile (`cpu`, `memory`, `disk`, `filesystems`)

### CLI Options
```bash
python3 linux_agent.py --list-servers
python3 linux_agent.py -q "Why is the app server CPU usage high?"
python3 linux_agent.py -s db-server -q "Check disk performance" --model qwen3:8b --json
```

### Controlled Fault Injection & Evidence Validation (Test Environments Only)
Controlled fault injection (`fault_injector.py`) is **disabled by default**, restricted to servers whose `environment` is in `authorized_environments` (e.g. `test`, `lab`, `staging`) with `allow_fault_injection: true`, strictly time-limited, and automatically cleaned up on exit.

Supports `cpu`, `memory`, `disk_io`, `disk_space`, and `combined` scenarios using `stress-ng` and `fio`:
```bash
sudo apt update && sudo apt install -y stress-ng fio
python3 linux_agent.py -s app-server --inject-fault cpu --duration 15 --enable-fault-injection
```

### Running Automated Tests
```bash
python3 -m unittest discover -s tests -v
```

### Understanding the Output
1. **`AI Investigation Plan`**: Shows up to 2 allowlisted follow-up commands chosen by the planner (or `[]` if initial diagnostics are sufficient).
2. **`AI REPORT VALIDATION WARNINGS`** *(shown only if issues are detected)*: Flags blank report sections, failed commands, or unsupported AI claims.
3. **`VERIFIED DIAGNOSTIC FINDINGS`**: Deterministic metrics and rule-based evidence parsed directly from command outputs.
4. **`AI ANALYSIS (UNVERIFIED)`**: LLM-generated summary (`SYSTEM HEALTH`, `FINDINGS`, `PROBABLE ROOT CAUSE`, `RECOMMENDED NEXT STEPS`).

---

## Standalone Utility Scripts

You can also test individual components directly:
- **Test SSH connection & basic commands:**
  ```bash
  python3 ssh_connector.py
  ```
- **Save a raw `general` diagnostic snapshot to `diagnostics.json`:**
  ```bash
  python3 diagnostic_collector.py
  ```
- **Test disk metric parsing (`iostat`):**
  ```bash
  python3 test_validator.py
  ```
- **Test disk evidence evaluation:**
  ```bash
  python3 test_evidence.py
  ```
- **Test AI investigation planner against `diagnostics.json`:**
  ```bash
  python3 test_planner.py
  ```

---

## Project Structure

| File | Purpose |
| :--- | :--- |
| `linux_agent.py` | Main CLI entry point orchestrating the 5-step investigation pipeline |
| `ssh_connector.py` | Paramiko SSH client (`RejectPolicy`) and bounded command runner (`LC_ALL=C`) |
| `diagnostic_profiles.py` | Input intent filter (`is_troubleshooting_question`) and issue profile definitions |
| `diagnostic_collector.py` | Executes initial diagnostic profile commands over SSH |
| `metric_validator.py` | Deterministic parsers for `iostat`, `top`, `uptime`, `nproc`, `vmstat`, `free -m`, `df -h` |
| `evidence_engine.py` | Rule-based evaluation producing verified status, root cause, and findings |
| `investigation_planner.py` | LLM-assisted follow-up planner restricted to `ALLOWED_COMMANDS` |
| `investigation_executor.py` | Executes up to 2 approved follow-up commands over SSH |
| `ai_analyzer.py` | Sends diagnostics + verified evidence to Ollama for analysis |
| `report_validator.py` | Cross-checks AI output against deterministic evidence and command exit codes |
| `TODO.md` / `TODO_SIMPLE.md` | Detailed and one-line prioritized development roadmaps |

---

## Troubleshooting Common Setup Issues

- **`Server '127.0.0.1' not found in known_hosts`:** Run `ssh -i ~/.ssh/ai_linux_engineer <user>@<host>` once manually to trust and save the host key in `~/.ssh/known_hosts`.
- **`iostat: command not found` or `pidstat: command not found`:** Install `sysstat` on the target server (`sudo apt install sysstat`).
- **`journalctl -k` permission error:** Add your SSH user to the `systemd-journal` group (`sudo usermod -aG systemd-journal <user>`) on the target host, or note that kernel logs may be unavailable in restricted environments.
- **Ollama connection error:** Ensure `ollama serve` is running on `127.0.0.1:11434` and `qwen3:1.7b` is downloaded (`ollama pull qwen3:1.7b`).
