"""Kış Kalkanı Karar Ajanı Servisi."""
import json
import os
import re
import time
import uuid
from collections import deque
from typing import Any, Optional

import httpx
from fastapi import FastAPI, HTTPException
from fastapi.responses import HTMLResponse
from pydantic import BaseModel

CORE_SERVICE_URL = os.getenv("CORE_SERVICE_URL", "http://core-service:8000").rstrip("/")
INTERNAL_TOKEN = os.getenv("INTERNAL_API_KEY", "kis-kalkani-gizli-anahtar")
GEMINI_API_KEY = os.getenv("GEMINI_API_KEY", "").strip()
OPENAI_API_KEY = os.getenv("OPENAI_API_KEY", "").strip()

TR_LOWER_MAP = str.maketrans({
    "Ç": "c", "ç": "c",
    "Ğ": "g", "ğ": "g",
    "İ": "i", "I": "i", "ı": "i",
    "Ö": "o", "ö": "o",
    "Ş": "s", "ş": "s",
    "Ü": "u", "ü": "u",
})

app = FastAPI(title="Kış Kalkanı Karar Ajanı Servisi", version="3.0.0")

STEP_LOGS: deque[dict[str, Any]] = deque(maxlen=500)
LAST_MOTOR_CACHE: dict[str, dict[str, Any]] = {}


def turkce_normalize(text: str) -> str:
    cleaned = text.translate(TR_LOWER_MAP).lower().strip()
    cleaned = re.sub(r"[^a-z0-9\s]", " ", cleaned)
    return re.sub(r"\s+", " ", cleaned).strip()


def log_step(trace_id: str, step: str, detail: dict[str, Any]) -> dict[str, Any]:
    entry = {
        "ts": round(time.time(), 3),
        "trace_id": trace_id,
        "service": "agent-service",
        "step": step,
        "detail": detail,
    }
    STEP_LOGS.append(entry)
    print(json.dumps(entry, ensure_ascii=False), flush=True)
    return entry


def extract_saat(soru: str) -> str:
    # "10:00", "10.00", "saat 10", "saat 2'de"
    m = re.search(r"\b(\d{1,2})[:.](\d{2})\b", soru)
    if m:
        h = max(0, min(23, int(m.group(1))))
        mins = max(0, min(59, int(m.group(2))))
        return f"{h:02d}:{mins:02d}"
    m2 = re.search(r"\bsaat\s*(\d{1,2})\b", soru, flags=re.IGNORECASE)
    if m2:
        h = max(0, min(23, int(m2.group(1))))
        return f"{h:02d}:00"
    if "gece" in turkce_normalize(soru):
        return "02:00"
    if "sabah" in turkce_normalize(soru):
        return "07:00"
    return "10:00"


def extract_arac(soru: str) -> str:
    norm = turkce_normalize(soru)
    if "standart" in norm or "binek" in norm or "normal arac" in norm:
        return "standart"
    if "4x4" in norm or "arazi" in norm or "paletli" in norm:
        return "4x4"
    return "ambulans"


def extract_kaynak(soru: str, yerlesimler: list[dict[str, Any]]) -> str:
    norm_soru = turkce_normalize(soru)
    # En uzun yerleşim adını önce dene (ör. "Çatak Yaylası" vs "Çatak")
    adaylar: list[tuple[str, str]] = []
    for y in yerlesimler:
        yid = str(y.get("id", "")).strip()
        yad = str(y.get("ad", "")).strip()
        if yad:
            adaylar.append((turkce_normalize(yad), yid))
        if yid:
            adaylar.append((turkce_normalize(yid), yid))
            # K6 için K06 varyantı da tanınsın
            m = re.match(r"^([a-z]+)(\d)$", turkce_normalize(yid))
            if m:
                adaylar.append((f"{m.group(1)}0{m.group(2)}", yid))

    adaylar.sort(key=lambda item: len(item[0]), reverse=True)
    for norm_ad, yid in adaylar:
        if not norm_ad:
            continue
        pattern = rf"\b{re.escape(norm_ad)}(?:n?[td]a?n|n?[td]e?n|a|e|ya|ye)?\b"
        if re.search(pattern, norm_soru):
            return yid

    # Doğrudan ID yakalama (ör. K17)
    m_id = re.search(r"\b([km]\d{1,2})\b", norm_soru)
    if m_id:
        return m_id.group(1).upper()

    return "Taşlıyamaç"


