# Proves a backup can be restored, without touching the real database.
# Run from the project folder while Docker is running: .\tools\test_restore.ps1
$ErrorActionPreference = "Stop"
$compose = "deploy/docker-compose.yml"
$scratch = "langgate_restore_test"
function Run { docker compose -f $compose exec -T postgres @args; if ($LASTEXITCODE -ne 0) { throw "Failed: $args" } }

Run pg_dump -U langgate -Fc --no-privileges -f /tmp/check.dump langgate
Run dropdb -U langgate --if-exists $scratch
Run createdb -U langgate $scratch
try {
    Run pg_restore -U langgate -d $scratch --no-privileges --single-transaction /tmp/check.dump
    foreach ($table in "hitl_requests", "audit_logs", "users") {
        $count = Run psql -U langgate -d $scratch -tAc "SELECT count(*) FROM $table"
        Write-Host "$table restored: $count rows"
    }
    Write-Host "Restore test passed."
} finally {
    Run dropdb -U langgate --if-exists $scratch
    Run rm -f /tmp/check.dump
}
