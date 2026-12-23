param(
  [string]$Topic = "AI video editing, subtitles, dubbing and shorts generators",
  [int]$Count = 10
)
$ErrorActionPreference = "Stop"
py -u C:\MegaCatalog-v2\scripts\pipeline_guards.py clean
$env:PYTHONPATH = "C:\MegaCatalog-v2"
$env:MC_TOPIC = $Topic
$env:MC_COUNT = "$Count"
py -u C:\MegaCatalog-v2\scripts\enqueue_batch.py
Remove-Item Env:MC_TOPIC, Env:MC_COUNT -ErrorAction SilentlyContinue
1..$Count | ForEach-Object { py -u -m research.gemini_pipeline process-one }
py -u -m research.use_case_agent
node C:\MegaCatalog-v2\scripts\run-draft-pipeline.mjs
node C:\MegaCatalog-v2\scripts\export-approved-dataset.mjs
py -u C:\MegaCatalog-v2\scripts\build-full-cards.py
py -u C:\MegaCatalog-v2\scripts\pipeline_guards.py archive
