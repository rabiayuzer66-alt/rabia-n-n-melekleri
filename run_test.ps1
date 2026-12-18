$base = "C:\Users\rabia.RABIA.000\Downloads\kis-kalkani-modul1 (1)\kış"
$py = "C:\Users\rabia.RABIA.000\AppData\Local\Python\pythoncore-3.15-64\python.exe"

Get-Job | Remove-Job -Force -ErrorAction SilentlyContinue
Get-Process python -ErrorAction SilentlyContinue | Stop-Process -Force -ErrorAction SilentlyContinue

Start-Job -Name "core" -ScriptBlock {
    param($p, $b)
    $env:DATA_DIR = "$b\data"
    $env:INTERNAL_API_KEY = "kis-kalkani-gizli-anahtar"
    Set-Location "$b\core_service"
    & $p -m uvicorn main:app --host 127.0.0.1 --port 8000 2>&1
} -ArgumentList $py, $base | Out-Null

Start-Job -Name "agent" -ScriptBlock {
    param($p, $b)
    $env:CORE_SERVICE_URL = "http://127.0.0.1:8000"
    $env:INTERNAL_API_KEY = "kis-kalkani-gizli-anahtar"
    Set-Location "$b\agent_service"
    & $p -m uvicorn main:app --host 127.0.0.1 --port 8001 2>&1
} -ArgumentList $py, $base | Out-Null

Start-Sleep -Seconds 6

"--- JOB DURUMLARI ---"
Get-Job | Format-Table Id, Name, State -AutoSize

"--- HEALTH ---"
try { Invoke-RestMethod http://127.0.0.1:8000/health | ConvertTo-Json -Compress } catch { "CORE HEALTH HATA: $($_.Exception.Message)" }
try { Invoke-RestMethod http://127.0.0.1:8001/health | ConvertTo-Json -Compress } catch { "AGENT HEALTH HATA: $($_.Exception.Message)" }

"--- ASK TEST ---"
try {
    $body = @{ soru = "Saat 10:00'da Taşlıyamaç'tan ambulans çıkarsa hangi hastaneye gider, hangi yoldan?" } | ConvertTo-Json
    Invoke-RestMethod -Uri "http://127.0.0.1:8001/ask" -Method Post -Body $body -ContentType "application/json; charset=utf-8" | ConvertTo-Json -Depth 5
} catch {
    "ASK HATA: $($_.Exception.Message)"
}

"--- CORE LOG ---"
Receive-Job -Name "core" -Keep | Select-Object -Last 20

"--- AGENT LOG ---"
Receive-Job -Name "agent" -Keep | Select-Object -Last 20
