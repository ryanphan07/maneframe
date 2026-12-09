<#
One-command local run: checks the setup, starts llama-server if nothing answers, starts the backend on :8000 and
opens the app. Ctrl+C stops only what this script started. Settings come from backend\.env (see .env.example).
#>
$ErrorActionPreference = 'Stop'
$root = $PSScriptRoot
$backend = Join-Path $root 'backend'
$frontend = Join-Path $root 'frontend'
$python = Join-Path $backend 'venv\Scripts\python.exe'
$logDir = Join-Path $root 'logs'
$port = 8000

function Fail($msg) { Write-Host "ERROR: $msg" -ForegroundColor Red; exit 1 }

# Value of KEY in backend\.env, else $default. A real environment variable wins, as it does for the backend.
function Get-Setting($key, $default = $null) {
    $fromEnv = [Environment]::GetEnvironmentVariable($key)
    if ($fromEnv) { return $fromEnv }
    $envFile = Join-Path $backend '.env'
    if (Test-Path $envFile) {
        foreach ($line in Get-Content $envFile) {
            if ($line -match "^\s*$key\s*=\s*(.*?)\s*$") { return $Matches[1].Trim('"', "'") }
        }
    }
    return $default
}

function Test-Url($url) {
    try { Invoke-WebRequest -Uri $url -UseBasicParsing -TimeoutSec 3 | Out-Null; return $true } catch { return $false }
}

# True when something accepts TCP connections on the host and port.
function Test-Port($port, $hostName = '127.0.0.1') {
    $client = New-Object System.Net.Sockets.TcpClient
    try { $client.Connect($hostName, [int]$port); return $true } catch { return $false } finally { $client.Close() }
}

# GET a URL. Returns @{ Code; Body } for any HTTP answer (including 4xx/5xx), $null when nothing answers.
function Get-Http($url) {
    try {
        $r = Invoke-WebRequest -Uri $url -UseBasicParsing -TimeoutSec 3
        return @{ Code = [int]$r.StatusCode; Body = [string]$r.Content }
    } catch {
        $resp = $_.Exception.Response
        if (-not $resp) { return $null }
        $body = ''
        if ($_.ErrorDetails -and $_.ErrorDetails.Message) { $body = $_.ErrorDetails.Message }
        else { try { $body = (New-Object IO.StreamReader($resp.GetResponseStream())).ReadToEnd() } catch {} }
        return @{ Code = [int]$resp.StatusCode; Body = $body }
    }
}

# What answers at the llama-server root: 'ready' (llama-server /health says ok and /v1/models lists a model), 'loading'
# (llama-server still loading weights), 'foreign' (answers HTTP but is not llama-server) or 'none' (no HTTP answer).
function Get-LlamaState($root) {
    $h = Get-Http "$root/health"
    if (-not $h) { return 'none' }
    $j = $null
    try { $j = $h.Body | ConvertFrom-Json } catch {}
    if ($h.Code -eq 503 -and $j -and $j.error -and "$($j.error.message)" -match 'Loading model') { return 'loading' }
    if ($h.Code -ne 200 -or -not $j -or $j.status -ne 'ok') { return 'foreign' }
    $m = Get-Http "$root/v1/models"
    $mj = $null
    try { $mj = $m.Body | ConvertFrom-Json } catch {}
    if ($m -and $m.Code -eq 200 -and $mj -and (($mj.data | Measure-Object).Count -gt 0 -or ($mj.models | Measure-Object).Count -gt 0)) { return 'ready' }
    return 'foreign'
}

