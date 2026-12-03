param(
    [string]$Address = '127.0.0.1:8000'
)

$ErrorActionPreference = 'Stop'
$projectRoot = Split-Path -Parent $PSScriptRoot
$python = Join-Path $projectRoot 'venv\Scripts\python.exe'
$manage = Join-Path $projectRoot 'manage.py'
if (-not (Test-Path -LiteralPath $python -PathType Leaf)) {
    throw 'Missing venv\Scripts\python.exe. Create the project virtual environment and install requirements.txt first.'
}
foreach ($asset in @('web\static\web\react\portal.js', 'web\static\web\react\portal.css', 'web\static\web\marketing\marketing.js', 'web\static\web\marketing\marketing.css')) {
    if (-not (Test-Path -LiteralPath (Join-Path $projectRoot $asset) -PathType Leaf)) {
        throw "Missing compiled asset $asset. Run: pnpm --dir web/frontend build"
    }
}

$runDir = Join-Path ([IO.Path]::GetTempPath()) ('anuvadak-dev-' + [guid]::NewGuid().ToString('N'))
New-Item -ItemType Directory -Path $runDir | Out-Null
$stopFile = Join-Path $runDir 'stop-worker'
$worker = $null
$server = $null
try {
    $workerArgs = @('"' + $manage + '"', 'run_appforge_worker', '--stop-file', '"' + $stopFile + '"')
    $serverArgs = @('"' + $manage + '"', 'runserver', $Address, '--noreload')
    $worker = Start-Process -FilePath $python -ArgumentList $workerArgs -WorkingDirectory $projectRoot -WindowStyle Hidden -PassThru -RedirectStandardOutput (Join-Path $runDir 'worker.out.log') -RedirectStandardError (Join-Path $runDir 'worker.err.log')
    $server = Start-Process -FilePath $python -ArgumentList $serverArgs -WorkingDirectory $projectRoot -WindowStyle Hidden -PassThru -RedirectStandardOutput (Join-Path $runDir 'server.out.log') -RedirectStandardError (Join-Path $runDir 'server.err.log')
    Write-Host "Anuvadak: http://$Address/"
    Write-Host "Logs: $runDir"
    Write-Host 'Press Ctrl+C to stop. The worker finishes its current job before exiting.'
    while ($true) {
        Start-Sleep -Seconds 1
        $worker.Refresh(); $server.Refresh()
        if ($worker.HasExited -or $server.HasExited) {
            throw "A service exited. Inspect the logs in $runDir for the exact prerequisite or error."
        }
    }
}
finally {
    if ($server -and -not $server.HasExited) {
        & taskkill.exe /PID $server.Id /T /F | Out-Null
        $server.WaitForExit()
    }
    if ($worker -and -not $worker.HasExited) {
        New-Item -ItemType File -Path $stopFile -Force | Out-Null
        Write-Host 'Waiting for the worker to finish its current job...'
        $worker.WaitForExit()
    }
}
