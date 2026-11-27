# HVAC Rooftop Locator DELUXE v1.0 - Publicador HTTPS LIVE via Cloudflare Tunnel
$ErrorActionPreference = 'Stop'
$appDir = Split-Path -Parent $MyInvocation.MyCommand.Path
$logDir = Join-Path $appDir '.tile_cache\online_logs'
New-Item -ItemType Directory -Force -Path $logDir | Out-Null

$port = if ($env:PORT) { [int]$env:PORT } else { 8089 }
$listen = Get-NetTCPConnection -LocalPort $port -State Listen -ErrorAction SilentlyContinue | Select-Object -First 1
if (-not $listen) {
    $py = (Get-Command python -ErrorAction SilentlyContinue).Source
    if (-not $py) { throw 'Python no encontrado en PATH.' }
    Start-Process -FilePath $py -ArgumentList "`"$appDir\server.py`"" -WorkingDirectory $appDir -WindowStyle Hidden
    Start-Sleep -Seconds 3
}

$cf = Get-Command cloudflared -ErrorAction SilentlyContinue
if (-not $cf) { throw 'cloudflared no encontrado. Instala cloudflared o despliega via Docker/Render (render.yaml).' }

$cfLog = Join-Path $logDir 'cloudflared.log'
if (Test-Path $cfLog) { Remove-Item $cfLog -Force -ErrorAction SilentlyContinue }
$proc = Start-Process -FilePath $cf.Source -ArgumentList @('tunnel', '--url', "http://127.0.0.1:$port", '--no-autoupdate', '--logfile', $cfLog) -PassThru -WindowStyle Hidden

$liveUrl = $null
for ($i = 0; $i -lt 30; $i++) {
    Start-Sleep -Milliseconds 800
    if (Test-Path $cfLog) {
        $txt = Get-Content $cfLog -Raw -ErrorAction SilentlyContinue
        if ($txt -match 'https://[a-z0-9\-]+\.trycloudflare\.com') {
            $liveUrl = $Matches[0]
            break
        }
    }
}

if (-not $liveUrl) { throw "No se obtuvo URL trycloudflare en el tiempo esperado. Revisa $cfLog" }
Set-Content -Path (Join-Path $appDir 'URL_Online.txt') -Value $liveUrl -Encoding UTF8
Write-Host "HVAC Rooftop Locator DELUXE LIVE en: $liveUrl (PID Tunnel $($proc.Id))"
Start-Process $liveUrl
