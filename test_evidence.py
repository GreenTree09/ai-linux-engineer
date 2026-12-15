import json

from diagnostic_collector import collect_diagnostics
from metric_validator import validate_disk_metrics
from evidence_engine import evaluate_disk_evidence

print("Collecting disk diagnostics...")

diagnostics = collect_diagnostics("disk")

diagnostics["validated_metrics"] = (
    validate_disk_metrics(diagnostics)
)

evidence = evaluate_disk_evidence(diagnostics)

print("\nEVIDENCE-BASED DIAGNOSIS")
print("=" * 50)

print(json.dumps(evidence, indent=4))
