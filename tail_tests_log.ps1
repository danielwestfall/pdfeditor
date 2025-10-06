# Tail the tests.log file in the workspace
# Usage: .\tail_tests_log.ps1

$log = Join-Path -Path (Get-Location) -ChildPath "tests.log"
if (-not (Test-Path $log)) {
    Write-Host "No tests.log found at $log. Run .\run_tests.ps1 first."
    exit 1
}

Get-Content -Path $log -Wait -Tail 20