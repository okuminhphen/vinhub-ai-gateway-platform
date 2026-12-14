param(
    [Parameter(Mandatory)][string]$Archive,
    [string]$Image = "p135-microbatch-20261213:irt-final"
)
$ErrorActionPreference = "Stop"
$router = (Resolve-Path "$PSScriptRoot/../..").Path
$archivePath = (Resolve-Path -LiteralPath $Archive).Path
foreach ($file in "train/v2/folds_base.json","train/requests_rewritten.jsonl","test/requests_rewritten.jsonl",
                  "train/responses.jsonl.gz","test/responses.jsonl.gz") {
    if (!(Test-Path -LiteralPath (Join-Path $archivePath $file) -PathType Leaf)) { throw "Missing $file" }
}
$name = "irt-trial-" + (Get-Date -Format "yyyyMMdd-HHmmss")
$output = New-Item -ItemType Directory -Path "$router/data/work/$name"
docker run --detach --pull never --name $name --network none --cpus 4 --cpu-shares 128 --memory 3g --memory-swap 3g `
    --cap-drop ALL --security-opt no-new-privileges --no-healthcheck `
    -v "${router}/src:/app/src:ro" -v "${router}/training:/app/training:ro" `
    -v "${router}/configs:/app/configs:ro" -v "${router}/artifacts:/app/artifacts:ro" `
    -v "${archivePath}:/archive:ro" -v "$($output.FullName):/out" `
    $Image nice -n 15 sh -c 'tr -d "\r" < /app/training/v4/train.sh > /tmp/train.sh && exec sh /tmp/train.sh'
if ($LASTEXITCODE -ne 0) { throw "Docker failed to start" }
Write-Output "docker logs -f $name"
Write-Output $output.FullName
