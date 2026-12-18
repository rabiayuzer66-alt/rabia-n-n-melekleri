# Kış Kalkanı — Modül 1 (Temel Sistem)

Bitlis köy/yol verisini veritabanına alan, yol durumunu geçmişle yöneten REST API + web arayüzü.
**Bağımlılık yok:** yalnızca Python 3.8+ (standart kütüphane: `http.server`, `sqlite3`). `pip install` / `npm install` gerekmez.

## Kurulum ve çalıştırma
```bash
# 1) yerlesimler.json ve yollar.json dosyalarını data/ klasörüne koyun
python3 server.py            # ilk çalıştırmada JSON'ları SQLite'a (kis_kalkani.db) aktarır
# tarayıcı: http://localhost:8000
python3 server.py --import   # verileri yeniden içe aktar (yol durumları ve geçmiş korunur)
PORT=9000 python3 server.py  # farklı port
```
Veritabanı dosyası kalıcıdır; yeniden başlatmada veri kaybolmaz.

## Arayüz
Harita (Leaflet + Esri uydu görüntüsü, sokak haritası seçeneği; yollar yeşil/turuncu/kırmızı; tıklayınca detay ve durum değiştirme). Harita karoları internetten gelir, internet bağlantısı gerekir,
Yerleşimler (ilçe/tip filtresi, rakım/nüfus sıralama), Yollar (durum/tip/hava bölgesi filtresi), Geçmiş.

## API
| Yöntem | Uç nokta | Açıklama |
|---|---|---|
| GET | `/api/yerlesimler?ilce=&tip=merkez\|koy&sirala=rakim_m\|nufus\|ad&yon=asc\|desc` | liste |
| GET | `/api/yerlesimler/{id}` | detay + bağlı yollar + komşular |
| GET | `/api/yollar?durum=&tip=&hava_bolgesi=` | liste |
| GET | `/api/yollar/{id}` | detay |
| PUT/PATCH/POST | `/api/yollar/{id}/durum` | gövde: `{"durum":"kapali","kim":"ad","gerekce":"..."}` |
| GET | `/api/yollar/{id}/gecmis`, `/api/gecmis` | durum değişiklik geçmişi |
| GET | `/api/graf` | tüm yerleşim + yol |
| POST | `/api/import` | JSON'ları yeniden içe aktar |

Hatalar `{"hata": "...", "kod": N}`: olmayan yol/yerleşim → **404**, geçersiz durum (`acik|riskli|kapali` dışı), eksik `kim`/`gerekce`, geçersiz filtre/JSON → **400**.

---

## Modül 3 — Karar Ajanı ve Mikroservisler

İki ayrı FastAPI servisi ile doğal dilde acil durum rota sorgulama:
- `core_service` (`:8000`): Veri yükleme, risk puanlama ve Dijkstra en yakın hastane rota motoru (`X-Internal-Token` paylaşılan anahtar doğrulamalı).
- `agent_service` (`:8001`): Doğal dil sorusunu çözümler, çekirdek servisi araç olarak çağırır, her adımı loglar ve sayı uydurmadan JSON yanıt üretir.

### Docker Compose ile tek komutta çalıştırma
```bash
docker compose up --build
```

### Sağlık kontrolü
- `GET http://localhost:8000/health`
- `GET http://localhost:8001/health`

### Doğal dil sorgusu örneği
```bash
curl -X POST http://localhost:8001/ask \
  -H "Content-Type: application/json" \
  -d '{"soru": "Saat 10:00'\''da Taşlıyamaç'\''tan ambulans çıkarsa hangi hastaneye gider, hangi yoldan?"}'
```

### Hava verisi kesintisi testi (3.5)
- `FORCE_WEATHER_FAIL=1 docker compose up --build`, veya
- Çalışan sistemde `POST http://localhost:8000/api/v1/weather-status` (`X-Internal-Token: kis-kalkani-gizli-anahtar`, `{"available": false}`), veya
- `/ask` gövdesinde `{"soru": "...", "simulate_weather_outage": true}`.

Ajan çökmez, son bilinen hava verisiyle hesaplanan sonucu döner ve bunu hem `hava_verisi` alanında hem de `cevap` metninde belirtir.

### Ajan adım logları
- Konteyner stdout logları (`docker compose logs -f agent-service`)
- HTTP uç noktası: `GET http://localhost:8001/logs`

