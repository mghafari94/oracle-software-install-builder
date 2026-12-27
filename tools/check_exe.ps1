# Run the built program like on a computer without Python and report the result as workflow annotations.
$ErrorActionPreference = "Stop"
$exe = (Resolve-Path "dist\OracleSoftwareInstallBuilder.exe").Path
$versions = (python -m pip list --format=freeze | Select-String "^(cryptography|paramiko|pyinstaller|PySide6|bcrypt|PyNaCl|cffi)=") -join " "
Write-Host "::notice title=versions::$versions"
$dlls = (python -m PyInstaller.utils.cliutils.archive_viewer -l -b $exe | Select-String "\.(dll|pyd)$" | ForEach-Object { $_.Line.Trim() } |
         Select-String "python|ssl|crypto|_rust|vcruntime|cffi") -join " "
Write-Host "::notice title=bundle::$dlls"
$report = Join-Path $env:RUNNER_TEMP "selfcheck.txt"
$env:PATH = "$env:SystemRoot\System32;$env:SystemRoot"
$p = Start-Process $exe -ArgumentList "--self-check", "`"$report`"" -PassThru
if (-not $p.WaitForExit(90000)) { taskkill /PID $p.Id /T /F; Write-Host "::error::self-check timed out"; exit 1 }
$text = if (Test-Path $report) { Get-Content $report -Raw } else { "no report, exit code $($p.ExitCode)" }
if ($text.Trim() -ne "ok") {
    Write-Host ("::error title=self-check::" + ($text -replace "%", "%25" -replace "`r", "" -replace "`n", "%0A"))
    exit 1
}
Write-Host "::notice title=self-check::ok"
