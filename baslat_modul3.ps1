$base = Split-Path -Parent $MyInvocation.MyCommand.Path
$py = "C:\Users\rabia.RABIA.000\AppData\Local\Python\pythoncore-3.15-64\python.exe"
if (-not (Test-Path $py)) { $py = "python" }

# Önce 8000 ve 8001 portlarını kullanan eski süreç varsa temizle
Get-NetTCPConnection -LocalPort 8000, 8001 -State Listen -ErrorAction SilentlyContinue |
    Select-Object -ExpandProperty OwningProcess -Unique |
    ForEach-Object { Stop-Process -Id $_ -Force -ErrorAction SilentlyContinue }

$env:DATA_DIR = Join-Path $base "data"
$env:INTERNAL_API_KEY = "kis-kalkani-gizli-anahtar"
$env:CORE_SERVICE_URL = "http://127.0.0.1:8000"

Write-Host "Çekirdek servis (8000) ve Karar ajanı (8001) başlatılıyor..." -ForegroundColor Cyan

$pCore = Start-Process -FilePath $py -ArgumentList "-m uvicorn main:app --host 127.0.0.1 --port 8000" -WorkingDirectory (Join-Path $base "core_service") -PassThru
$pAgent = Start-Process -FilePath $py -ArgumentList "-m uvicorn main:app --host 127.0.0.1 --port 8001" -WorkingDirectory (Join-Path $base "agent_service") -PassThru

$ready = $false
for ($i = 0; $i -lt 20; $i++) {
    Start-Sleep -Milliseconds 500
    try {
        $h1 = Invoke-RestMethod "http://127.0.0.1:8000/health" -TimeoutSec 1
        $h2 = Invoke-RestMethod "http://127.0.0.1:8001/health" -TimeoutSec 1
        if ($h1.status -eq "ok" -and $h2.status -eq "ok") {
            $ready = $true
            break
        }
    } catch {}
}

if ($ready) {
    Write-Host "Hazır! Tarayıcı açılıyor: http://127.0.0.1:8001" -ForegroundColor Green
    Start-Process "http://127.0.0.1:8001"
} else {
    Write-Host "Servisler başlatılamadı. Açılan Python pencerelerindeki hata mesajını kontrol edin." -ForegroundColor Red
}