async def llm_parse_question(
    soru: str, yerlesimler: list[dict[str, Any]]
) -> Optional[dict[str, str]]:
    """İsteğe bağlı LLM ile doğal dil sorusunu araç parametrelerine dönüştürür."""
    place_summary = ", ".join(f"{y['id']} ({y.get('ad', y['id'])})" for y in yerlesimler[:30])
    prompt = (
        "Aşağıdaki Türkçe sorudan yalnızca JSON çıkar: "
        '{"kaynak": "<yerlesim id veya ad>", "saat": "HH:MM", "arac_tipi": "ambulans|4x4|standart"}. '
        f"Bilinen yerleşimler: {place_summary}. "
        f"Soru: {soru}"
    )

    try:
        if OPENAI_API_KEY:
            async with httpx.AsyncClient(timeout=8.0) as client:
                resp = await client.post(
                    "https://api.openai.com/v1/chat/completions",
                    headers={"Authorization": f"Bearer {OPENAI_API_KEY}"},
                    json={
                        "model": os.getenv("OPENAI_MODEL", "gpt-4o-mini"),
                        "temperature": 0,
                        "response_format": {"type": "json_object"},
                        "messages": [{"role": "user", "content": prompt}],
                    },
                )
                resp.raise_for_status()
                content = resp.json()["choices"][0]["message"]["content"]
                return json.loads(content)

        if GEMINI_API_KEY:
            model = os.getenv("GEMINI_MODEL", "gemini-2.0-flash")
            url = f"https://generativelanguage.googleapis.com/v1beta/models/{model}:generateContent?key={GEMINI_API_KEY}"
            async with httpx.AsyncClient(timeout=8.0) as client:
                resp = await client.post(
                    url,
                    json={
                        "contents": [{"parts": [{"text": prompt}]}],
                        "generationConfig": {"responseMimeType": "application/json", "temperature": 0},
                    },
                )
                resp.raise_for_status()
                text = resp.json()["candidates"][0]["content"]["parts"][0]["text"]
                return json.loads(text)
    except Exception:
        return None
    return None


def build_gerekce(motor_sonuc: dict[str, Any]) -> list[str]:
    """Motorun hesapladığı gerçek skor ve durumlardan gerekçe listesi üretir."""
    yol_detaylari = motor_sonuc.get("yol_detaylari", [])
    rota_set = set(motor_sonuc.get("rota", []))
    dugum_rotasi = motor_sonuc.get("dugum_rotasi", [])
    hastane_id = motor_sonuc.get("hastane_id")
    # Hedef hastane düğümüne bağlanan ilgisiz diğer köy yollarını dışarıda bırak
    ara_dugumler = {d for d in dugum_rotasi if d != hastane_id}
    kaynak_id = motor_sonuc.get("kaynak_id")
    if kaynak_id:
        ara_dugumler.add(kaynak_id)

    secilen_detaylar = []
    for y in yol_detaylari:
        if y["id"] in rota_set or y["nereden"] in ara_dugumler or y["nereye"] in ara_dugumler:
            secilen_detaylar.append(y)

    if not secilen_detaylar:
        secilen_detaylar = yol_detaylari[:5]

    # Önce kapalı yollar, sonra seçilen rota, sonra diğer ilgili yollar
    secilen_detaylar.sort(
        key=lambda d: (
            0 if d["durum"] == "kapali" else (1 if d["id"] in rota_set else 2),
            d["id"],
        )
    )

    gerekceler: list[str] = []
    for d in secilen_detaylar:
        neden_metni = ", ".join(d.get("nedenler") or []) or "olağan kış koşulları"
        if d["durum"] == "kapali":
            gerekceler.append(f"{d['id']} kapalı (skor {d['skor']}), {neden_metni}")
        elif d["durum"] == "riskli":
            maliyet_txt = f", maliyet {d['maliyet']}" if d.get("maliyet") is not None else ""
            gerekceler.append(f"{d['id']} riskli (skor {d['skor']}{maliyet_txt}), {neden_metni}")
        else:
            maliyet_txt = f", maliyet {d['maliyet']}" if d.get("maliyet") is not None else ""
            gerekceler.append(f"{d['id']} açık (skor {d['skor']}{maliyet_txt}), {neden_metni}")

    return gerekceler


def format_cevap(motor_sonuc: dict[str, Any], hava_verisi: str) -> str:
    """Sayıları değiştirmeden motor sonucundan net cevap cümlesi kurar."""
    durum = motor_sonuc.get("durum")
    if durum == "OK":
        hastane = motor_sonuc["hastane"]
        maliyet = motor_sonuc["maliyet"]
        base = f"{hastane}, {maliyet} birim maliyetle ulaşılır."
    elif durum == "KAYNAK_BULUNAMADI":
        base = f"Belirtilen çıkış noktası ({motor_sonuc.get('kaynak_id')}) sistemde bulunamadı."
    else:
        kaynak_ad = motor_sonuc.get("kaynak_ad") or motor_sonuc.get("kaynak_id")
        base = f"{kaynak_ad} noktasından mevcut koşullarda ({motor_sonuc.get('saat')}) ulaşılabilir hastane rotası bulunamadı."

    if hava_verisi != "güncel":
        base += " (Uyarı: Güncel hava verisi alınamadığı için son bilinen hava verisi ile cevap verilmiştir.)"
    return base


