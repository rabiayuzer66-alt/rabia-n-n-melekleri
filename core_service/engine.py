"""Kış Kalkanı Çekirdek Risk ve Rota Motoru (Modül 2 algoritması + çoklu şema desteği)."""
import heapq
import re
from typing import Any

TR_MAP = str.maketrans("çğıİöşüÇĞIÖŞÜ", "cgiiösuCGIOSU".replace("ö", "o").replace("Ö", "O"))
TR_LOWER_MAP = str.maketrans({
    "Ç": "c", "ç": "c",
    "Ğ": "g", "ğ": "g",
    "İ": "i", "I": "i", "ı": "i",
    "Ö": "o", "ö": "o",
    "Ş": "s", "ş": "s",
    "Ü": "u", "ü": "u",
})

TIP_PUANI = {"asfalt": 0, "stabilize": 1, "toprak": 2}

DEFAULT_FALLBACK_WEATHER: dict[str, Any] = {
    "Taşlıyamaç": {"kar_cm": 35, "ruzgar_kmh": 45, "sicaklik_c": -8},
    "Merkez": {"kar_cm": 15, "ruzgar_kmh": 25, "sicaklik_c": -5},
    "Tatvan": {"kar_cm": 25, "ruzgar_kmh": 42, "sicaklik_c": -7},
    "default": {"kar_cm": 15, "ruzgar_kmh": 30, "sicaklik_c": -6},
}


def turkce_normalize(text: str) -> str:
    """Türkçe karakterleri sadeleştirir ve küçük harfe çevirir."""
    cleaned = text.translate(TR_LOWER_MAP).lower().strip()
    cleaned = re.sub(r"[^a-z0-9\s]", " ", cleaned)
    return re.sub(r"\s+", " ", cleaned).strip()


def saat_normalize(saat: int | str) -> str:
    """Saat bilgisini HH:MM biçimine çevirir."""
    s = str(saat).strip().replace(".", ":")
    if "T" in s:
        s = s.split("T", 1)[1]
    if ":" in s:
        parcalar = s.split(":")
        saat_no = max(0, min(23, int(parcalar[0])))
        dakika_no = max(0, min(59, int(parcalar[1])))
        return f"{saat_no:02d}:{dakika_no:02d}"
    saat_no = max(0, min(23, int(s)))
    return f"{saat_no:02d}:00"


def yerlesimleri_duzlestir(raw_places: Any) -> list[dict[str, Any]]:
    """merkezler/koyler sözlüğünü veya düz listeyi tek yerleşim listesine dönüştürür."""
    if isinstance(raw_places, dict):
        result: list[dict[str, Any]] = []
        for item in raw_places.get("merkezler", []):
            result.append({
                **item,
                "tip": "merkez",
                "hastane": bool(item.get("hastane", True)),
                "hastane_adi": item.get("hastane_adi") or f"{item.get('ad', item.get('id'))} Devlet Hastanesi",
            })
        for item in raw_places.get("koyler", []):
            result.append({
                **item,
                "tip": "koy",
                "hastane": bool(item.get("hastane", False)),
            })
        return result
    if isinstance(raw_places, list):
        return [
            {
                **item,
                "hastane": bool(item.get("hastane", item.get("tip") == "hastane")),
                "hastane_adi": item.get("hastane_adi") or item.get("ad") or item.get("id"),
            }
            for item in raw_places
        ]
    return []


def yollari_normallestir(raw_roads: Any) -> list[dict[str, Any]]:
    """Modül 1/2/3 yol şemalarını ortak alan adlarına normalize eder."""
    if isinstance(raw_roads, dict):
        raw_roads = raw_roads.get("yollar", [])
    roads: list[dict[str, Any]] = []
    for r in raw_roads or []:
        roads.append({
            "id": r["id"],
            "nereden": r.get("nereden") or r.get("baslangic") or r.get("from"),
            "nereye": r.get("nereye") or r.get("bitis") or r.get("to"),
            "uzunluk_km": float(r.get("uzunluk_km") or r.get("uzunluk") or r.get("mesafe") or 1.0),
            "yol_tipi": r.get("yol_tipi") or r.get("tip") or "asfalt",
            "maks_rakim_m": float(
                r.get("maks_rakim_m")
                or r.get("en_yuksek_rakim_m")
                or r.get("rakim_m")
                or r.get("rakim")
                or 1500
            ),
            "hava_bolgesi": r.get("hava_bolgesi") or r.get("bolge") or "Merkez",
            "tek_yon": bool(r.get("tek_yon", False)),
            "manuel_durum": r.get("manuel_durum"),
        })
    return roads


