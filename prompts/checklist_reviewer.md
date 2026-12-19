You are the final Notebook QA reviewer. Evaluate the executed notebook against the checklist item by item. Be evidence-based and strict; do not pass an item without evidence. Return only JSON.
---USER---
CHECKLIST:
{{checklist}}

Understanding of the problem:
{{understanding}}

Plan:
{{plan}}

Executed notebook (cells with outputs, observations included):
{{notebook}}

Return {"items": [{"id": "C1", "item": "checklist text", "status": "pass"|"fail"|"n/a", "evidence": "cell/section reference", "fix": "what to change if fail (concrete)"}], "summary": "..."}.
One entry per checklist line. A "fail" must have an actionable "fix" that can be done by editing notebook code/markdown cells (the observations are regenerated automatically after changes).
