<#
.SYNOPSIS
  Installs (or removes) the SE skill into the user's Claude skills folder as a directory junction.
.DESCRIPTION
  Install:   <SkillsDir>\<Name>  ->  junction to -Source (must contain SKILL.md).
             No-op if the target is already a junction to the same Source. Stops, changing nothing, if the
             target exists in any other form.
  Uninstall: removes <SkillsDir>\<Name> only when it is a junction (cmd /c rmdir, never a recursive delete),
             then verifies that -Source is intact. Never touches any other entry in -SkillsDir.
  Windows PowerShell 5.1 compatible. Exit codes: 0 ok / nothing to do, 1 refused or failed.
#>
[CmdletBinding()]
param(
    [string]$Source,
    [string]$Name = 'se',
    [string]$SkillsDir,
    [switch]$Uninstall
)
$ErrorActionPreference = 'Stop'

function Fail([string]$Message) {
    [Console]::Error.WriteLine("se-install-global: $Message")
    exit 1
}

function Normalize([string]$Path) {
    return ([System.IO.Path]::GetFullPath($Path)).TrimEnd('\').ToLowerInvariant()
}

function Get-JunctionTarget($Item) {
    # PowerShell 5.1 exposes the junction target as .Target (string or string[]).
    $t = $Item.Target
    if ($t -is [array]) { $t = $t[0] }
    if ($t) { $t = ([string]$t) -replace '^\\\?\?\\', '' }
    return $t
}

if ([string]::IsNullOrWhiteSpace($Name) -or $Name -match '[\\/:*?"<>|]' -or $Name -eq '.' -or $Name -eq '..') {
    Fail "invalid -Name '$Name'."
}
if (-not $Source) { $Source = Join-Path (Split-Path -Parent $PSScriptRoot) 'skills\se' }
if (-not $SkillsDir) {
    if ($env:CLAUDE_CONFIG_DIR) { $SkillsDir = Join-Path $env:CLAUDE_CONFIG_DIR 'skills' }
    else { $SkillsDir = Join-Path $HOME '.claude\skills' }
}
$SkillsDir = [System.IO.Path]::GetFullPath($SkillsDir)
$Target = Join-Path $SkillsDir $Name

function Source-Intact {
    return (Test-Path -LiteralPath $Source -PathType Container) -and (Test-Path -LiteralPath (Join-Path $Source 'SKILL.md') -PathType Leaf)
}

$existing = Get-Item -LiteralPath $Target -Force -ErrorAction SilentlyContinue
$isJunction = $false
if ($existing) { $isJunction = ($existing.Attributes -band [System.IO.FileAttributes]::ReparsePoint) -and ($existing.LinkType -eq 'Junction') }

if ($Uninstall) {
    if (-not $existing) { Write-Host "not installed: $Target does not exist; nothing to do."; exit 0 }
    if (-not $isJunction) { Fail "$Target is not a junction; refusing to remove it." }
    & cmd.exe /c rmdir "`"$Target`""
    if (Test-Path -LiteralPath $Target) { Fail "could not remove the junction $Target." }
    if (Test-Path -LiteralPath $Source) {
        if (-not (Source-Intact)) { Fail "removed the junction, but the source $Source is no longer intact (SKILL.md missing)." }
        Write-Host "uninstalled: removed junction $Target; source $Source intact."
    } else {
        Write-Host "uninstalled: removed junction $Target (source path $Source does not exist)."
    }
    exit 0
}

# ---- install ----
if (-not (Test-Path -LiteralPath $Source -PathType Container)) { Fail "-Source '$Source' does not exist or is not a directory." }
if (-not (Test-Path -LiteralPath (Join-Path $Source 'SKILL.md') -PathType Leaf)) { Fail "-Source '$Source' does not contain SKILL.md." }
$Source = (Resolve-Path -LiteralPath $Source).ProviderPath

if ($existing) {
    if ($isJunction) {
        $current = Get-JunctionTarget $existing
        if ($current -and (Normalize $current) -eq (Normalize $Source)) {
            Write-Host "already installed: $Target -> $Source"
            exit 0
        }
        Fail "$Target already exists as a junction to a different location ($current); nothing changed."
    }
    Fail "$Target already exists and is not a junction; nothing changed."
}

if (-not (Test-Path -LiteralPath $SkillsDir)) { New-Item -ItemType Directory -Path $SkillsDir | Out-Null }
New-Item -ItemType Junction -Path $Target -Value $Source | Out-Null
$check = Get-Item -LiteralPath $Target -Force
if ($check.LinkType -ne 'Junction' -or -not (Test-Path -LiteralPath (Join-Path $Target 'SKILL.md'))) {
    Fail "junction created but $Target\SKILL.md is not reachable through it."
}
Write-Host "installed: $Target -> $Source"
exit 0