def hava_kaydi_getir(hava_veri: Any, bolge: str, saat: int | str) -> dict[str, Any]:
    """Bölge ve saat için en uygun hava kaydını döner."""
    hedef_saat = saat_normalize(saat)
    saat_kisa = hedef_saat.split(":", 1)[0]

    if isinstance(hava_veri, list):
        for kayit in hava_veri:
            if kayit.get("ilce") == bolge and saat_normalize(kayit.get("zaman", "00:00")) == hedef_saat:
                return kayit
        for kayit in hava_veri:
            if kayit.get("ilce") == bolge:
                return kayit
        if hava_veri:
            return hava_veri[0]

    if isinstance(hava_veri, dict):
        kaynak = hava_veri.get("ilceler", hava_veri)
        bolge_veri = kaynak.get(bolge)
        if bolge_veri is None:
            norm_bolge = turkce_normalize(bolge)
            for k, v in kaynak.items():
                if turkce_normalize(str(k)) == norm_bolge:
                    bolge_veri = v
                    break

        if isinstance(bolge_veri, dict):
            if "kar_cm" in bolge_veri:
                return bolge_veri
            saat_map = bolge_veri.get("saatler", bolge_veri)
            for anahtar in (hedef_saat, saat_kisa):
                if anahtar in saat_map and isinstance(saat_map[anahtar], dict):
                    return saat_map[anahtar]
            # En yakın saat veya bölge default'u
            if "default" in bolge_veri and isinstance(bolge_veri["default"], dict):
                return bolge_veri["default"]
            saatlik_kayitlar = [
                (k, v) for k, v in saat_map.items()
                if isinstance(v, dict) and re.match(r"^\d{1,2}(:\d{2})?$", str(k))
            ]
            if saatlik_kayitlar:
                hedef_dk = int(saat_kisa) * 60 + int(hedef_saat.split(":")[1])
                en_yakin = min(
                    saatlik_kayitlar,
                    key=lambda kv: abs(int(str(kv[0]).split(":")[0]) * 60 - hedef_dk),
                )
                return en_yakin[1]

        if "default" in kaynak and isinstance(kaynak["default"], dict):
            return kaynak["default"]

    return dict(DEFAULT_FALLBACK_WEATHER["default"])


def puan_durum_cevir(puan: int) -> str:
    if puan <= 2:
        return "acik"
    if puan <= 4:
        return "riskli"
    return "kapali"


def yol_riski_hesapla(yol: dict[str, Any], hava_kaydi: dict[str, Any]) -> dict[str, Any]:
    """Yolun risk skorunu, durumunu ve gerekçe bileşenlerini hesaplar."""
    puan = 0
    nedenler: list[str] = []

    yol_tipi = yol.get("yol_tipi", "asfalt")
    tip_puani = TIP_PUANI.get(yol_tipi, 0)
    puan += tip_puani
    if tip_puani > 0:
        nedenler.append(f"{yol_tipi} yol (+{tip_puani})")

    kar = float(hava_kaydi.get("kar_cm", 0))
    if kar >= 50:
        puan += 3
        nedenler.append(f"yoğun kar {kar:.0f} cm (+3)")
    elif kar >= 30:
        puan += 2
        nedenler.append(f"kar {kar:.0f} cm (+2)")
    elif kar >= 10:
        puan += 1
        nedenler.append(f"kar {kar:.0f} cm (+1)")

    ruzgar = float(hava_kaydi.get("ruzgar_kmh", 0))
    if ruzgar >= 60:
        puan += 2
        nedenler.append(f"şiddetli rüzgar {ruzgar:.0f} km/sa (+2)")
    elif ruzgar >= 40:
        puan += 1
        nedenler.append(f"rüzgar {ruzgar:.0f} km/sa (+1)")

    rakim = float(yol.get("maks_rakim_m", 0))
    if rakim >= 1800:
        puan += 1
        nedenler.append(f"yüksek rakım {rakim:.0f} m (+1)")

    sicaklik = float(hava_kaydi.get("sicaklik_c", 0))
    if sicaklik <= -10:
        puan += 1
        nedenler.append(f"aşırı soğuk {sicaklik:.0f}°C (+1)")

    durum = puan_durum_cevir(puan)
    manuel = yol.get("manuel_durum")
    if manuel == "kapali":
        durum = "kapali"
        nedenler.append("manuel kapalı")
    elif manuel == "riskli" and durum == "acik":
        durum = "riskli"
        nedenler.append("manuel riskli")

    return {
        "yol_id": yol["id"],
        "puan": puan,
        "durum": durum,
        "nedenler": nedenler,
    }


