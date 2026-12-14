param(
    [Parameter(Mandatory)][string]$Archive,
    [Parameter(Mandatory)][string]$V4Run,
    [Parameter(Mandatory)][string]$V5Run,
    [string]$Image = "p135-microbatch-20261213:irt-final",
    [switch]$CompareOnly
)
$ErrorActionPreference = "Stop"
$router = (Resolve-Path "$PSScriptRoot/../..").Path
$archivePath = (Resolve-Path -LiteralPath $Archive).Path
foreach ($name in $V4Run, $V5Run) {
    if ($name -notmatch '^[A-Za-z0-9_-]+$') { throw "Use a run name under router/data/work" }
}
$v4 = (Resolve-Path -LiteralPath "$router/data/work/$V4Run").Path
if (!(Test-Path "$v4/checkpoint/v3/emb_rw.npy")) { throw "Missing frozen E5 checkpoint from V4" }
if (!$CompareOnly) {
    New-Item -ItemType Directory -Path "$router/data/work/$V5Run" -ErrorAction Stop | Out-Null
}
$v5 = (Resolve-Path -LiteralPath "$router/data/work/$V5Run").Path
$options = @(
    "run","--rm","--pull","never","--network","none","--cpus","3","--memory","3g","--memory-swap","3g",
    "-e","IRT_ROUTER_NUM_THREADS=3","-e","PYTHONPATH=/app/src:/app/training/v4",
    "-e","OPENBLAS_NUM_THREADS=2","-e","OMP_NUM_THREADS=2",
    "-v","${v4}:/v4:ro","-v","${v5}:/v5","-v","${v4}/checkpoint:/app/data:ro",
    "-v","${router}/src:/app/src:ro","-v","${router}/artifacts:/app/artifacts:ro",
    "-v","${router}/configs:/app/configs:ro","-v","${router}/training:/app/training:ro"
)
if (!$CompareOnly) {
    docker @options -v "${archivePath}/train:/train:ro" $Image nice -n 15 python /app/training/v5/train.py
    if ($LASTEXITCODE -ne 0) { throw "V5 training failed" }
}
docker @options -v "${archivePath}/test:/test:ro" $Image nice -n 15 python /app/training/v5/compare.py
if ($LASTEXITCODE -ne 0) { throw "V5 comparison failed" }
Write-Output "$v5/comparison.json"
