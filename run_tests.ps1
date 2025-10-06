# Run pytest and write output to tests.log (uses the configured Python at C:/Python313)
# Usage: .\run_tests.ps1

$ErrorActionPreference = 'Stop'
$log = Join-Path -Path (Get-Location) -ChildPath "tests.log"
if (Test-Path $log) { Remove-Item $log -Force }

Write-Host "Running pytest and writing output to $log..."
# Force headless mode for the app during tests to avoid GUI initialization problems
$env:PDFEDIT_HEADLESS = '1'
& "C:/Python313/python.exe" -m pytest -vv -s *>&1 | Tee-Object -FilePath $log

Write-Host "pytest finished. Log written to $log"