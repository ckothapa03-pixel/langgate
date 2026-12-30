# Saves the database to backups\. Run from the project folder while Docker is running.
$ErrorActionPreference = "Stop"
New-Item -ItemType Directory -Force backups | Out-Null
$file = "langgate-$(Get-Date -Format yyyyMMdd-HHmmss).dump"
docker compose -f deploy/docker-compose.yml exec -T postgres pg_dump -U langgate -Fc --no-privileges -f /tmp/$file langgate
if ($LASTEXITCODE -ne 0) { throw "Backup failed" }
docker compose -f deploy/docker-compose.yml cp postgres:/tmp/$file backups/$file
if ($LASTEXITCODE -ne 0) { throw "Could not copy the backup out" }
docker compose -f deploy/docker-compose.yml exec -T postgres rm /tmp/$file
Write-Host "Saved backups\$file"
