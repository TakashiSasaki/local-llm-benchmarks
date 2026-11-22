#requires -Version 7.4
param(
    [Parameter(Mandatory, Position=0)][ValidateSet('start','stop','status')][string]$Action,
    [string]$Workspace,
    [string]$Python = (Join-Path $env:USERPROFILE '.cache\codex-runtimes\codex-primary-runtime\dependencies\python\python.exe')
)

$ErrorActionPreference = 'Stop'
$repository = (Resolve-Path -LiteralPath (Join-Path $PSScriptRoot '..\..')).Path
if (-not $Workspace) { $Workspace = Split-Path -Parent $repository }
$Workspace = (Resolve-Path -LiteralPath $Workspace).Path
$stateDirectory = Join-Path $Workspace 'serving\gemma-dual-gpu'
$runtime = Join-Path $Workspace 'bin\b11960-cuda12.4\llama-server.exe'
$template = Join-Path $repository 'experiments\period-004\configs\gemma-embedding-dual-gpu-router-20261122.ini'
$proxyScript = Join-Path $PSScriptRoot 'inference_proxy.py'
$preset = Join-Path $stateDirectory 'models.ini'
$routerUrl = 'http://127.0.0.1:18081'
$models = @('gemma-4-e4b-mtp', 'embeddinggemma-2')

function Read-ProcessState($Role) {
    $file = Join-Path $stateDirectory "$Role-process.json"
    if (-not (Test-Path -LiteralPath $file)) { return }
    Get-Content -Raw -LiteralPath $file | ConvertFrom-Json
}

function Get-TrackedProcess($Role) {
    $state = Read-ProcessState $Role
    if (-not $state) { return }
    $process = Get-Process -Id $state.pid -ErrorAction SilentlyContinue
    if (-not $process) { return }
    $detail = Get-CimInstance Win32_Process -Filter "ProcessId=$($state.pid)"
    $expected = if ($Role -eq 'router') { $preset } else { $proxyScript }
    if (-not $detail -or $process.StartTime.ToUniversalTime().Ticks.ToString() -ne $state.startedTicks -or
        $detail.ExecutablePath -ne $state.executable -or
        -not $detail.CommandLine -or
        -not $detail.CommandLine.Contains($expected, [StringComparison]::OrdinalIgnoreCase)) {
        throw "Process ownership check failed for $Role PID $($state.pid)."
    }
    $process
}

function Start-TrackedProcess($Role, $Executable, $Arguments, $Environment) {
    $log = Join-Path $stateDirectory "$Role-$(Get-Date -Format 'yyyyMMdd-HHmmss-fff')"
    $options = @{
        FilePath = $Executable
        ArgumentList = $Arguments
        WorkingDirectory = Split-Path -Parent $Executable
        RedirectStandardOutput = "$log.out.log"
        RedirectStandardError = "$log.err.log"
        WindowStyle = 'Hidden'
        PassThru = $true
    }
    if ($Environment) { $options.Environment = $Environment }
    $process = Start-Process @options
    if ($process.HasExited) { throw "$Role exited at startup. See $log.err.log." }
    try {
        @{
            pid = $process.Id
            startedTicks = $process.StartTime.ToUniversalTime().Ticks.ToString()
            executable = $Executable
            stderr = "$log.err.log"
        } | ConvertTo-Json | Set-Content -LiteralPath (Join-Path $stateDirectory "$Role-process.json") -Encoding utf8
    } catch {
        if (-not $process.HasExited) { $process.Kill($true) }
        throw
    }
    $process
}

function Wait-ForHealth($Url, $Process, $Seconds) {
    $deadline = [datetime]::UtcNow.AddSeconds($Seconds)
    while ([datetime]::UtcNow -lt $deadline) {
        if ($Process.HasExited) { throw "PID $($Process.Id) exited while starting $Url." }
        try {
            if ((Invoke-RestMethod -NoProxy -Uri "$Url/health" -TimeoutSec 2).status -eq 'ok') { return }
        } catch {}
        Start-Sleep -Milliseconds 250
    }
    throw "Health check timed out at $Url."
}

function Get-Models {
    (Invoke-RestMethod -NoProxy "$routerUrl/models" -TimeoutSec 3).data
}

function Send-ModelCommand($Command, $Model, $Seconds) {
    $body = @{model=$Model} | ConvertTo-Json -Compress
    Invoke-RestMethod -NoProxy "$routerUrl/models/$Command" -Method Post -ContentType 'application/json' -Body $body -TimeoutSec $Seconds | Out-Null
}

function Stop-ServiceProcesses {
    $proxy = Get-TrackedProcess 'proxy'
    $router = Get-TrackedProcess 'router'
    if ($proxy) {
        $proxy.Kill()
        if (-not $proxy.WaitForExit(5000)) { throw "Proxy did not stop." }
    }
    if ($router) {
        foreach ($model in $models) {
            try { Send-ModelCommand 'unload' $model 5 }
            catch { Write-Verbose "Router unload for $model returned $($_.Exception.Message)" }
        }
        if (-not $router.HasExited) {
            $router.Kill($true)
            if (-not $router.WaitForExit(5000)) { throw "Router did not stop." }
        }
    }
}

