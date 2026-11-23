#requires -Version 7.4
$ErrorActionPreference = 'Stop'
$run = $PSScriptRoot
$exe = 'C:\LocalLLM\bin\b11960-cuda12.4\llama-server.exe'
$arguments = @(
    '--host','127.0.0.1','--port','18092',
    '-m','C:\LocalLLM\models\gemma-4-E4B-it-Q4_K_M.gguf',
    '-c','2048','-np','1','-ngl','all','--fit','off',
    '-ctk','f16','-ctv','f16','--jinja','--no-webui','--no-agent',
    '--no-cache-prompt','--reasoning','off'
)
if (Get-NetTCPConnection -State Listen -LocalPort 18092 -ErrorAction SilentlyContinue) {
    throw 'Port 18092 is already in use.'
}
$process = Start-Process -FilePath $exe -ArgumentList $arguments `
    -WorkingDirectory (Split-Path $exe) `
    -RedirectStandardOutput (Join-Path $run 'logs\A-server.out.log') `
    -RedirectStandardError (Join-Path $run 'logs\A-server.log') `
    -WindowStyle Hidden -PassThru
$state = [ordered]@{
    pid = $process.Id
    started_at = $process.StartTime.ToString('o')
    started_ticks_utc = $process.StartTime.ToUniversalTime().Ticks.ToString()
    executable = $exe
    arguments = $arguments
}
$state | ConvertTo-Json -Depth 4 | Set-Content -LiteralPath (Join-Path $run 'logs\A-server-process.json') -Encoding utf8
$deadline = [datetime]::UtcNow.AddSeconds(30)
do {
    if ($process.HasExited) { throw "Server exited with code $($process.ExitCode)." }
    try {
        $health = Invoke-RestMethod -NoProxy http://127.0.0.1:18092/health -TimeoutSec 2
        if ($health.status -eq 'ok') { break }
    } catch {}
    Start-Sleep -Milliseconds 250
} while ([datetime]::UtcNow -lt $deadline)
if ($health.status -ne 'ok') { throw 'Health check timed out.' }
$state | ConvertTo-Json -Depth 4
