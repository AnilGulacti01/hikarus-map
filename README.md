# hikarus-map

**Makinedeki her projeyi, belgeyi, kod dosyasını ve notu tek bir haritada indeksleyen, bağımlılıksız CLI.**

Bir ajan (veya insan) "bu bilgisayarda ne var?", "bu işi daha önce yaptım mı?", "bu proje neyle yazılmış?"
diye sorduğunda dosya sistemini karıştırmak yerine tek komutla cevap alır:

```bash
hikarus-map brief   # tüm makine, ~3k token
```

```
# HIKARUS-MAP 2026-11-25 19:42 · 41.208 dosya · kökler: ~
## Web (3)
P portfolyo | Web | ~/Projects/portfolyo | Next.js, React, Tailwind, git | 84/9.1k | kişisel site | 2 gün
...
## Bağlar (~ ortak stack · = aynı projenin kopyası)
L portfolyo ~ site-yedek
```

Özet: SQLite indeksi, artımlı tarama, sıfır bağımlılık, sıfır ağ erişimi.

---

## İçindekiler

- [Neden](#neden)
- [Özellikler](#özellikler)
- [Kurulum](#kurulum)
- [Hızlı başlangıç](#hızlı-başlangıç)
- [Komutlar](#komutlar)
- [brief formatı](#brief-formatı)
- [JSON çıktısı](#json-çıktısı)
- [Ne indeksler](#ne-indeksler)
- [Web arayüzü](#web-arayüzü)
- [Proje dokümanları](#proje-dokümanları)
- [Yapılandırma](#yapılandırma)
- [Gizlilik](#gizlilik)
- [Mimari](#mimari)
- [Ajan skill'i olarak kullanım](#ajan-skilli-olarak-kullanım)
- [Sınırlar](#sınırlar)
- [Geliştirme](#geliştirme)

---

## Neden

Bir kodlama ajanı her yeni görevde aynı sorularla başlar: Bu makinede hangi projeler var? Hangisi hangisiyle
aynı yığını paylaşıyor? Bu konuda daha önce not aldım mı? `ls`/`find`/`tree` ile bu cevapları toplamak hem
yavaş hem pahalıdır: her seferinde yeniden okunan binlerce dosya, ajanın bağlamını dolduran gürültü.

`hikarus-map` bunu bir kez yapar ve sonucu sorgulanabilir bir indekste tutar:

| Yaklaşım | Maliyet | Sonuç |
| --- | --- | --- |
| `find ~ -name "*.py"` | Dosya sayısıyla büyür | Ham liste, anlam yok |
| Her görevde ağaç taraması | Her seferinde tam I/O | Ajan bağlamı şişer |
| **`hikarus-map brief`** | **Sabit, ~3k token** | **Proje + stack + bağ + not özeti** |

---

## Özellikler

- **Artımlı tarama** — `(yol, boyut, mtime)` değişmediyse dosya bir daha okunmaz; silinenler indeksten temizlenir.
- **Proje tespiti** — `package.json`, `pyproject.toml`, `Cargo.toml`, `go.mod`, `.git`, `Podfile` gibi işaretlerden;
  işareti olmayan ama kod içeren klasörleri de kod dosyalarından projeye terfi ettirir.
- **Stack çıkarımı** — bağımlılık listelerinden (React, Next.js, FastAPI, PyTorch, NestJS, Electron…) ve
  build/config dosyalarından.
- **Bağlar** — ortak stack, not→proje bahsi, iç içe projeler, aynı projenin kopyaları.
- **Dört çıktı kanalı** — terminal (insan için `map`, ajan için `brief`), `--json`, yerel web arayüzü, markdown dokümanlar.
- **Sıfır bağımlılık** — yalnızca Python standart kütüphanesi (3.10+). `pip install` sonrası ağ gerekmez.
- **Yerel ve gizli** — hiçbir veri dışarı gitmez; `.env` gibi gizli dosyaların içeriği hiç okunmaz.
- **Windows dostu** — UTF-8 çıktı zorlanır, `AppData`/sistem dizinleri taranmaz.

---

## Kurulum

Python 3.10 veya üzeri gerekir. Başka bağımlılık yok.

```bash
git clone https://github.com/AnilGulacti01/hikarus-map.git
cd hikarus-map
python -m pip install --user -e .
```

`hikarus-map` komutu Python'un Scripts/bin dizinine düşer. Windows'ta tipik yol:

```bash
export PATH="$PATH:$HOME/AppData/Roaming/Python/Python314/Scripts"
```

`pipx` ile izole kurulum da çalışır:

```bash
pipx install .
```

Kurulumu doğrula:

```bash
hikarus-map --help
```

---

## Hızlı başlangıç

```bash
hikarus-map scan          # ev dizinini tara, indeksi oluştur (ilk seferde birkaç dakika)
hikarus-map brief         # ajan için kompakt harita
hikarus-map map           # insan için tam harita
hikarus-map show portfolyo
hikarus-map serve         # tarayıcıda arayüz: http://127.0.0.1:8765/
```

Sonraki taramalar artımlıdır: sadece değişen dosyalar okunur.

```bash
hikarus-map scan                     # hızlı, artımlı
hikarus-map scan --root D:/work      # ek kök dizin (kalıcı olarak kaydedilir)
hikarus-map scan --full              # her şeyi yeniden oku (indeks bozulduysa)
```

---

## Komutlar

Her komut `--json` destekler; makine okunur çıktı için onu kullan.

| Komut | Ne yapar |
| --- | --- |
| `hikarus-map scan [--root DIR] [--full] [--json]` | Dosya sistemini tarar, indeksi günceller (artımlı) |
| `hikarus-map brief [--tokens N] [--json]` | Ajan için kompakt harita; `N` yaklaşık token bütçesi (varsayılan 3000) |
| `hikarus-map map [--json]` | Tam harita: projeler, notlar, dosya türleri |
| `hikarus-map show <ad\|yol> [--json]` | Proje veya dosya detayı (stack, dosyalar, bağlar) |
| `hikarus-map find <sorgu> [--kind K] [--lang L] [--project P] [--limit N] [--json]` | Ad, yol, özet ve etiket içinde arama |
| `hikarus-map projects [--category C] [--stack S] [--json]` | Proje listesi, filtreli |
| `hikarus-map recent [--days N] [--limit N] [--json]` | Son değişen dosyalar |
| `hikarus-map stats [--json]` | İndeks istatistikleri |
| `hikarus-map docs [--out DIR] [--json]` | Her proje için markdown dokümanı + `INDEX.md` |
| `hikarus-map serve [--host H] [--port 8765] [--no-open]` | Yerel web arayüzü |
| `hikarus-map roots [--add DIR] [--remove DIR]` | Taranan kök dizinleri listele/düzenle |

`--kind` değerleri: `code`, `doc`, `note`, `config`, `media`, `archive`, `other`.

### Örnekler

```bash
hikarus-map find discord --kind code          # Discord kodu nerede?
hikarus-map find not --kind note --limit 10   # son notlar
hikarus-map projects --stack React            # React projeleri
hikarus-map projects --category Bot           # bot projeleri
hikarus-map recent --days 2                   # son 2 günde değişenler
hikarus-map show "~/Projects/api"             # yol ile de
```

---

## brief formatı

`brief` bilerek satır tabanlı ve yoğundur: bir ajanın tek bakışta sindirebileceği en küçük temsil.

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

| Önek | Anlam |
| --- | --- |
| `P` | Proje satırı |
| `N` | Not (proje dışı `.md`/`.txt`/`.rst`) |
| `R` | Son değişen, proje dışı dosya |
| `L` | Bağ (link) |

`--tokens N` bütçeyi belirler; çıktı bu bütçeyi aşmayacak şekilde kısaltılır (yaklaşık 4 karakter/token).

---

## JSON çıktısı

Bütün komutlar `--json` ile yapısal çıktı verir. `brief --json` örneği:

```json
{
  "scanned_at": "1764096721",
  "projects": [
    {
      "id": 12,
      "name": "portfolyo",
      "path": "C:/Users/me/Projects/portfolyo",
      "category": "Web",
      "stack": ["Next.js", "React", "Tailwind", "git"],
      "tags": [],
      "summary": "kişisel site",
      "files": 84,
      "code_lines": 9102,
      "bytes": 421337,
      "modified": "2026-11-23T14:02:11",
      "age_s": 176334
    }
  ],
  "map": "# HIKARUS-MAP ..."
}
```

---

## Ne indeksler

### Projeler

Bir klasör proje sayılır çünkü:

| Tür | İşaretler |
| --- | --- |
| Güçlü | `package.json`, `pyproject.toml`, `setup.py`, `Cargo.toml`, `go.mod`, `pom.xml`, `Gemfile`, `composer.json`, `pubspec.yaml`, `Podfile`, `Package.swift`, `mix.exs`, `*.sln`, `*.csproj`, `*.xcodeproj` |
| Zayıf | `requirements.txt`, `Pipfile`, `Makefile`, `CMakeLists.txt`, `Dockerfile`, `docker-compose.yml`, `tsconfig.json`, `vite.config.*` |
| Kendi başına | `.git`, güçlü işaretler (üst klasörün alt modülü değil, ayrı proje olduğunu kanıtlar) |
| Kod var, işaret yok | Yeterli sayıda kod dosyası içeren klasörler projeye terfi eder |

Her proje için çıkarılanlar: ad, kategori, stack, etiketler, özet (önce `package.json`/`pyproject.toml` açıklaması,
yoksa README'nin ilk anlamlı satırı), dosya/satır/bayt sayısı, son değişim, git remote ve dal.

**Kategoriler:** Web, Backend, Mobil, Masaüstü, Bot, CLI, Python, Sistem, Diğer.

### Dosyalar

Her dosya için tür (`code`/`doc`/`note`/`config`/`media`/`archive`/`other`), dil, satır, boyut ve mtime tutulur.
60'tan fazla dil tanınır (Python, TypeScript, Rust, Go, C#, Solidity, Zig…).

### Notlar

Proje dışındaki `.md`/`.markdown`/`.rst`/`.txt` dosyaları, ilk anlamlı satırıyla birlikte listelenir. Lisans,
`NOTICE`, `CHANGELOG` gibi dosyalar not sayılmaz.

### Bağlar

| Bağ | Anlam |
| --- | --- |
| `shares-stack` | İki proje aynı stack etiketlerini paylaşıyor (ağırlık = ortak etiket sayısı) |
| `mentions` | Bir not, bir projeden bahsediyor |
| `part-of` / `has-part` | Proje başka bir projenin içinde (monorepo, çalışma alanı) |
| `duplicate-of` | Aynı adlı proje kopyası (örn. `Desktop/eski/yedek/...`) |

Kopyalar ayrı proje olarak görünür ama `duplicate-of` ile işaretlenir, böylece ajan yedeği asıl sanmaz.

---

## Web arayüzü

```bash
hikarus-map serve            # http://127.0.0.1:8765/ açar
hikarus-map serve --no-open --port 9000
```

`http.server` tabanlı, bağımlılıksız ve CDN'siz yerel arayüz: kategori filtreleri, canlı arama, proje detayı
(stack, dosyalar, tıklanabilir bağlar), notlar ve tek tuşla "tara" düğmesi. Yalnızca `127.0.0.1`'i dinler,
dışarıya açılmaz. Ajan için `brief`/`find` her zaman daha ucuzdur.

---

## Proje dokümanları

`docs` her proje için ayrı bir markdown dosyası üretir:

```bash
hikarus-map docs                                  # ~/.hikarus-map/docs/
hikarus-map docs --out ~/Desktop/hikarus-map-docs
```

Her doküman: kategori, stack, yol, boyut, son değişim, git dalı, README'den açıklama, öne çıkan dosyalar
(üretilmiş kod atlanır), bağlar ve o projedeki notlar. `INDEX.md` ise tüm projeleri kategori kategori
tablolar ve dosya yollarıyla listeler.

Bir projenin "ne yaptığını" anlatmak gerektiğinde en hızlı yol budur:

```bash
hikarus-map docs && cat ~/.hikarus-map/docs/INDEX.md
```

---

## Yapılandırma

| Ne | Nerede |
| --- | --- |
| İndeks | `~/.hikarus-map/index.db` (SQLite) |
| Ayar | `~/.hikarus-map/config.json` |
| Dokümanlar | `~/.hikarus-map/docs/` |
| Kök dizinleri değiştir | `hikarus-map roots --add D:/work` · `hikarus-map roots --remove` |
| Veri dizinini taşı | `HIKARUS_MAP_HOME=/başka/yer` ortam değişkeni |

`config.json` alanları:

```json
{
  "roots": ["C:/Users/me"],
  "prune": ["D:/buyuk-arsiv"]
}
```

- `roots`: taranacak kök dizinler (varsayılan: ev dizini).
- `prune`: varsayılan filtrelere **ek** olarak atlanacak klasör adları.

Varsayılan olarak atlananlar: `AppData`, `Windows`, `Program Files`, `ProgramData`, `OneDrive`,
`node_modules`, `.venv`, `site-packages`, `dist`, `build`, `target`, `.next`, `.cache`, `.git`,
oyun/araç önbellekleri ve benzeri gürültü.

---

## Gizlilik

- Tüm çıktı yereldir; hiçbir komut ağa çıkmaz, telemetri yoktur.
- `.env` ve benzeri gizli dosyaların **içeriği asla okunmaz**, yalnızca yolu kaydedilir.
- İndeks, dosyaların yalnızca üst verisini (yol, boyut, mtime, satır sayısı, kısa özet) tutar; dosya içeriği
  veritabanına yazılmaz.
- Web arayüzü `127.0.0.1` ile sınırlıdır.
- İstediğin zaman sil: `rm -rf ~/.hikarus-map`.

---

## Mimari

| Dosya | Sorumluluk |
| --- | --- |
| `hikarus_map/scan.py` | Dosya sistemi yürüyüşü, gürültü filtresi, proje tespiti, stack/kategori/özet çıkarımı, bağ kurma |
| `hikarus_map/db.py` | SQLite şeması (`meta`, `projects`, `files`, `links`), bağlantı, ayar okuma/yazma |
| `hikarus_map/render.py` | `brief`, `map`, `show` metin çıktıları |
| `hikarus_map/cli.py` | argparse komutları, `--json` çıktısı |
| `hikarus_map/docs.py` | Proje başına markdown dokümanı ve `INDEX.md` |
| `hikarus_map/web.py` | Standart kütüphane ile yerel HTTP arayüzü |

Tarama akışı:

```
roots → yürüyüş (prune) → dosya sınıflandırma → (yol,boyut,mtime) karşılaştırma
     → proje tespiti + stack/özet → bağlar (stack, mention, part-of, duplicate)
     → SQLite yazımı → render (brief/map/json/web/docs)
```

Tasarım kararları:

- **Artımlı**: `scan_gen` sayacı ile bu taramada görülmeyen satırlar silinir; indeks ile disk arasında
  "hayalet dosya" kalmaz.
- **Tek geçiş**: ağaç bir kez yürünür, okuma 400 KB ile sınırlanır; 600 bin dosyada durur (güvenlik freni).
- **Bağımlılıksız**: web arayüzü dâhil her şey standart kütüphane; `pip install` kırılmaz.

---

## Ajan skilli olarak kullanım

Depodaki [`SKILL.md`](SKILL.md) bir ajan becerisidir (skill). Codex/Claude/Codebuff gibi araçlar bu dosyayı
okuyarak `hikarus-map` komutlarını ne zaman ve nasıl kullanacağını öğrenir.

```bash
# proje bazlı
mkdir -p .agents/skills/hikarus-map
cp SKILL.md .agents/skills/hikarus-map/

# veya global
mkdir -p ~/.agents/skills/hikarus-map
cp SKILL.md ~/.agents/skills/hikarus-map/
```

Skill'in önerdiği akış: `brief` ile başla → ilgini çeken projeyi `show` ile aç → ayrıntı için `find`/`recent`.
Index bayatsa `scan` (artımlı), yalnızca gerekiyorsa `--full`.

---

## Sınırlar

- Tek makine içindir; uzak/SSH dosya sistemleri için tasarlanmadı.
- Proje tespiti heuristiktir: işaretsiz ve kod içermeyen klasörler proje sayılmaz.
- Özet, README'nin ilk anlamlı satırıdır; yapay zekâ ile yazılmış açıklama üretmez (isteksiz ve yereldir).
- Çok büyük ağaçlarda (milyonlarca dosya) ilk tarama dakikalar sürebilir; sonrası artımlıdır.
- Silinen kök dizinler bir sonraki `scan`'de indeksten düşer.

---

## Geliştirme

Kurulum yapmadan kaynaktan çalıştırma:

```bash
python -m hikarus_map brief          # paket dizininden
python -m hikarus_map scan --root ./test-klasoru
```

Kod stili: standart kütüphane, tip ipuçları, modül başına tek sorumluluk. Testler için geçici bir kök dizin
verip `HIKARUS_MAP_HOME` ile indeksi ayırmak en pratik yoldur:

```bash
HIKARUS_MAP_HOME=/tmp/hm-test python -m hikarus_map scan --root /tmp/hm-test/root
```

---

## Lisans

Lisans dosyası henüz eklenmedi. Kullanmadan önce depo sahibiyle iletişime geç.