function Start-ServiceProcesses {
    if (Get-NetTCPConnection -State Listen -LocalPort 18080,18081 -ErrorAction SilentlyContinue) {
        throw "Ports 18080 and 18081 must be free. Stop the current service before starting the router."
    }
    foreach ($role in @('router','proxy')) {
        if (Get-TrackedProcess $role) { throw "$role is already running." }
    }
    $Python = (Resolve-Path -LiteralPath $Python).Path
    foreach ($file in @($runtime, $template, $proxyScript)) {
        if (-not (Test-Path -LiteralPath $file -PathType Leaf)) { throw "Required file does not exist: $file" }
    }

    $addresses = @(Get-NetIPAddress -AddressFamily IPv4 -AddressState Preferred)
    $lan = @($addresses | Where-Object { $_.IPAddress -match '^192\.168\.' -and $_.InterfaceAlias -ne 'Tailscale' } |
        Select-Object -ExpandProperty IPAddress -Unique)
    $tail = @($addresses | Where-Object { $_.InterfaceAlias -eq 'Tailscale' -and
        $_.IPAddress -match '^100\.(6[4-9]|[7-9][0-9]|1[01][0-9]|12[0-7])\.' } |
        Select-Object -ExpandProperty IPAddress -Unique)
    if (-not ($lan -or $tail)) { throw "No qualified LAN or Tailscale IPv4 address found." }

    $modelDirectory = Join-Path $Workspace 'models'
    $config = [IO.File]::ReadAllText($template)
    foreach ($modelFile in @('gemma-4-E4B-it-Q4_K_M.gguf', 'mtp-gemma-4-E4B-it-BF16-ggml-org.gguf', 'embeddinggemma-2-Q8_0.gguf')) {
        $path = (Resolve-Path -LiteralPath (Join-Path $modelDirectory $modelFile)).Path.Replace('\', '/')
        $pattern = '(?m)^((?:spec-draft-)?model = ).*/' + [regex]::Escape($modelFile) + '(?=\r?$)'
        if ([regex]::Matches($config, $pattern).Count -ne 1) { throw "Model preset entry missing or ambiguous: $modelFile" }
        $config = [regex]::Replace($config, $pattern, {param($match) $match.Groups[1].Value + $path})
    }
    [IO.File]::WriteAllText($preset, $config)
    $cache = Join-Path $stateDirectory 'cache'
    New-Item -ItemType Directory -Force -Path $cache | Out-Null

    try {
        $routerArguments = @(
            '--host','127.0.0.1','--port','18081','--models-preset',('"' + $preset + '"'),
            '--models-max','2','--no-models-autoload','--no-webui','--no-agent'
        )
        $router = Start-TrackedProcess 'router' $runtime $routerArguments @{LLAMA_CACHE=$cache}
        Wait-ForHealth $routerUrl $router 20
        $ids = @(Get-Models | Select-Object -ExpandProperty id)
        if ($ids.Count -ne 2 -or @($models | Where-Object { $_ -notin $ids }).Count) {
            throw 'Router did not register exactly the configured two models.'
        }
        foreach ($model in $models) {
            Send-ModelCommand 'load' $model 45
            $deadline = [datetime]::UtcNow.AddSeconds(45)
            do {
                if ($router.HasExited) { throw 'The model router exited during loading.' }
                $entry = Get-Models | Where-Object id -eq $model
                if ($entry.status.value -eq 'loaded') { break }
                if ([datetime]::UtcNow -ge $deadline) { throw "Model did not load: $model" }
                Start-Sleep -Milliseconds 250
            } while ($true)
        }

        $proxyArguments = @('-B','-u',('"' + $proxyScript + '"'))
        foreach ($ip in $lan) { $proxyArguments += @('--lan', $ip) }
        foreach ($ip in $tail) { $proxyArguments += @('--tailscale', $ip) }
        $proxy = Start-TrackedProcess 'proxy' $Python $proxyArguments
        foreach ($ip in ($lan + $tail)) {
            Wait-ForHealth "http://$($ip):18080" $proxy 10
            Write-Output "OpenAI base URL http://$($ip):18080/v1"
        }
    } catch {
        Stop-ServiceProcesses
        throw
    }
}

if ($Action -eq 'status') {
    foreach ($role in @('router','proxy')) {
        $process = Get-TrackedProcess $role
        if ($process) { Write-Output "$role PID $($process.Id)" }
        else { Write-Output "$role stopped" }
    }
    if (Get-TrackedProcess 'router') {
        Get-Models | Select-Object id, @{Name='status'; Expression={$_.status.value}}
    }
    return
}

New-Item -ItemType Directory -Force -Path $stateDirectory | Out-Null
$lock = [Threading.Mutex]::new($false, 'Local\LocalLLM-GemmaDualGpu-18080')
try {
    try { $locked = $lock.WaitOne(0) }
    catch [Threading.AbandonedMutexException] { $locked = $true }
    if (-not $locked) { throw 'Another service operation is in progress.' }
    if ($Action -eq 'start') { Start-ServiceProcesses }
    else { Stop-ServiceProcesses }
} finally {
    if ($locked) { $lock.ReleaseMutex() }
    $lock.Dispose()
}
