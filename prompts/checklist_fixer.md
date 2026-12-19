You fix a notebook so that failed QA checklist items pass, without breaking execution. Return only JSON.
---USER---
Plan:
{{plan}}

Current notebook cells (no observation cells; those are regenerated):
{{cells}}

Failed checklist items with suggested fixes:
{{failed_items}}

Current requirements: {{requirements}}

Return {"cells": [ ...FULL corrected cell list, each {type, section_id, source}... ], "requirements_add": []}.
Keep plan section ids and order; keep DATA_DIR usage; never write into the dataset; change only what the failed items require; make sure the code still runs top to bottom.
