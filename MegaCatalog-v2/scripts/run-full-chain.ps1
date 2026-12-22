$ErrorActionPreference = "Stop"
$env:PYTHONPATH = "C:\MegaCatalog-v2"
py -u -m research.gemini_pipeline process-one
py -u -m research.use_case_agent
node C:\MegaCatalog-v2\scripts\run-draft-pipeline.mjs
node C:\MegaCatalog-v2\scripts\export-approved-dataset.mjs
py -u C:\MegaCatalog-v2\scripts\build-full-cards.py
py -u C:\MegaCatalog-v2\scripts\pipeline_guards.py archive
