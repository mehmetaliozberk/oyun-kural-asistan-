# Masa Oyunu Kural Asistanı

Karmaşık masa oyunu kurallarına oyun sırasında hızlı, kaynaklı cevaplar veren yerel web uygulaması.

## Özellikler

- Catan, Monopoly ve Gloomhaven için örnek kural kütüphanesi
- Yaklaşık 200 tokenlık chunk mantığı
- `GAME_PHASE`, `ITEM`, `ACTION` etiketleriyle basit NER
- Kaynak metinleri ve eşleşme skorlarıyla cevap üretimi
- Yerel veri ekleme ekranı ile yeni oyun/kural metni indeksleme
- Bağımlılıksız Python web sunucusu

## Çalıştırma

```powershell
& 'C:\Users\canal\.cache\codex-runtimes\codex-primary-runtime\dependencies\python\python.exe' web_app.py
```

Sonra tarayıcıda açın:

```text
http://127.0.0.1:8000
```

## API

```text
GET /ask?q=Ticaret%20aşamasında%20kart%20takas%20edebilir%20miyim?
POST /api/ask
POST /api/ingest
GET /api/library
```

`POST /api/ingest`, oyun adı, kaynak, bölüm ve kural metni alır; metni chunklara ayırıp `data/uploads` altında saklar.
