"""Kış Kalkanı Çekirdek Servisi (Veri + Risk + Rota Motoru)."""
import json
import os
import time
from pathlib import Path
from typing import Any, Optional

from fastapi import FastAPI, Header, HTTPException
from pydantic import BaseModel

from engine import (
    DEFAULT_FALLBACK_WEATHER,
    en_yakin_hastane_rotasi,
    hava_kaydi_getir,
    saat_normalize,
    yerlesimleri_duzlestir,
    yol_riski_hesapla,
    yollari_normallestir,
)

INTERNAL_TOKEN = os.getenv("INTERNAL_API_KEY", "kis-kalkani-gizli-anahtar")
DATA_DIR = Path(os.getenv("DATA_DIR", str(Path(__file__).resolve().parent.parent / "data")))

app = FastAPI(title="Kış Kalkanı Çekirdek Servisi", version="3.0.0")

STATE: dict[str, Any] = {
    "weather_available": os.getenv("FORCE_WEATHER_FAIL", "0") != "1",
    "last_known_weather": dict(DEFAULT_FALLBACK_WEATHER),
    "last_weather_error": None,
}


def log_event(step: str, detail: dict[str, Any]) -> None:
    entry = {"ts": round(time.time(), 3), "service": "core-service", "step": step, "detail": detail}
    print(json.dumps(entry, ensure_ascii=False), flush=True)


def verify_token(
    x_internal_token: Optional[str] = Header(default=None),
    x_api_key: Optional[str] = Header(default=None),
) -> None:
    provided = x_internal_token if x_internal_token is not None else x_api_key
    if not provided or provided != INTERNAL_TOKEN:
        raise HTTPException(status_code=401, detail="Geçersiz servis anahtarı")


def load_data_files(simulate_outage: bool = False) -> tuple[list[dict[str, Any]], list[dict[str, Any]], Any, str, Optional[str]]:
    places_path = DATA_DIR / "yerlesimler.json"
    roads_path = DATA_DIR / "yollar.json"
    weather_path = DATA_DIR / "hava.json"

    places: list[dict[str, Any]] = []
    if places_path.exists():
        places = yerlesimleri_duzlestir(json.loads(places_path.read_text(encoding="utf-8-sig")))

    roads: list[dict[str, Any]] = []
    if roads_path.exists():
        roads = yollari_normallestir(json.loads(roads_path.read_text(encoding="utf-8-sig")))

    force_env = os.getenv("FORCE_WEATHER_FAIL", "0") == "1"
    if force_env or not STATE["weather_available"] or simulate_outage:
        reason = "Hava servisi devre dışı (simülasyon / FORCE_WEATHER_FAIL)"
        STATE["last_weather_error"] = reason
        log_event("weather_fallback", {"reason": reason})
        return places, roads, STATE["last_known_weather"], "son bilinen veri", reason

    try:
        raw_weather = json.loads(weather_path.read_text(encoding="utf-8-sig"))
        if not raw_weather:
            raise ValueError("Hava verisi boş")
        STATE["last_known_weather"] = raw_weather
        STATE["last_weather_error"] = None
        return places, roads, raw_weather, "güncel", None
    except Exception as exc:
        reason = f"Hava verisi okunamadı: {exc}"
        STATE["last_weather_error"] = reason
        log_event("weather_fallback", {"reason": reason})
        return places, roads, STATE["last_known_weather"], "son bilinen veri", reason


class RouteRequest(BaseModel):
    kaynak: str
    saat: str = "10:00"
    arac_tipi: str = "ambulans"
    simulate_weather_outage: bool = False


class WeatherStatusRequest(BaseModel):
    available: bool


@app.get("/health")
def health() -> dict[str, Any]:
    return {
        "status": "ok",
        "service": "core-service",
        "weather_available": STATE["weather_available"] and os.getenv("FORCE_WEATHER_FAIL", "0") != "1",
    }


@app.get("/api/v1/yerlesimler")
def list_yerlesimler(
    x_internal_token: Optional[str] = Header(default=None),
    x_api_key: Optional[str] = Header(default=None),
) -> dict[str, Any]:
    verify_token(x_internal_token, x_api_key)
    places, _, _, _, _ = load_data_files()
    return {"yerlesimler": places}


@app.get("/api/v1/yollar")
def list_yollar(
    saat: str = "10:00",
    x_internal_token: Optional[str] = Header(default=None),
    x_api_key: Optional[str] = Header(default=None),
) -> dict[str, Any]:
    verify_token(x_internal_token, x_api_key)
    _, roads, weather_data, weather_status, weather_note = load_data_files()
    norm_saat = saat_normalize(saat)
    detaylar = []
    for yol in roads:
        hk = hava_kaydi_getir(weather_data, yol["hava_bolgesi"], norm_saat)
        risk = yol_riski_hesapla(yol, hk)
        detaylar.append({
            "id": yol["id"],
            "nereden": yol["nereden"],
            "nereye": yol["nereye"],
            "yol_tipi": yol["yol_tipi"],
            "uzunluk_km": yol["uzunluk_km"],
            "maks_rakim_m": yol["maks_rakim_m"],
            "hava_bolgesi": yol["hava_bolgesi"],
            "skor": risk["puan"],
            "durum": risk["durum"],
            "nedenler": risk["nedenler"],
        })
    return {
        "saat": norm_saat,
        "hava_verisi": weather_status,
        "hava_notu": weather_note,
        "yollar": detaylar,
    }


@app.post("/api/v1/weather-status")
def set_weather_status(
    req: WeatherStatusRequest,
    x_internal_token: Optional[str] = Header(default=None),
    x_api_key: Optional[str] = Header(default=None),
) -> dict[str, Any]:
    verify_token(x_internal_token, x_api_key)
    STATE["weather_available"] = req.available
    log_event("weather_status_changed", {"available": req.available})
    return {"weather_available": STATE["weather_available"]}


@app.post("/api/v1/plan-route")
def plan_route(
    req: RouteRequest,
    x_internal_token: Optional[str] = Header(default=None),
    x_api_key: Optional[str] = Header(default=None),
) -> dict[str, Any]:
    verify_token(x_internal_token, x_api_key)
    log_event("plan_route_request", req.model_dump())

    places, roads, weather_data, weather_status, weather_note = load_data_files(
        simulate_outage=req.simulate_weather_outage
    )
    sonuc = en_yakin_hastane_rotasi(
        kaynak=req.kaynak,
        arac_tipi=req.arac_tipi,
        saat=req.saat,
        yerlesimler=places,
        yollar=roads,
        hava_veri=weather_data,
    )

    sonuc["hava_verisi"] = weather_status
    sonuc["hava_notu"] = weather_note

    log_event(
        "plan_route_result",
        {
            "durum": sonuc["durum"],
            "kaynak": sonuc["kaynak_id"],
            "hastane": sonuc["hastane"],
            "maliyet": sonuc["maliyet"],
            "rota": sonuc["rota"],
            "hava_verisi": weather_status,
        },
    )
    return sonuc
