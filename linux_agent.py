import argparse
import json
import sys

from ai_analyzer import analyze_server
from config import ConfigError, load_config, reset_config
from diagnostic_collector import collect_diagnostics
from diagnostic_profiles import detect_issue, is_troubleshooting_question
from evidence_engine import evaluate_evidence
from fault_injector import (
    SCENARIO_TO_PROFILE,
    FaultInjectionError,
    FaultSpec,
    verify_fault_detection,
)
from investigation_executor import execute_investigation
from investigation_planner import plan_investigation
from metric_validator import collect_failed_commands, validate_diagnostics
from report_validator import validate_ai_report
from server_resolver import (
    ServerResolutionError,
    format_available_servers,
    resolve_server,
)
from ssh_connector import connect_ssh


def _build_parser():
    parser = argparse.ArgumentParser(
        description="AI-Based Linux System Diagnostics Agent"
    )
    parser.add_argument(
        "-q", "--question", help="Troubleshooting question (skips interactive prompt)"
    )
    parser.add_argument(
        "-s", "--server", help="Target server name, alias, IP, or numeric index"
    )
    parser.add_argument(
        "-c", "--config", help="Path to centralized JSON configuration file"
    )
    parser.add_argument("-m", "--model", help="Override AI model name (e.g. qwen3:8b)")
    parser.add_argument("--endpoint", help="Override AI/Ollama endpoint URL")
    parser.add_argument(
        "--list-servers",
        action="store_true",
        help="List configured servers and exit",
    )
    parser.add_argument(
        "--json",
        action="store_true",
        help="Output final investigation or fault verification result as JSON",
    )
    parser.add_argument(
        "--inject-fault",
        choices=sorted(SCENARIO_TO_PROFILE),
        help="Run controlled fault injection and evidence verification scenario",
    )
    parser.add_argument(
        "--duration",
        type=int,
        help="Fault injection duration in seconds (bounded by config max_duration_seconds)",
    )
    parser.add_argument(
        "--enable-fault-injection",
        action="store_true",
        help="Explicitly authorize fault injection for this run (requires authorized test server)",
    )
    parser.add_argument(
        "--no-ai",
        action="store_true",
        help="Skip AI analysis during fault injection verification",
    )
    return parser


def _run_fault_verification(args, cfg):
    server_cfg = resolve_server(
        args.question or "", cfg, explicit_target=args.server
    )
    duration = args.duration or cfg.fault_injection.default_duration_seconds
    spec = FaultSpec(
        scenario=args.inject_fault,
        duration_seconds=duration,
        work_dir=cfg.fault_injection.work_dir,
    )
    result = verify_fault_detection(
        server_config=server_cfg,
        spec=spec,
        config=cfg,
        explicit_enable=args.enable_fault_injection,
        run_ai=not args.no_ai,
    )
    if args.json:
        print(json.dumps(result, indent=2))
        return 0 if result["passed"] else 1

    print("\n" + "=" * 50)
    print("       FAULT INJECTION VERIFICATION")
    print("=" * 50)
    print(f"Scenario: {result['scenario']} (profile: {result['profile']})")
    print(f"Target:   {result['server']} ({result['host']}, env={result['target_environment']})")
    print(f"Checks:   {json.dumps(result['checks'])}")
    for detail in result["pressure_check"].get("details", []):
        print(f"  - {detail}")
    print(f"Evidence Status: {result['verified_evidence'].get('status')}")
    print(f"Root Cause:      {result['verified_evidence'].get('root_cause')}")
    if result["report_warnings"]:
        print("\nReport Warnings:")
        for w in result["report_warnings"]:
            print(f"  [WARNING] {w}")
    print(f"\nVerification Passed: {result['passed']}")
    return 0 if result["passed"] else 1


