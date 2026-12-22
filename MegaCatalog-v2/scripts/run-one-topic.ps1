param(
  [Parameter(Mandatory = $true)][string]$Name,
  [Parameter(Mandatory = $true)][string]$Slug,
  [Parameter(Mandatory = $true)][string]$Url
)
$ErrorActionPreference = "Stop"
$env:PYTHONPATH = "C:\MegaCatalog-v2"
py -u C:\MegaCatalog-v2\scripts\pipeline_guards.py clean
$env:MC_NEW_NAME = $Name
$env:MC_NEW_SLUG = $Slug
$env:MC_NEW_URL  = $Url
py -u C:\MegaCatalog-v2\scripts\enqueue_one.py
Remove-Item Env:MC_NEW_NAME, Env:MC_NEW_SLUG, Env:MC_NEW_URL -ErrorAction SilentlyContinue
& "C:\MegaCatalog-v2\scripts\run-full-chain.ps1"
