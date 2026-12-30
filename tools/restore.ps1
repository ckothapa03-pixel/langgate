# Replaces the database with a backup. Example: .\tools\restore.ps1 backups\langgate-....dump
param([Parameter(Mandatory)][string]$File)
$ErrorActionPreference = "Stop"
if (-not (Test-Path $File)) { throw "No such file: $File" }
if ((Read-Host "This REPLACES all current data. Type yes to continue") -ne "yes") { exit }
docker compose -f deploy/docker-compose.yml stop api
docker compose -f deploy/docker-compose.yml cp $File postgres:/tmp/restore.dump
docker compose -f deploy/docker-compose.yml exec -T postgres pg_restore -U langgate -d langgate --no-privileges --clean --if-exists --single-transaction /tmp/restore.dump
$ok = $LASTEXITCODE -eq 0
docker compose -f deploy/docker-compose.yml start api
if (-not $ok) { throw "Restore failed; the database was left as it was" }
Write-Host "Restored $File"