class AskRequest(BaseModel):
    soru: str
    simulate_weather_outage: bool = False


@app.get("/", response_class=HTMLResponse)
def home() -> str:
    return """<!doctype html>
<html lang="tr">
<head>
  <meta charset="utf-8" />
  <meta name="viewport" content="width=device-width,initial-scale=1" />
  <title>Kış Kalkanı — Karar Ajanı (Modül 3)</title>
  <style>
    * { box-sizing: border-box; font-family: 'Segoe UI', system-ui, sans-serif; }
    body { margin: 0; padding: 24px; background: #f1f5f9; color: #0f172a; }
    .wrap { max-width: 900px; margin: 0 auto; display: grid; gap: 16px; }
    .card { background: #fff; border: 1px solid #cbd5e1; border-radius: 12px; padding: 18px; }
    h1 { margin: 0 0 6px; font-size: 22px; color: #1e3a8a; }
    textarea { width: 100%; min-height: 76px; padding: 10px; border: 1px solid #94a3b8; border-radius: 8px; font-size: 15px; }
    .row { display: flex; flex-wrap: wrap; gap: 10px; align-items: center; margin-top: 10px; }
    button { background: #1d4ed8; color: #fff; border: 0; padding: 10px 18px; border-radius: 8px; cursor: pointer; font-weight: 600; }
    button.sec { background: #475569; }
    pre { background: #0f172a; color: #e2e8f0; padding: 12px; border-radius: 8px; overflow-x: auto; font-size: 13px; }
    .badge { display: inline-block; padding: 3px 10px; border-radius: 999px; font-size: 12px; font-weight: 600; }
    .ok { background: #dcfce7; color: #166534; }
    .warn { background: #fef3c7; color: #92400e; }
  </style>
</head>
<body>
  <div class="wrap">
    <div class="card">
      <h1>❄️ Kış Kalkanı — Karar Ajanı (Modül 3)</h1>
      <p style="margin:0;color:#475569;">Doğal dilde soru sorun; ajan çekirdek risk ve rota motorunu çağırıp gerekçeli yanıt üretir.</p>
    </div>
    <div class="card">
      <label for="soru"><b>Operatör Sorusu</b></label>
      <textarea id="soru">Saat 10:00'da Taşlıyamaç'tan ambulans çıkarsa hangi hastaneye gider, hangi yoldan?</textarea>
      <div class="row">
        <label><input type="checkbox" id="outage" /> Hava verisi kesintisini simüle et</label>
        <button onclick="sor()">Ajanı Çalıştır</button>
        <button class="sec" onclick="geceSor()">02:00 Fırtına Senaryosu</button>
      </div>
    </div>
    <div class="card" id="sonucCard" style="display:none;">
      <div style="display:flex;justify-content:space-between;align-items:center;">
        <h2 style="margin:0;font-size:18px;">Yanıt</h2>
        <span id="havaBadge" class="badge ok"></span>
      </div>
      <p id="cevapTxt" style="font-size:16px;font-weight:600;"></p>
      <p><b>Rota:</b> <span id="rotaTxt"></span></p>
      <div><b>Gerekçe:</b><ul id="gerekceList"></ul></div>
      <details>
        <summary style="cursor:pointer;">Ham JSON Çıktısı & Ajan Adım Logları</summary>
        <pre id="rawJson"></pre>
        <pre id="logsJson"></pre>
      </details>
    </div>
  </div>
  <script>
    function geceSor() {
      document.getElementById('soru').value = "Saat 02:00'de Taşlıyamaç'tan ambulans çıkarsa hangi hastaneye gider, hangi yoldan?";
      sor();
    }
    async function sor() {
      const soru = document.getElementById('soru').value;
      const simulate_weather_outage = document.getElementById('outage').checked;
      const res = await fetch('/ask', {
        method: 'POST',
        headers: {'Content-Type': 'application/json'},
        body: JSON.stringify({soru, simulate_weather_outage})
      });
      const data = await res.json();
      document.getElementById('sonucCard').style.display = 'block';
      document.getElementById('cevapTxt').textContent = data.cevap || data.detail;
      document.getElementById('rotaTxt').textContent = (data.rota || []).join(' → ') || 'Yok';
      const badge = document.getElementById('havaBadge');
      badge.textContent = 'Hava verisi: ' + (data.hava_verisi || '-');
      badge.className = 'badge ' + (data.hava_verisi === 'güncel' ? 'ok' : 'warn');
      const ul = document.getElementById('gerekceList');
      ul.innerHTML = '';
      (data.gerekce || []).forEach(g => { const li = document.createElement('li'); li.textContent = g; ul.appendChild(li); });
      document.getElementById('rawJson').textContent = JSON.stringify(data, null, 2);
      const logs = await (await fetch('/logs?limit=15')).json();
      document.getElementById('logsJson').textContent = JSON.stringify(logs, null, 2);
    }
  </script>
</body>
</html>"""


