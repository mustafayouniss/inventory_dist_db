$ErrorActionPreference = 'Stop'
Set-Location $PSScriptRoot
docker compose up -d
if ($LASTEXITCODE) { throw 'Compose startup failed' }
$ready = $false
for ($i=0; $i -lt 60; $i++) {
    try {
        $null = Invoke-WebRequest -UseBasicParsing 'http://127.0.0.1:8080/health?ready=1' -TimeoutSec 3
        $ready = $true
        break
    } catch {
        if ($i -eq 3) {
            # Cockroach refuses to initialize an already initialized cluster.
            docker compose run --rm init
        }
        Start-Sleep 2
    }
}
if (!$ready) { throw 'Cluster did not become ready' }
docker compose exec -T roach1 ./cockroach node status --insecure
if ($LASTEXITCODE) { throw 'Node check failed' }
foreach ($file in 'schema','seed') {
    Get-Content -Raw "db/$file.sql" | docker compose exec -T roach1 ./cockroach sql --insecure
    if ($LASTEXITCODE) { throw "$file failed" }
}
