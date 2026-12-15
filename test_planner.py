import json

from investigation_planner import plan_investigation

with open("diagnostics.json") as file:
    diagnostics = json.load(file)

question = "Why is my disk slow?"

plan = plan_investigation(question, diagnostics)

print("\nAI INVESTIGATION PLAN")
print("=" * 40)

print(json.dumps(plan, indent=4))
