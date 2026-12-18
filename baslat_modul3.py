"""Çekirdek servis (8000), Karar ajanı (8001) ve Ana Kış Rotası uygulamasını (5000) başlatır."""
import os
import subprocess
import sys
import time
import urllib.request
import webbrowser
from pathlib import Path

BASE = Path(__file__).resolve().parent
ENV = os.environ.copy()
ENV["DATA_DIR"] = str(BASE / "data")
ENV["INTERNAL_API_KEY"] = "kis-kalkani-gizli-anahtar"
ENV["CORE_SERVICE_URL"] = "http://127.0.0.1:8000"
ENV["AGENT_SERVICE_URL"] = "http://127.0.0.1:8001"


def _ready(url: str) -> bool:
    try:
        with urllib.request.urlopen(url, timeout=1) as r:
            return r.status == 200
    except Exception:
        return False


def main() -> None:
    core_cmd = [sys.executable, "-m", "uvicorn", "main:app", "--host", "127.0.0.1", "--port", "8000"]
    agent_cmd = [sys.executable, "-m", "uvicorn", "main:app", "--host", "127.0.0.1", "--port", "8001"]
    web_cmd = [sys.executable, "app.py"]

    procs = []
    if not _ready("http://127.0.0.1:8000/health"):
        print("Çekirdek servis (8000) başlatılıyor...")
        procs.append(subprocess.Popen(core_cmd, cwd=str(BASE / "core_service"), env=ENV))
    if not _ready("http://127.0.0.1:8001/health"):
        print("Karar ajanı (8001) başlatılıyor...")
        procs.append(subprocess.Popen(agent_cmd, cwd=str(BASE / "agent_service"), env=ENV))
    if not _ready("http://127.0.0.1:5000/health"):
        print("Ana uygulama (5000) başlatılıyor...")
        procs.append(subprocess.Popen(web_cmd, cwd=str(BASE), env=ENV))

    for _ in range(30):
        if (
            _ready("http://127.0.0.1:8000/health")
            and _ready("http://127.0.0.1:8001/health")
            and _ready("http://127.0.0.1:5000/health")
        ):
            print("Tüm servisler hazır! Tarayıcı açılıyor: http://127.0.0.1:5000")
            webbrowser.open("http://127.0.0.1:5000")
            break
        time.sleep(0.4)
    else:
        print("HATA: Servislerden biri 12 saniye içinde yanıt vermedi.")

    if not procs:
        return

    print("Durdurmak için Ctrl+C basabilir veya pencereyi kapatabilirsin.")
    try:
        procs[-1].wait()
    except KeyboardInterrupt:
        pass
    finally:
        for proc in procs:
            proc.terminate()


if __name__ == "__main__":
    main()
