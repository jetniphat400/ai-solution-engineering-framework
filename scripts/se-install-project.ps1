<#
.SYNOPSIS
  Installs the SE hook files into a target project's .claude folder.
.DESCRIPTION
  Copies se_hook.py, settings.json (from settings.template.json with {{PYTHON}} resolved), the independent-reviewer
  agent, se-models.json and a se-version stamp. All destinations are checked first: if any exists, the conflicts are
  listed and nothing is changed. Does not create .se\ and does not edit the target's .gitignore.
  -Python: interpreter to wire into the hooks (default: the first real `python` on PATH; the WindowsApps stub is rejected;
  version must be 3.8 or newer). -DryRun validates everything and writes nothing.
  Windows PowerShell 5.1 compatible. Exit codes: 0 ok, 1 refused or failed.
#>
[CmdletBinding()]
param(
    [Parameter(Mandatory = $true)][string]$Target,
    [string]$Python,
    [switch]$DryRun
)
$ErrorActionPreference = 'Stop'

function Fail([string]$Message) {
    [Console]::Error.WriteLine("se-install-project: $Message")
    exit 1
}

$Repo = Split-Path -Parent $PSScriptRoot
$Src = @{
    Hook     = Join-Path $Repo 'ai-engineering\hooks\se_hook.py'
    Template = Join-Path $Repo 'templates\project\.claude\settings.template.json'
    Agent    = Join-Path $Repo 'templates\project\.claude\agents\independent-reviewer.md'
    Models   = Join-Path $Repo 'templates\project\.claude\se-models.json'
    Version  = Join-Path $Repo 'VERSION'
}
foreach ($k in $Src.Keys) {
    if (-not (Test-Path -LiteralPath $Src[$k] -PathType Leaf)) { Fail "repository file missing: $($Src[$k])" }
}
if (-not (Test-Path -LiteralPath $Target -PathType Container)) { Fail "-Target '$Target' is not an existing directory." }
$Target = (Resolve-Path -LiteralPath $Target).ProviderPath

# ---- Python ----
function Test-WindowsAppsStub([string]$Path) { return $Path -match '\\WindowsApps\\' }

if ($Python) {
    if (-not (Test-Path -LiteralPath $Python -PathType Leaf)) { Fail "-Python '$Python' does not exist." }
    $py = [System.IO.Path]::GetFullPath($Python)
} else {
    $py = $null
    foreach ($c in @(Get-Command python -All -ErrorAction SilentlyContinue)) {
        if ($c.CommandType -eq 'Application' -and $c.Source -and -not (Test-WindowsAppsStub $c.Source)) { $py = $c.Source; break }
    }
    if (-not $py) { Fail "no usable 'python' on PATH (the WindowsApps stub does not count). Pass -Python <path>." }
    $py = [System.IO.Path]::GetFullPath($py)
}
if (Test-WindowsAppsStub $py) { Fail "'$py' is the Microsoft Store stub, not a real Python. Pass -Python <path>." }
$verOut = $null
try { $verOut = (& $py -c "import sys;print(sys.version_info[:2])" 2>$null | Out-String).Trim() } catch { $verOut = $null }
if ($verOut -notmatch '^\((\d+),\s*(\d+)\)$') { Fail "could not read the Python version from '$py' (got: '$verOut')." }
$major = [int]$Matches[1]; $minor = [int]$Matches[2]
if ($major -lt 3 -or ($major -eq 3 -and $minor -lt 8)) { Fail "Python $major.$minor at '$py' is too old; 3.8 or newer is required." }

# ---- destinations: refuse on any conflict, before writing anything ----
$ClaudeDir = Join-Path $Target '.claude'
$Dest = [ordered]@{
    Hook     = Join-Path $ClaudeDir 'hooks\se_hook.py'
    Settings = Join-Path $ClaudeDir 'settings.json'
    Agent    = Join-Path $ClaudeDir 'agents\independent-reviewer.md'
    Models   = Join-Path $ClaudeDir 'se-models.json'
    Version  = Join-Path $ClaudeDir 'se-version'
}
$conflicts = @($Dest.Values | Where-Object { Get-Item -LiteralPath $_ -Force -ErrorAction SilentlyContinue })
if ($conflicts.Count -gt 0) {
    [Console]::Error.WriteLine('se-install-project: these files already exist; nothing was changed:')
    foreach ($c in $conflicts) { [Console]::Error.WriteLine("  $c") }
    exit 1
}

# ---- build content in memory and validate before the first write ----
$sha = (& git -C $Repo rev-parse HEAD 2>$null | Out-String).Trim()
if ($LASTEXITCODE -ne 0 -or $sha -notmatch '^[0-9a-f]{40}$') { Fail "could not read the repository commit SHA with git." }
$versionText = (Get-Content -LiteralPath $Src.Version -Raw).Trim()
$escaped = $py.Replace('\', '\\').Replace('"', '\"')
$template = [System.IO.File]::ReadAllText($Src.Template)
if ($template -notmatch '\{\{PYTHON\}\}') { Fail 'settings template has no {{PYTHON}} placeholder.' }
$settingsText = $template.Replace('{{PYTHON}}', $escaped)
try { $null = $settingsText | ConvertFrom-Json } catch { Fail "generated settings.json would not be valid JSON: $($_.Exception.Message)" }
$stamp = "version=$versionText`ncommit=$sha`n"

if ($DryRun) {
    Write-Host "dry run: nothing written. Python: $py ($major.$minor). Would create:"
    foreach ($d in $Dest.Values) { Write-Host "  $d" }
    exit 0
}

# ---- write ----
$created = New-Object System.Collections.ArrayList
$noBom = New-Object System.Text.UTF8Encoding($false)
function Rollback {
    foreach ($f in $created) { Remove-Item -LiteralPath $f -Force -ErrorAction SilentlyContinue }
}
try {
    foreach ($d in @((Split-Path -Parent $Dest.Hook), (Split-Path -Parent $Dest.Agent))) {
        New-Item -ItemType Directory -Path $d -Force | Out-Null
    }
    Copy-Item -LiteralPath $Src.Hook -Destination $Dest.Hook;    [void]$created.Add($Dest.Hook)
    [System.IO.File]::WriteAllText($Dest.Settings, $settingsText, $noBom); [void]$created.Add($Dest.Settings)
    Copy-Item -LiteralPath $Src.Agent -Destination $Dest.Agent;  [void]$created.Add($Dest.Agent)
    Copy-Item -LiteralPath $Src.Models -Destination $Dest.Models; [void]$created.Add($Dest.Models)
    [System.IO.File]::WriteAllText($Dest.Version, $stamp, $noBom); [void]$created.Add($Dest.Version)

    $written = Get-Content -LiteralPath $Dest.Settings -Raw | ConvertFrom-Json
    $wired = @($written.hooks.PSObject.Properties | ForEach-Object { $_.Value } | ForEach-Object { $_.hooks } | ForEach-Object { $_.command })
    if ($wired.Count -eq 0 -or @($wired | Where-Object { $_ -ne $py }).Count -gt 0) {
        throw "settings.json does not point every hook at '$py'."
    }
} catch {
    Rollback
    Fail "install failed and the files created by this run were removed: $($_.Exception.Message)"
}
Write-Host "installed into $ClaudeDir (Python $py, version $versionText, commit $sha)"
exit 0