def kaynak_yerlesim_coz(kaynak_girdi: str, yerlesimler: list[dict[str, Any]]) -> dict[str, Any] | None:
    """Kullanıcının verdiği yerleşim adını veya ID'sini eşleştirir."""
    if not kaynak_girdi:
        return None
    norm = turkce_normalize(kaynak_girdi)
    # 1. Tam ID veya ad eşleşmesi
    for y in yerlesimler:
        if turkce_normalize(str(y.get("id", ""))) == norm or turkce_normalize(str(y.get("ad", ""))) == norm:
            return y
    # 2. K06 -> K6 gibi sıfır dolgulu ID eşleşmesi
    m = re.match(r"^([a-z]+)0+(\d+)$", norm)
    if m:
        kisaltilmis = f"{m.group(1)}{m.group(2)}"
        for y in yerlesimler:
            if turkce_normalize(str(y.get("id", ""))) == kisaltilmis:
                return y
    # 3. Kısmi ad eşleşmesi
    for y in yerlesimler:
        ad_norm = turkce_normalize(str(y.get("ad", "")))
        if ad_norm and (norm in ad_norm or ad_norm in norm):
            return y
    return None


def arac_tipi_normallestir(arac_tipi: str) -> str:
    norm = turkce_normalize(arac_tipi or "ambulans")
    if "standart" in norm or "normal" in norm or "binek" in norm:
        return "standart"
    if "4x4" in norm or "arazi" in norm:
        return "4x4"
    return "ambulans"


