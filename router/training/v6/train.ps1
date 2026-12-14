param(
    [Parameter(Mandatory)][string]$V5Run,
    [Parameter(Mandatory)][string]$V6Run,
    [string]$Image = "p135-microbatch-20261213:irt-final"
)
$ErrorActionPreference = "Stop"
$router = (Resolve-Path "$PSScriptRoot/../..").Path
foreach ($name in $V5Run, $V6Run) {
    if ($name -notmatch '^[A-Za-z0-9_-]+$') { throw "Expected a run name under data/work" }
}
$v5 = (Resolve-Path -LiteralPath "$router/data/work/$V5Run").Path
$v6 = (New-Item -ItemType Directory -Path "$router/data/work/$V6Run").FullName
docker run --rm --pull never --network none --cpus 3 --memory 3g --memory-swap 3g `
    -e PYTHONPATH=/app/src -e IRT_ROUTER_NUM_THREADS=3 -e OPENBLAS_NUM_THREADS=2 -e OMP_NUM_THREADS=2 `
    -v "${router}/src:/app/src:ro" -v "${router}/training/v6:/train:ro" `
    -v "${v5}/predictor:/v5/predictor:ro" -v "${v5}/models.json:/v5/models.json:ro" `
    -v "${v6}:/v6" $Image nice -n 15 python /train/train.py
if ($LASTEXITCODE -ne 0) { throw "Training V6 failed" }