@app.get("/health")
def health() -> dict[str, str]:
    return {"status": "ok", "service": "agent-service"}


@app.get("/logs")
def get_logs(limit: int = 50) -> dict[str, Any]:
    return {"logs": list(STEP_LOGS)[-max(1, min(limit, 500)):]}


@app.post("/ask")
@app.post("/sor")
async def ask(req: AskRequest) -> dict[str, Any]:
    trace_id = str(uuid.uuid4())[:8]
    soru = req.soru.strip()
    if not soru:
        raise HTTPException(status_code=400, detail="Soru boş olamaz")

    log_step(trace_id, "soru_alindi", {"soru": soru, "simulate_weather_outage": req.simulate_weather_outage})

    headers = {"X-Internal-Token": INTERNAL_TOKEN}
    yerlesimler: list[dict[str, Any]] = []

    try:
        log_step(trace_id, "arac_cagrisi_yerlesimler", {"url": f"{CORE_SERVICE_URL}/api/v1/yerlesimler"})
        async with httpx.AsyncClient(timeout=5.0) as client:
            y_resp = await client.get(f"{CORE_SERVICE_URL}/api/v1/yerlesimler", headers=headers)
            y_resp.raise_for_status()
            yerlesimler = y_resp.json().get("yerlesimler", [])
    except Exception as exc:
        log_step(trace_id, "yerlesimler_hatasi", {"error": str(exc)})

    parsed_llm = await llm_parse_question(soru, yerlesimler) if (GEMINI_API_KEY or OPENAI_API_KEY) else None
    if parsed_llm and parsed_llm.get("kaynak"):
        kaynak = str(parsed_llm["kaynak"])
        saat = str(parsed_llm.get("saat") or extract_saat(soru))
        arac_tipi = str(parsed_llm.get("arac_tipi") or extract_arac(soru))
        yontem = "llm"
    else:
        kaynak = extract_kaynak(soru, yerlesimler)
        saat = extract_saat(soru)
        arac_tipi = extract_arac(soru)
        yontem = "kural_tabanli"

    log_step(
        trace_id,
        "soru_cozumlendi",
        {"kaynak": kaynak, "saat": saat, "arac_tipi": arac_tipi, "yontem": yontem},
    )

    tool_payload = {
        "kaynak": kaynak,
        "saat": saat,
        "arac_tipi": arac_tipi,
        "simulate_weather_outage": req.simulate_weather_outage,
    }
    log_step(
        trace_id,
        "arac_cagrisi_rota",
        {"url": f"{CORE_SERVICE_URL}/api/v1/plan-route", "payload": tool_payload},
    )

    cache_key = f"{kaynak}:{saat}:{arac_tipi}"
    motor_sonuc: Optional[dict[str, Any]] = None

    try:
        async with httpx.AsyncClient(timeout=8.0) as client:
            r_resp = await client.post(
                f"{CORE_SERVICE_URL}/api/v1/plan-route",
                headers=headers,
                json=tool_payload,
            )
            r_resp.raise_for_status()
            motor_sonuc = r_resp.json()
            LAST_MOTOR_CACHE[cache_key] = motor_sonuc
    except Exception as exc:
        log_step(trace_id, "cekirdek_servis_fallback", {"error": str(exc), "cache_hit": cache_key in LAST_MOTOR_CACHE})
        if cache_key in LAST_MOTOR_CACHE:
            motor_sonuc = dict(LAST_MOTOR_CACHE[cache_key])
            motor_sonuc["hava_verisi"] = "son bilinen veri"
        else:
            raise HTTPException(
                status_code=503,
                detail="Çekirdek servise ulaşılamadı ve önbellekte kayıtlı motor sonucu bulunamadı.",
            )

    hava_verisi = motor_sonuc.get("hava_verisi", "güncel")
    log_step(
        trace_id,
        "motor_sonucu_alindi",
        {
            "durum": motor_sonuc.get("durum"),
            "hastane": motor_sonuc.get("hastane"),
            "maliyet": motor_sonuc.get("maliyet"),
            "rota": motor_sonuc.get("rota"),
            "hava_verisi": hava_verisi,
        },
    )

    gerekce = build_gerekce(motor_sonuc)
    cevap = format_cevap(motor_sonuc, hava_verisi)

    yanit = {
        "soru": soru,
        "cevap": cevap,
        "rota": motor_sonuc.get("rota", []),
        "gerekce": gerekce,
        "hava_verisi": hava_verisi,
    }
    log_step(trace_id, "cevap_olusturuldu", {"yanit": yanit})
    return yanit