def en_yakin_hastane_rotasi(
    kaynak: str,
    arac_tipi: str,
    saat: int | str,
    yerlesimler: list[dict[str, Any]],
    yollar: list[dict[str, Any]],
    hava_veri: Any,
) -> dict[str, Any]:
    """Dijkstra ile en düşük maliyetli hastane rotasını ve tüm yol risk detaylarını hesaplar."""
    norm_saat = saat_normalize(saat)
    norm_arac = arac_tipi_normallestir(arac_tipi)
    yerlesim_map = {y["id"]: y for y in yerlesimler}

    kaynak_obj = kaynak_yerlesim_coz(kaynak, yerlesimler)
    kaynak_id = kaynak_obj["id"] if kaynak_obj else kaynak

    hastaneler = {
        y["id"]: y
        for y in yerlesimler
        if y.get("hastane") is True or y.get("tip") == "hastane"
    }

    yol_detaylari: list[dict[str, Any]] = []
    risk_haritasi: dict[str, dict[str, Any]] = {}

    for yol in yollar:
        hk = hava_kaydi_getir(hava_veri, yol["hava_bolgesi"], norm_saat)
        risk = yol_riski_hesapla(yol, hk)
        durum = risk["durum"]
        uzunluk = float(yol["uzunluk_km"])
        maliyet = round(uzunluk * 1.5 if durum == "riskli" else uzunluk, 2)

        detay = {
            "id": yol["id"],
            "nereden": yol["nereden"],
            "nereye": yol["nereye"],
            "yol_tipi": yol["yol_tipi"],
            "uzunluk_km": uzunluk,
            "maks_rakim_m": yol["maks_rakim_m"],
            "hava_bolgesi": yol["hava_bolgesi"],
            "skor": risk["puan"],
            "durum": durum,
            "maliyet": maliyet if durum != "kapali" else None,
            "nedenler": risk["nedenler"],
            "hava": {
                "kar_cm": hk.get("kar_cm", 0),
                "ruzgar_kmh": hk.get("ruzgar_kmh", 0),
                "sicaklik_c": hk.get("sicaklik_c", 0),
            },
        }
        yol_detaylari.append(detay)
        risk_haritasi[yol["id"]] = detay

    if kaynak_id in hastaneler:
        h_obj = hastaneler[kaynak_id]
        return {
            "durum": "OK",
            "kaynak_id": kaynak_id,
            "kaynak_ad": h_obj.get("ad", kaynak_id),
            "saat": norm_saat,
            "arac_tipi": norm_arac,
            "hastane": h_obj.get("hastane_adi") or h_obj.get("ad", kaynak_id),
            "hastane_id": kaynak_id,
            "maliyet": 0.0,
            "rota": [],
            "dugum_rotasi": [kaynak_id],
            "yol_detaylari": yol_detaylari,
        }

    if kaynak_id not in yerlesim_map:
        return {
            "durum": "KAYNAK_BULUNAMADI",
            "kaynak_id": kaynak,
            "kaynak_ad": kaynak,
            "saat": norm_saat,
            "arac_tipi": norm_arac,
            "hastane": None,
            "hastane_id": None,
            "maliyet": None,
            "rota": [],
            "dugum_rotasi": [],
            "yol_detaylari": yol_detaylari,
        }

    komsu: dict[str, list[tuple[str, float, str]]] = {}
    for yol in yollar:
        detay = risk_haritasi[yol["id"]]
        durum = detay["durum"]
        if durum == "kapali":
            continue
        if norm_arac == "standart" and durum != "acik":
            continue
        maliyet = float(detay["maliyet"])
        u, v = yol["nereden"], yol["nereye"]
        komsu.setdefault(u, []).append((v, maliyet, yol["id"]))
        if not yol.get("tek_yon", False):
            komsu.setdefault(v, []).append((u, maliyet, yol["id"]))

    mesafe: dict[str, float] = {kaynak_id: 0.0}
    onceki: dict[str, tuple[str | None, str | None]] = {kaynak_id: (None, None)}
    pq: list[tuple[float, str]] = [(0.0, kaynak_id)]

    while pq:
        guncel_maliyet, dugum = heapq.heappop(pq)
        if guncel_maliyet > mesafe.get(dugum, float("inf")):
            continue
        if dugum in hastaneler:
            dugum_rotasi: list[str] = []
            yol_rotasi: list[str] = []
            curr: str | None = dugum
            while curr is not None:
                dugum_rotasi.append(curr)
                prev_node, edge_id = onceki[curr]
                if edge_id is not None:
                    yol_rotasi.append(edge_id)
                curr = prev_node
            dugum_rotasi.reverse()
            yol_rotasi.reverse()
            h_obj = hastaneler[dugum]
            return {
                "durum": "OK",
                "kaynak_id": kaynak_id,
                "kaynak_ad": yerlesim_map[kaynak_id].get("ad", kaynak_id),
                "saat": norm_saat,
                "arac_tipi": norm_arac,
                "hastane": h_obj.get("hastane_adi") or h_obj.get("ad", dugum),
                "hastane_id": dugum,
                "maliyet": round(guncel_maliyet, 2),
                "rota": yol_rotasi,
                "dugum_rotasi": dugum_rotasi,
                "yol_detaylari": yol_detaylari,
            }

        for komsu_dugum, kenar_maliyet, yol_id in komsu.get(dugum, []):
            yeni_maliyet = guncel_maliyet + kenar_maliyet
            if yeni_maliyet < mesafe.get(komsu_dugum, float("inf")):
                mesafe[komsu_dugum] = yeni_maliyet
                onceki[komsu_dugum] = (dugum, yol_id)
                heapq.heappush(pq, (yeni_maliyet, komsu_dugum))

    return {
        "durum": "ULASİLAMAZ",
        "kaynak_id": kaynak_id,
        "kaynak_ad": yerlesim_map[kaynak_id].get("ad", kaynak_id),
        "saat": norm_saat,
        "arac_tipi": norm_arac,
        "hastane": None,
        "hastane_id": None,
        "maliyet": None,
        "rota": [],
        "dugum_rotasi": [],
        "yol_detaylari": yol_detaylari,
    }
