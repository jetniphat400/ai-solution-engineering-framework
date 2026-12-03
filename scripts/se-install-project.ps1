<#
.SYNOPSIS
  Installs the SE hook files into a target project's .claude folder.
.DESCRIPTION
  Copies se_hook.py, settings.json (from settings.template.json with {{PYTHON}} resolved), the independent-reviewer
  agent, se-models.json and a se-version stamp, plus the project AGENTS.md, CLAUDE.md and docs\STATE.md, SPEC.md and
  PLAN.md templates. All destinations are checked first: if any exists, the conflicts are
  listed and nothing is changed. Does not create .se\ and does not edit the target's .gitignore.
  -Python: interpreter to wire into the hooks (default: the first real `python` on PATH; the WindowsApps stub is rejected;
  version must be 3.8 or newer). -DryRun validates everything and writes nothing.
  -UpdatePython: for an already-installed project, change only the interpreter (`command`) of the hook entries whose args
  run .claude/hooks/se_hook.py; the interpreter is validated exactly as for install. Every other setting, including
  user-added hooks (even ones that use the same interpreter path), is left as it is. A project with no installed se hook
  is refused and nothing is changed.
  Windows PowerShell 5.1 compatible. Exit codes: 0 ok, 1 refused or failed.
#>
[CmdletBinding()]
param(
    [Parameter(Mandatory = $true)][string]$Target,
    [string]$Python,
    [switch]$DryRun,
    [switch]$UpdatePython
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
    Agents   = Join-Path $Repo 'templates\project\AGENTS.md'
    ClaudeMd = Join-Path $Repo 'templates\project\CLAUDE.md'
    State    = Join-Path $Repo 'templates\project\docs\STATE.md'
    Spec     = Join-Path $Repo 'templates\project\docs\SPEC.md'
    Plan     = Join-Path $Repo 'templates\project\docs\PLAN.md'
}
if (-not $UpdatePython) {
    foreach ($k in $Src.Keys) {
        if (-not (Test-Path -LiteralPath $Src[$k] -PathType Leaf)) { Fail "repository file missing: $($Src[$k])" }
    }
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

# ---- -UpdatePython: change only the interpreter of the installed se hook entries ----
function Get-SeHookEntries($Config) {
    # Entries (hook objects) whose args run .claude/hooks/se_hook.py. Identified by args, never by the command value.
    $found = New-Object System.Collections.ArrayList
    if ($null -eq $Config -or $null -eq $Config.hooks) { return ,$found }
    foreach ($ev in @($Config.hooks.PSObject.Properties)) {
        foreach ($group in @($ev.Value)) {
            foreach ($h in @($group.hooks)) {
                if ($null -eq $h -or $h.command -isnot [string] -or $null -eq $h.args) { continue }
                foreach ($a in @($h.args)) {
                    if ($a -is [string] -and $a.Replace('\', '/').EndsWith('.claude/hooks/se_hook.py')) { [void]$found.Add($h); break }
                }
            }
        }
    }
    return ,$found
}
function ConvertTo-JsonString([string]$Value) { return (ConvertTo-Json -InputObject $Value -Compress) }

if ($UpdatePython) {
    $settingsPath = Join-Path (Join-Path $Target '.claude') 'settings.json'
    if (-not (Test-Path -LiteralPath $settingsPath -PathType Leaf)) { Fail "no installed se hook: '$settingsPath' does not exist. Nothing was changed." }
    $raw = [System.IO.File]::ReadAllText($settingsPath)
    try { $cfg = $raw | ConvertFrom-Json } catch { Fail "'$settingsPath' is not valid JSON ($($_.Exception.Message)). Nothing was changed." }
    $entries = Get-SeHookEntries $cfg
    if ($entries.Count -eq 0) { Fail "no installed se hook: no hook entry in '$settingsPath' runs .claude/hooks/se_hook.py. Nothing was changed." }
    $toChange = @($entries | Where-Object { $_.command -cne $py })
    if ($toChange.Count -eq 0) { Write-Host "already up to date: all $($entries.Count) se hook entries use $py. Nothing changed."; exit 0 }
    if ($DryRun) { Write-Host "dry run: nothing written. Would change $($toChange.Count) of $($entries.Count) se hook entries to $py ($major.$minor)."; exit 0 }

    # Text-level edit only when every occurrence of each old command (as a JSON string) belongs to an se entry; this keeps
    # the file otherwise byte-identical. Otherwise round-trip through ConvertTo-Json -Depth 100 (5.1 truncates deeper).
    $newText = $raw
    $textSafe = $true
    $newQ = ConvertTo-JsonString $py
    foreach ($old in @($toChange | ForEach-Object { $_.command } | Select-Object -Unique)) {
        $oldQ = ConvertTo-JsonString $old
        $inFile = ([regex]::Matches($raw, [regex]::Escape($oldQ))).Count
        $mine = @($entries | Where-Object { $_.command -ceq $old }).Count
        if ($inFile -ne $mine) { $textSafe = $false; break }
        $newText = $newText.Replace($oldQ, $newQ)
    }
    if (-not $textSafe) {
        foreach ($h in $toChange) { $h.command = $py }
        $newText = ($cfg | ConvertTo-Json -Depth 100) + "`n"
    }
    try { $check = $newText | ConvertFrom-Json } catch { Fail "updated settings.json would not be valid JSON; nothing was changed." }
    $after = Get-SeHookEntries $check
    if ($after.Count -ne $entries.Count -or @($after | Where-Object { $_.command -cne $py }).Count -gt 0) {
        Fail 'updated settings.json would not point every se hook entry at the new interpreter; nothing was changed.'
    }
    [System.IO.File]::WriteAllText($settingsPath, $newText, (New-Object System.Text.UTF8Encoding($false)))
    Write-Host "updated $($toChange.Count) of $($entries.Count) se hook entries in $settingsPath to $py (Python $major.$minor; $(if ($textSafe) { 'text edit' } else { 'json rewrite' }))"
    exit 0
}

# ---- destinations: refuse on any conflict, before writing anything ----
$ClaudeDir = Join-Path $Target '.claude'
$Dest = [ordered]@{
    Hook     = Join-Path $ClaudeDir 'hooks\se_hook.py'
    Settings = Join-Path $ClaudeDir 'settings.json'
    Agent    = Join-Path $ClaudeDir 'agents\independent-reviewer.md'
    Models   = Join-Path $ClaudeDir 'se-models.json'
    Version  = Join-Path $ClaudeDir 'se-version'
    Agents   = Join-Path $Target 'AGENTS.md'
    ClaudeMd = Join-Path $Target 'CLAUDE.md'
    State    = Join-Path $Target 'docs\STATE.md'
    Spec     = Join-Path $Target 'docs\SPEC.md'
    Plan     = Join-Path $Target 'docs\PLAN.md'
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
$createdDirs = New-Object System.Collections.ArrayList   # directories that did not exist before this run, outermost first
$noBom = New-Object System.Text.UTF8Encoding($false)
function Rollback {
    foreach ($f in $created) { Remove-Item -LiteralPath $f -Force -ErrorAction SilentlyContinue }
    # Remove only directories this run created, deepest first, and only if now empty. A pre-existing directory is never touched.
    foreach ($d in @($createdDirs | Sort-Object { $_.Length } -Descending)) {
        if ((Test-Path -LiteralPath $d -PathType Container) -and @(Get-ChildItem -LiteralPath $d -Force -ErrorAction SilentlyContinue).Count -eq 0) {
            Remove-Item -LiteralPath $d -Force -ErrorAction SilentlyContinue
        }
    }
}
try {
    foreach ($d in @((Split-Path -Parent $Dest.Hook), (Split-Path -Parent $Dest.Agent), (Split-Path -Parent $Dest.State))) {
        $missing = @()
        $cur = $d
        while ($cur -and -not (Test-Path -LiteralPath $cur)) { $missing = @($cur) + $missing; $cur = Split-Path -Parent $cur }
        New-Item -ItemType Directory -Path $d -Force | Out-Null
        foreach ($m in $missing) { if ($createdDirs -notcontains $m) { [void]$createdDirs.Add($m) } }
    }
    Copy-Item -LiteralPath $Src.Hook -Destination $Dest.Hook;    [void]$created.Add($Dest.Hook)
    [System.IO.File]::WriteAllText($Dest.Settings, $settingsText, $noBom); [void]$created.Add($Dest.Settings)
    Copy-Item -LiteralPath $Src.Agent -Destination $Dest.Agent;  [void]$created.Add($Dest.Agent)
    Copy-Item -LiteralPath $Src.Models -Destination $Dest.Models; [void]$created.Add($Dest.Models)
    [System.IO.File]::WriteAllText($Dest.Version, $stamp, $noBom); [void]$created.Add($Dest.Version)
    foreach ($k in 'Agents', 'ClaudeMd', 'State', 'Spec', 'Plan') {
        [void]$created.Add($Dest[$k]); Copy-Item -LiteralPath $Src[$k] -Destination $Dest[$k]
    }

    $written = Get-Content -LiteralPath $Dest.Settings -Raw | ConvertFrom-Json
    $wired = @($written.hooks.PSObject.Properties | ForEach-Object { $_.Value } | ForEach-Object { $_.hooks } | ForEach-Object { $_.command })
    if ($wired.Count -eq 0 -or @($wired | Where-Object { $_ -ne $py }).Count -gt 0) {
        throw "settings.json does not point every hook at '$py'."
    }
} catch {
    Rollback
    Fail "install failed and the files and directories created by this run were removed: $($_.Exception.Message)"
}
Write-Host "installed into $ClaudeDir (Python $py, version $versionText, commit $sha)"
exit 0