# One tiny chat request so the first real window does not pay for loading weights into the GPU. Best effort: a
# failure is reported and ignored, since the real run will surface any actual model problem.
function Invoke-Warmup($llmBase, $model, $apiKey) {
    Write-Host 'Warming up the model...'
    $body = @{ model = $model; max_tokens = 1; temperature = 0
               messages = @(@{ role = 'user'; content = 'Say hi.' })
               chat_template_kwargs = @{ enable_thinking = $false } } | ConvertTo-Json -Depth 6
    $sw = [Diagnostics.Stopwatch]::StartNew()
    try {
        Invoke-RestMethod -Uri "$($llmBase.TrimEnd('/'))/chat/completions" -Method Post -Body $body `
            -ContentType 'application/json' -Headers @{ Authorization = "Bearer $apiKey" } -TimeoutSec 120 | Out-Null
        Write-Host ("Model warm ({0:N1} s)." -f $sw.Elapsed.TotalSeconds)
    } catch { Write-Host "Warm-up request failed (continuing): $($_.Exception.Message)" -ForegroundColor Yellow }
}

# --- checks ---
if (-not (Test-Path $python)) {
    Fail 'No venv at backend\venv. Run: cd backend; python -m venv venv; venv\Scripts\Activate.ps1; pip install -r requirements.txt'
}
$ffmpegPath = Get-Setting 'FFMPEG_PATH'
if ($ffmpegPath) {
    if (-not (Test-Path $ffmpegPath)) { Fail "FFMPEG_PATH does not exist: $ffmpegPath" }
} elseif (-not (Get-Command ffmpeg -ErrorAction SilentlyContinue)) {
    & $python -c "import imageio_ffmpeg; imageio_ffmpeg.get_ffmpeg_exe()" 2>$null
    if ($LASTEXITCODE -ne 0) { Fail 'ffmpeg not found. Install it (winget install Gyan.FFmpeg) or set FFMPEG_PATH in backend\.env.' }
}
if (-not (Test-Path (Join-Path $frontend 'dist\index.html'))) {
    Write-Host 'Frontend build missing; building it...'
    Push-Location $frontend
    try {
        if (-not (Test-Path 'node_modules')) { npm install; if ($LASTEXITCODE -ne 0) { Fail 'npm install failed' } }
        npm run build
        if ($LASTEXITCODE -ne 0) { Fail 'npm run build failed' }
    } finally { Pop-Location }
}
if (Test-Url "http://127.0.0.1:$port/api/styles") { Fail "Something already answers on port $port. Stop it first." }

New-Item -ItemType Directory -Force $logDir | Out-Null
$started = @()

try {
    # --- llama-server, only when /health does not answer ---
    $llmBase = Get-Setting 'LLM_BASE_URL' 'http://127.0.0.1:8080/v1'
    $llmRoot = $llmBase -replace '/v1/?$', ''
    $llmUri = [uri]$llmRoot
    $llmPort = $llmUri.Port
    $llmHost = $llmUri.Host
    $foreignMsg = "Port $llmPort at $llmHost is held by something that is not llama-server (/health has no llama-server JSON, or /v1/models lists no model). Free the port, or set LLM_BASE_URL in backend\.env to a free one."
    $llmState = Get-LlamaState $llmRoot
    if ($llmState -eq 'foreign') { Fail $foreignMsg }
    # Taken but not speaking HTTP, or a llama-server still loading: give it 30 s, then stop.
    if ($llmState -eq 'loading' -or ($llmState -eq 'none' -and (Test-Port $llmPort $llmHost))) {
        Write-Host "Port $llmPort is in use; waiting up to 30 s for $llmRoot/health..."
        $portDeadline = (Get-Date).AddSeconds(30)
        while ($llmState -notin 'ready', 'foreign' -and (Get-Date) -lt $portDeadline) { Start-Sleep -Seconds 2; $llmState = Get-LlamaState $llmRoot }
        if ($llmState -eq 'foreign') { Fail $foreignMsg }
        if ($llmState -ne 'ready') { Fail "Port $llmPort is in use by something that does not answer $llmRoot/health. Stop that program, or set LLM_BASE_URL in backend\.env to a free port." }
    }
    if ($llmState -eq 'ready') {
        Write-Host "llama-server already running at $llmRoot; leaving it alone."
    } else {
        $exe = Get-Setting 'LLAMA_SERVER_PATH'
        if (-not $exe) { $cmd = Get-Command llama-server -ErrorAction SilentlyContinue; if ($cmd) { $exe = $cmd.Source } }
        $model = Get-Setting 'LLM_MODEL_PATH'
        $mmproj = Get-Setting 'LLM_MMPROJ_PATH'
        $ctx = Get-Setting 'LLM_CTX' '8192'
        if (-not $exe -or -not (Test-Path $exe)) { Fail 'llama-server not found. Set LLAMA_SERVER_PATH in backend\.env.' }
        if (-not $model -or -not (Test-Path $model)) { Fail 'Model not found. Set LLM_MODEL_PATH in backend\.env.' }
        if (-not $mmproj -or -not (Test-Path $mmproj)) { Fail 'mmproj not found. Set LLM_MMPROJ_PATH in backend\.env.' }
        # Part 1 of a split GGUF (name-00001-of-0000N.gguf): llama-server loads the other parts from the same folder.
        if ($model -match '^(.*)-00001-of-(\d{5})\.gguf$') {
            $stem = $Matches[1]; $parts = [int]$Matches[2]
            if ($parts -ge 2) {  # 2..1 counts down in PowerShell, so a 1-part file would demand a part 2
                foreach ($i in 2..$parts) {
                    $part = '{0}-{1:D5}-of-{2:D5}.gguf' -f $stem, $i, $parts
                    if (-not (Test-Path $part)) { Fail "Split model part $i of $parts is missing: $part (it must sit next to part 1)." }
                }
            }
        }
        $llmLog = Join-Path $logDir 'llama-server.log'
        $llmArgs = @('-m', $model, '--mmproj', $mmproj, '-c', $ctx, '-np', '1', '-ngl', '99', '--host', $llmHost, '--port', $llmPort, '--jinja')
        # Extra llama-server arguments, split on whitespace (so none of them can contain a space), after start.ps1's own.
        $extra = Get-Setting 'LLAMA_EXTRA_ARGS'
        if ($extra) { $llmArgs += @($extra.Trim() -split '\s+') }
        $shown = foreach ($a in @($exe) + $llmArgs) { if ("$a" -match '\s') { '"' + $a + '"' } else { "$a" } }
        Write-Host "llama-server command: $($shown -join ' ')"
        Write-Host "Starting llama-server (log: $llmLog)"
        $llm = Start-Process -FilePath $exe -ArgumentList $llmArgs -PassThru -WindowStyle Hidden `
            -RedirectStandardOutput $llmLog -RedirectStandardError "$llmLog.err"
        $started += $llm
        Write-Host 'Waiting for the model to load...'
        $deadline = (Get-Date).AddMinutes(10)
        while ((Get-LlamaState $llmRoot) -ne 'ready') {
            if ($llm.HasExited) { Fail "llama-server exited (see $llmLog.err)." }
            if ((Get-Date) -gt $deadline) { Fail "llama-server did not become healthy in 10 minutes (see $llmLog.err)." }
            Start-Sleep -Seconds 2
        }
        Write-Host 'llama-server is ready.'
    }

    Invoke-Warmup $llmBase (Get-Setting 'LLM_MODEL' 'local') (Get-Setting 'LLM_API_KEY' 'local-key')

    # --- backend (serves the API and the built frontend) ---
    $apiLog = Join-Path $logDir 'backend.log'
    Write-Host "Starting the backend on port $port (log: $apiLog)"
    $api = Start-Process -FilePath $python -ArgumentList @('-m', 'uvicorn', 'app.main:app', '--port', $port) `
        -WorkingDirectory $backend -PassThru -WindowStyle Hidden `
        -RedirectStandardOutput $apiLog -RedirectStandardError "$apiLog.err"
    $started += $api
    $deadline = (Get-Date).AddSeconds(60)
    while (-not (Test-Url "http://127.0.0.1:$port/api/styles")) {
        if ($api.HasExited) { Fail "Backend exited (see $apiLog.err)." }
        if ((Get-Date) -gt $deadline) { Fail "Backend did not start in 60 seconds (see $apiLog.err)." }
        Start-Sleep -Seconds 1
    }
    Start-Process "http://localhost:$port"
    Write-Host "Maneframe is running at http://localhost:$port. Press Ctrl+C to stop." -ForegroundColor Green
    while (-not $api.HasExited) { Start-Sleep -Seconds 1 }
    Write-Host "The backend exited (see $apiLog.err)." -ForegroundColor Yellow
} finally {
    # Ctrl+C lands here too. Only processes this script started are stopped, with their children.
    foreach ($p in $started) {
        if (-not $p.HasExited) {
            Write-Host "Stopping $($p.ProcessName) (pid $($p.Id))"
            taskkill /PID $p.Id /T /F | Out-Null
        }
    }
}
