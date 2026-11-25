---
name: hikarus-map
description: Bu bilgisayardaki tüm projeleri, belgeleri, kodu ve notları tek bir haritada indeksleyen yerel CLI. Kullanıcı "bilgisayarımda ne var", "hangi projelerim var", "bu konuda notum/belgem var mı", "daha önce bunu yazdım mı" diye sorduğunda, ya da yeni bir işe başlamadan önce mükerrer iş yapmamak için `hikarus-map brief` ile başla; `show`, `find`, `recent` ile derinleş. Yol, stack, kategori, boyut, son değişim ve dosyalar/notlar arasındaki bağları verir.
---

# hikarus-map (agent skill)

Bu makinedeki **tüm projeleri, belgeleri, kodu ve notları** tek bir haritada indeksler.
Bir ajan, "bu bilgisayarda ne var?" sorusuna cevap bulmak için önce haritaya bakmalı; dosya sisteminde
`find`/`ls` ile gezinmemeli.

## Ne zaman kullan

- Kullanıcı "bir projem var mı", "belgelerim nerede", "bu konuda notum var mı" diye sorarsa
- Yeni bir işe başlamadan önce aynı işin daha önce yapılıp yapılmadığını anlamak için (mükerrer iş yapmamak)
- Bir projenin teknoloji yığını, boyutu, son değişimi ve bağlı notları öğrenmek için
- Kullanıcının bildiğinden fazlasını (unutulmuş projeler, eski yedekler) ortaya çıkarmak için

## Akış (her zaman bu sıra)

1. `hikarus-map brief` — tüm haritayı ~3k token'da al. Buradan proje adı ve yolunu seç.
2. `hikarus-map show <ad>` — projenin detayı, dosyaları, bağları.
3. `hikarus-map find <kelime>` — belirli bir dosya/not ararken.
4. `hikarus-map recent --days 7` — son değişenler.

Index bayatsa: `hikarus-map scan` (artımlı, sadece değişenleri okur). Sadece kullanıcı isterse `--full` kullan.

## Komutlar

| Komut | Ne yapar |
|---|---|
| `hikarus-map scan [--root DIR] [--full] [--json]` | Dosya sistemini tarar, indexi günceller |
| `hikarus-map map [--json]` | Tam harita: projeler, notlar, türler |
| `hikarus-map brief [--tokens N] [--json]` | Agent için kompakt harita (P/N/R/L satırları) |
| `hikarus-map show <ad\|yol> [--json]` | Proje veya dosya detayı |
| `hikarus-map find <sorgu> [--kind code\|doc\|note\|config] [--lang] [--project] [--json]` | Arama |
| `hikarus-map projects [--category] [--stack] [--json]` | Proje listesi |
| `hikarus-map recent [--days N] [--json]` | Son değişen dosyalar |
| `hikarus-map stats [--json]` | Index istatistikleri |
| `hikarus-map docs [--out DIR]` | Her proje için markdown dokümanı (`~/.hikarus-map/docs/INDEX.md`) |
| `hikarus-map serve [--port 8765] [--no-open]` | Yerel web arayüzü (tarayıcıda harita) |
| `hikarus-map roots [--add DIR] [--remove DIR]` | Taranan kök dizinler |

Tüm komutlar `--json` destekler. Makine okunur çıktı için bunu kullan.

Kullanıcı "bu proje ne yapıyor / ne işe yarıyor" derse `hikarus-map docs` çalıştır ve
`~/.hikarus-map/docs/<ad>-<id>.md` dosyasını oku (README'den açıklama, stack, dosyalar, bağlar).

Kullanıcı görsel/gezinilebilir isterse `hikarus-map serve` → `http://127.0.0.1:8765/`
(proje listesi, arama, detay, bağlar, "tara" butonu). Ajan için `brief`/`find` her zaman daha ucuzdur.

## brief formatı (satır önekleri)

```
# HIKARUS-MAP <tarıma zamanı> · <dosya sayısı> · kökler: ~
## <Kategori> (<n>)
P <ad> | <kategori> | <yol> | <stack> | <dosya>/<satır> | <özet> | <son değişim>
## Notlar (<n>)
N <yol> | <ilk anlamlı satır>
## Proje dışı son değişenler
R <yol> | <tür> | <satır> | <yaş>
## Bağlar (~ ortak stack · = aynı projenin kopyası)
L <a> ~ <b>
```

## Notlar

- Index `~/.hikarus-map/index.db` (SQLite). `HIKARUS_MAP_HOME` ile yeri değiştirilebilir.
- Varsayılan kök: ev dizini. `AppData`, `node_modules`, `.git`, oyun/önbellek dizinleri tarama dışında.
- `.env` ve benzeri gizli dosyaların **içeriği** asla okunmaz, sadece yol kaydedilir.
- Proje tespiti: `package.json`, `pyproject.toml`, `Cargo.toml`, `.git` gibi işaretler + işaretsiz ama kod
  içeren klasörler.
- Proje kopyaları (örn. `Desktop/eski/yedek/...`) ayrı proje olarak görünür ve `duplicate-of` bağıyla işaretlenir.
