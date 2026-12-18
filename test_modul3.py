"""Modül 3 entegrasyon testleri (3.1 - 3.5 isterleri)."""
import os
import sys
from pathlib import Path
import importlib.util

import httpx
import pytest
from fastapi.testclient import TestClient

BASE_DIR = Path(__file__).resolve().parent
CORE_DIR = BASE_DIR / "core_service"
AGENT_DIR = BASE_DIR / "agent_service"

os.environ.setdefault("DATA_DIR", str(BASE_DIR / "data"))
os.environ.setdefault("INTERNAL_API_KEY", "kis-kalkani-gizli-anahtar")
os.environ["FORCE_WEATHER_FAIL"] = "0"


def _load_module(name: str, folder: Path):
    sys.path.insert(0, str(folder))
    spec = importlib.util.spec_from_file_location(name, folder / "main.py")
    mod = importlib.util.module_from_spec(spec)
    assert spec and spec.loader
    spec.loader.exec_module(mod)
    return mod


core_mod = _load_module("core_main", CORE_DIR)
agent_mod = _load_module("agent_main", AGENT_DIR)

core_client = TestClient(core_mod.app)


@pytest.fixture(autouse=True)
def _route_agent_to_core_asgi(monkeypatch):
    """Agent içindeki httpx.AsyncClient çağrılarını doğrudan core_service ASGI uygulamasına yönlendirir."""
    agent_mod.STEP_LOGS.clear()
    agent_mod.LAST_MOTOR_CACHE.clear()
    core_mod.STATE["weather_available"] = True
    os.environ["FORCE_WEATHER_FAIL"] = "0"

    real_async_client = httpx.AsyncClient

    def _patched_async_client(*args, **kwargs):
        kwargs["transport"] = httpx.ASGITransport(app=core_mod.app)
        kwargs.setdefault("base_url", "http://core-service:8000")
        return real_async_client(*args, **kwargs)

    monkeypatch.setattr(agent_mod.httpx, "AsyncClient", _patched_async_client)


def test_3_1_health_ve_paylasilan_anahtar_dogrulamasi():
    assert core_client.get("/health").json()["status"] == "ok"

    agent_client = TestClient(agent_mod.app)
    assert agent_client.get("/health").json()["status"] == "ok"

    # Anahtarsız veya yanlış anahtarla core_service reddetmeli
    r_no_key = core_client.post("/api/v1/plan-route", json={"kaynak": "Taşlıyamaç"})
    assert r_no_key.status_code == 401

    r_bad_key = core_client.post(
        "/api/v1/plan-route",
        headers={"X-Internal-Token": "yanlis-anahtar"},
        json={"kaynak": "Taşlıyamaç"},
    )
    assert r_bad_key.status_code == 401

    r_ok = core_client.post(
        "/api/v1/plan-route",
        headers={"X-Internal-Token": "kis-kalkani-gizli-anahtar"},
        json={"kaynak": "Taşlıyamaç", "saat": "10:00", "arac_tipi": "ambulans"},
    )
    assert r_ok.status_code == 200
    data = r_ok.json()
    assert data["hastane"] == "Bitlis Devlet Hastanesi"
    assert data["maliyet"] == 23.0
    assert data["rota"] == ["Y1", "Y4"]


def test_3_2_ve_3_3_dogal_dil_soru_ve_motor_hesabi():
    agent_client = TestClient(agent_mod.app)
    soru = "Saat 10:00'da Taşlıyamaç'tan ambulans çıkarsa hangi hastaneye gider, hangi yoldan?"
    resp = agent_client.post("/ask", json={"soru": soru})
    assert resp.status_code == 200
    body = resp.json()

    assert body["soru"] == soru
    assert "Bitlis Devlet Hastanesi" in body["cevap"]
    assert "23.0" in body["cevap"]
    assert body["rota"] == ["Y1", "Y4"]
    assert body["hava_verisi"] == "güncel"
    assert any("Y2" in g and "kapalı" in g for g in body["gerekce"])

    # Farklı saatte (02:00 fırtına) motor dinamik olarak farklı rota/hastane hesaplamalı
    resp_gece = agent_client.post(
        "/ask",
        json={"soru": "Saat 02:00'de Taşlıyamaç'tan ambulans çıkarsa hangi hastaneye gider?"},
    )
    assert resp_gece.status_code == 200
    gece_body = resp_gece.json()
    assert gece_body["rota"] == ["Y5"]
    assert "Tatvan Devlet Hastanesi" in gece_body["cevap"]
    assert "30.0" in gece_body["cevap"]


def test_3_4_ajan_adimlari_loglanir():
    agent_client = TestClient(agent_mod.app)
    resp = agent_client.post("/ask", json={"soru": "Yukarıgöl'den saat 10:00'da 4x4 araçla en yakın hastane?"})
    assert resp.status_code == 200

    logs_resp = agent_client.get("/logs")
    assert logs_resp.status_code == 200
    steps = [entry["step"] for entry in logs_resp.json()["logs"]]
    for expected in (
        "soru_alindi",
        "arac_cagrisi_yerlesimler",
        "soru_cozumlendi",
        "arac_cagrisi_rota",
        "motor_sonucu_alindi",
        "cevap_olusturuldu",
    ):
        assert expected in steps


def test_3_5_hava_verisi_alinamazsa_son_bilinen_veri_ile_cevap():
    agent_client = TestClient(agent_mod.app)

    # Önce güncel veriyle çalıştır
    r1 = agent_client.post(
        "/ask",
        json={"soru": "Saat 10:00'da Taşlıyamaç'tan ambulans çıkarsa hangi hastaneye gider?"},
    )
    assert r1.status_code == 200
    assert r1.json()["hava_verisi"] == "güncel"

    # Hava servisi kesintisini simüle et
    r_toggle = core_client.post(
        "/api/v1/weather-status",
        headers={"X-Internal-Token": "kis-kalkani-gizli-anahtar"},
        json={"available": False},
    )
    assert r_toggle.status_code == 200

    r2 = agent_client.post(
        "/ask",
        json={"soru": "Saat 10:00'da Taşlıyamaç'tan ambulans çıkarsa hangi hastaneye gider?"},
    )
    assert r2.status_code == 200
    body2 = r2.json()
    assert body2["hava_verisi"] == "son bilinen veri"
    assert "son bilinen" in body2["cevap"].lower()
    assert "Bitlis Devlet Hastanesi" in body2["cevap"]
    assert body2["rota"] == ["Y1", "Y4"]