def main(argv=None):
    parser = _build_parser()
    args = parser.parse_args(argv)

    overrides = {}
    if args.model:
        overrides["model"] = args.model
    if args.endpoint:
        overrides["endpoint"] = args.endpoint
    if args.enable_fault_injection:
        overrides["fault_injection_enabled"] = True

    try:
        cfg = load_config(config_path=args.config, overrides=overrides)
        reset_config(cfg)
    except ConfigError as error:
        print(f"Configuration error: {error}", file=sys.stderr)
        return 2

    if args.list_servers:
        print("\nConfigured Servers:")
        print(format_available_servers(cfg))
        return 0

    if args.inject_fault:
        try:
            return _run_fault_verification(args, cfg)
        except (ServerResolutionError, FaultInjectionError, Exception) as error:
            print(f"\nFault injection verification failed: {error}", file=sys.stderr)
            return 1

    if not args.json:
        print("\n" + "=" * 50)
        print("       AI LINUX OPERATIONS ENGINEER")
        print("=" * 50)

    question = (
        args.question.strip()
        if args.question is not None
        else input("\nWhat would you like to investigate?\n> ").strip()
    )

    if not question:
        print("Please enter a troubleshooting question.")
        return 1

    if not is_troubleshooting_question(question):
        print(
            "\nHello! Please ask a Linux troubleshooting or health-check question.\n"
            "Examples:\n"
            "  - Check server 2\n"
            "  - Why is the app server CPU usage high?\n"
            "  - Why is the DB server slow?\n"
            "  - Analyze disk performance on the web server"
        )
        return 0

    ssh = None

    try:
        # STEP 1: Resolve target server and detect the issue
        server_cfg = resolve_server(question, cfg, explicit_target=args.server)
        issue = detect_issue(question)

        if not args.json:
            print(
                f"\nResolved server: {server_cfg.name} "
                f"({server_cfg.host}:{server_cfg.port}, env={server_cfg.environment})"
            )
            print(f"Detected issue: {issue.upper()}")

        # Open a single SSH session for the entire investigation
        ssh = connect_ssh(server_config=server_cfg)

        # STEP 2: Collect initial diagnostics
        if not args.json:
            print("\n[1/5] Collecting initial diagnostics...")
        diagnostics = collect_diagnostics(
            issue, ssh=ssh, server_config=server_cfg
        )

        # STEP 3: Validate metrics and evaluate evidence for all profiles
        if not args.json:
            print("\n[2/5] Validating metrics and evidence...")
        validated_metrics = validate_diagnostics(issue, diagnostics)
        diagnostics["validated_metrics"] = validated_metrics

        verified_evidence = evaluate_evidence(issue, diagnostics)
        diagnostics["verified_evidence"] = verified_evidence

        # STEP 4: Plan additional investigation
        if not args.json:
            print("\n[3/5] Planning additional investigation...")
        plan = plan_investigation(question, diagnostics)

        if not args.json:
            print("\nAI Investigation Plan:")
            print(f"Commands: {plan['commands']}")
            print(f"Reason: {plan['reason']}")

        # STEP 5: Execute approved additional commands on the same SSH session
        if plan["commands"]:
            if not args.json:
                print("\nExecuting additional diagnostics...")
            additional_results = execute_investigation(
                plan["commands"],
                ssh=ssh,
                server_config=server_cfg,
            )
            diagnostics["additional_investigation"] = additional_results
            diagnostics["validated_metrics"]["failed_commands"] = (
                collect_failed_commands(diagnostics)
            )
            for cmd_id, item in additional_results.items():
                if item.get("exit_code", 0) != 0:
                    verified_evidence["findings"].append(
                        f"Follow-up command '{item.get('command', cmd_id)}' "
                        f"failed (exit code {item.get('exit_code')})."
                    )
        elif not args.json:
            print("\nNo additional investigation required.")

    except KeyboardInterrupt:
        print("\nInvestigation interrupted by user.")
        return 130

    except (ServerResolutionError, Exception) as error:
        print(f"\nAgent execution failed: {error}", file=sys.stderr)
        return 1

    finally:
        if ssh is not None:
            ssh.close()

    try:
        # STEP 6: Generate AI analysis
        if not args.json:
            print("\n[4/5] Generating AI analysis using Ollama...")
        analysis = analyze_server(question, diagnostics)

        # STEP 7: Validate AI report across all profiles
        if not args.json:
            print("\n[5/5] Validating AI report...")
        warnings = validate_ai_report(analysis, diagnostics)

        if args.json:
            print(
                json.dumps(
                    {
                        "server": server_cfg.name,
                        "host": server_cfg.host,
                        "issue": issue,
                        "plan": plan,
                        "verified_evidence": diagnostics.get("verified_evidence"),
                        "validated_metrics": diagnostics.get("validated_metrics"),
                        "warnings": warnings,
                        "analysis": analysis,
                    },
                    indent=2,
                )
            )
            return 0

        # Display validation warnings
        if warnings:
            print("\n" + "=" * 50)
            print("       AI REPORT VALIDATION WARNINGS")
            print("=" * 50)

            for warning in warnings:
                print(f"[WARNING] {warning}")

            print(
                "\nAI conclusions require review. "
                "Do not execute remediation based on this report."
            )

        # Display verified diagnostic findings
        print("\n" + "=" * 50)
        print("       VERIFIED DIAGNOSTIC FINDINGS")
        print("=" * 50)

        evidence = diagnostics.get("verified_evidence")

        if evidence:
            print(f"\nStatus: {evidence['status']}")
            print(f"Root Cause: {evidence['root_cause']}")

            print("\nEvidence:")
            for finding in evidence["findings"]:
                print(f"- {finding}")
        else:
            print(
                "\nStructured evidence is not available "
                "for this diagnostic profile."
            )

        # Display AI recommendations
        print("\n" + "=" * 50)
        print("       AI ANALYSIS (UNVERIFIED)")
        print("=" * 50)

        print(analysis)

        print("\n" + "=" * 50)
        print("       INVESTIGATION COMPLETED")
        print("=" * 50)
        return 0

    except KeyboardInterrupt:
        print("\nInvestigation interrupted by user.")
        return 130

    except Exception as error:
        print(f"\nAgent execution failed: {error}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    sys.exit(main())
