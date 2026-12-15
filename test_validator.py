import json

from diagnostic_collector import collect_diagnostics
from metric_validator import validate_disk_metrics

print("Collecting disk diagnostics...")

diagnostics = collect_diagnostics("disk")

results = validate_disk_metrics(diagnostics)

print("\nVALIDATED DISK METRICS")
print("=" * 50)

print(json.dumps(results, indent=4))
