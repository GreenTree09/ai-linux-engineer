from ai_analyzer import analyze_server
from diagnostic_collector import collect_diagnostics
from diagnostic_profiles import detect_issue, is_troubleshooting_question
from evidence_engine import evaluate_evidence
from investigation_executor import execute_investigation
from investigation_planner import plan_investigation
from metric_validator import collect_failed_commands, validate_diagnostics
from report_validator import validate_ai_report
from ssh_connector import connect_ssh


def main():
    print("\n" + "=" * 50)
    print("       AI LINUX OPERATIONS ENGINEER")
    print("=" * 50)

    question = input("\nWhat would you like to investigate?\n> ").strip()

    if not question:
        print("Please enter a troubleshooting question.")
        return

    if not is_troubleshooting_question(question):
        print(
            "\nHello! Please ask a Linux troubleshooting or health-check question.\n"
            "Examples:\n"
            "  - Check overall server health\n"
            "  - Why is CPU load high?\n"
            "  - Is the server running low on memory?\n"
            "  - Why is disk I/O slow?"
        )
        return

    ssh = None

    try:
        # STEP 1: Detect the issue
        issue = detect_issue(question)
        print(f"\nDetected issue: {issue.upper()}")

        # Open a single SSH session for the entire investigation
        ssh = connect_ssh()

        # STEP 2: Collect initial diagnostics
        print("\n[1/5] Collecting initial diagnostics...")
        diagnostics = collect_diagnostics(issue, ssh=ssh)

        # STEP 3: Validate metrics and evaluate evidence for all profiles
        print("\n[2/5] Validating metrics and evidence...")
        validated_metrics = validate_diagnostics(issue, diagnostics)
        diagnostics["validated_metrics"] = validated_metrics

        verified_evidence = evaluate_evidence(issue, diagnostics)
        diagnostics["verified_evidence"] = verified_evidence

        # STEP 4: Plan additional investigation
        print("\n[3/5] Planning additional investigation...")
        plan = plan_investigation(question, diagnostics)

        print("\nAI Investigation Plan:")
        print(f"Commands: {plan['commands']}")
        print(f"Reason: {plan['reason']}")

        # STEP 5: Execute approved additional commands on the same SSH session
        if plan["commands"]:
            print("\nExecuting additional diagnostics...")
            additional_results = execute_investigation(
                plan["commands"],
                ssh=ssh,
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
        else:
            print("\nNo additional investigation required.")

    except KeyboardInterrupt:
        print("\nInvestigation interrupted by user.")
        return

    except Exception as error:
        print(f"\nAgent execution failed: {error}")
        return

    finally:
        if ssh is not None:
            ssh.close()

    try:
        # STEP 6: Generate AI analysis
        print("\n[4/5] Generating AI analysis using Ollama...")
        analysis = analyze_server(question, diagnostics)

        # STEP 7: Validate AI report across all profiles
        print("\n[5/5] Validating AI report...")
        warnings = validate_ai_report(analysis, diagnostics)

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

    except KeyboardInterrupt:
        print("\nInvestigation interrupted by user.")

    except Exception as error:
        print(f"\nAgent execution failed: {error}")


if __name__ == "__main__":
    main()
