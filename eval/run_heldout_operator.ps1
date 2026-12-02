[CmdletBinding()]
param(
    [Parameter(Mandatory = $true)][string]$SealedPath,
    [Parameter(Mandatory = $true)][string]$ExpectedSha256,
    [Parameter(Mandatory = $true)][string]$BudgetUsd,
    [string]$CandidateLock,
    [switch]$PreflightOnly
)

$ErrorActionPreference = 'Stop'
if ($CandidateLock) {
    $CandidateLock = $ExecutionContext.SessionState.Path.GetUnresolvedProviderPathFromPSPath($CandidateLock)
}
$worktree = Split-Path -Parent $PSScriptRoot
$commonGitDir = git -C $worktree rev-parse --path-format=absolute --git-common-dir
if ($LASTEXITCODE -ne 0 -or -not $commonGitDir) {
    throw 'Không xác định được repo gốc từ worktree của script.'
}
$mainRepo = Split-Path -Parent ([string]$commonGitDir)
$python = Join-Path $mainRepo '.venv\Scripts\python.exe'
if (-not (Test-Path -LiteralPath $python -PathType Leaf)) {
    throw 'Thiếu Python tại .venv của repo gốc.'
}

$operatorArgs = @(
    '-X', 'utf8', '-m', 'eval.heldout_operator',
    '--main-repo', $mainRepo,
    '--sealed-path', $SealedPath,
    '--expected-sha256', $ExpectedSha256,
    '--budget-usd', $BudgetUsd
)
if ($PreflightOnly) {
    $operatorArgs += '--preflight-only'
}
if ($CandidateLock) {
    $operatorArgs += @('--candidate-lock', $CandidateLock)
}

$previousEgress = $env:F01_EXTERNAL_EGRESS_APP_IDS
Push-Location -LiteralPath $worktree
try {
    $env:F01_EXTERNAL_EGRESS_APP_IDS = 'pilot_it_helpdesk,pilot_cskh'
    & $python @operatorArgs
    $code = $LASTEXITCODE
} finally {
    $env:F01_EXTERNAL_EGRESS_APP_IDS = $previousEgress
    Pop-Location
}
exit $code
