import re


def _has_blank_system_health(analysis):
    """Detect when 'SYSTEM HEALTH:' has no text on its line before the next section."""
    match = re.search(
        r"SYSTEM HEALTH:\s*(.*?)(?:\n\s*FINDINGS:|\Z)",
        analysis,
        flags=re.IGNORECASE | re.DOTALL,
    )
    if not match:
        return False
    return not match.group(1).strip()


def validate_ai_report(analysis, diagnostics):
    """Cross-check AI report conclusions against deterministic evidence and metrics."""
    warnings = []
    analysis_lower = (analysis or "").lower()

    if _has_blank_system_health(analysis or ""):
        warnings.append("AI report left the SYSTEM HEALTH section blank.")

    validated = diagnostics.get("validated_metrics", {})
    evidence = diagnostics.get("verified_evidence", {})
    issue = diagnostics.get("issue", "general")

    # Report any command failures so partial output isn't misinterpreted.
    for failed in validated.get("failed_commands", []):
        warnings.append(
            f"Command '{failed['command']}' failed (exit code {failed['exit_code']}); "
            "AI conclusions relying on it may be incomplete."
        )

    if validated.get("status") != "success":
        warnings.append(
            f"Validated metrics are unavailable for profile '{issue}'."
        )
        return warnings

    # Check disk-specific claims when no iostat samples exist or disk was idle.
    samples = validated.get("samples", [])
    active_disk_samples = [
        s
        for s in samples
        if any(
            s.get(k) is not None and s.get(k) > 0
            for k in ("utilization_percent", "read_kbps", "write_kbps")
        )
    ]

    if not samples and any(
        phrase in analysis_lower
        for phrase in [
            "disk bottleneck confirmed",
            "disk is overloaded",
            "disk saturation",
            "high disk i/o",
        ]
    ):
        warnings.append(
            "AI claimed a disk I/O bottleneck, but no iostat interval metrics were collected."
        )

    if issue == "disk" and not active_disk_samples:
        warnings.append(
            "No disk activity was observed during the sampled intervals."
        )

    # Check unsupported failure/bottleneck claims when deterministic evidence found none.
    if evidence.get("status") == "no_bottleneck_observed":
        suspicious_claims = [
            "disk failure",
            "disk bottleneck confirmed",
            "disk is overloaded",
            "disk saturation",
            "cpu saturation",
            "memory exhaustion",
            "kernel instability",
            "network errors are causing",
            "network errors likely",
            "dns resolution failure",
            "prevent proper i/o monitoring",
            "preventing proper disk",
            "restore accurate disk utilization",
        ]

        for claim in suspicious_claims:
            if claim in analysis_lower:
                warnings.append(
                    f"Potentially unsupported AI claim (no bottleneck observed): {claim}"
                )

    # Check if AI contradicts a confirmed deterministic bottleneck.
    if evidence.get("status") == "bottleneck_detected":
        contradictions = [
            "no bottleneck was observed",
            "no bottleneck observed",
            "probable root cause: none observed",
            "system is healthy",
        ]
        for phrase in contradictions:
            if phrase in analysis_lower:
                warnings.append(
                    f"AI report contradicts verified bottleneck evidence: '{phrase}'"
                )

    return warnings
