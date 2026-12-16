# Kanal Paneli

Kendi YouTube kanalının istatistiklerini toplayan, rapor yazan, konu öneren ve senaryoyu Claude, Gemini ve ChatGPT ile birlikte geliştiren, kendi bilgisayarında çalışan bir uygulama.

## Neler yapıyor

| Sayfa | Ne var |
|---|---|
| **Panel** | Shorts ve uzun videolar ayrı: izlenme, etkileşimli izlenme, izlenme süresi, ortalama izlenme oranı, net abone, tahmini gelir, RPM. Hepsi bir önceki dönemle kıyaslanır. Günlük grafik, **saatlik izlenme artışı** (son 72 saat), günlük gelir ve son dönemde en hızlı giden videolar. |
| **Videolar** | Tüm videolar tek tabloda. Her videonun **kat skoru** da var: izlenmesinin, aynı türdeki videolarının medyanına oranı (3x = normalin üç katı). |
| **Rapor** | Veriye dayalı kanal raporu ve "nereleri geliştirebilirim" önerileri. |
| **Konu önerisi** | Kanalın verisine, profiline ve geri bildirimlerine göre konu önerir. 👍/👎 verdikçe zevkine oturur. "Bu konu nasıl, kanalda yapıldı mı?" kontrolü de burada. |
| **Senaryo atölyesi** | Claude taslağı yazar, Gemini ve ChatGPT inceler, Claude incelemelerdeki iyi önerileri alıp yeni sürümü yazar. Tüm sürümler saklanır. |
| **Kanal profili** | Uygulamanın "eğitimi": kanalı, kitleyi, tarzını ve istemediğin konuları yazarsın. Ayrıca verilerden otomatik bir profil çıkarılır. |

Senaryo ve konu seçiminde senin kılavuzların kullanılır: `app/prompts/` klasöründeki senaryo dili, Shorts ve uzun form kuralları. Bu dosyaları düzenlersen uygulama yeni hâlini kullanır.

### Veri ne sıklıkla güncelleniyor

- **Her saat başı:** videoların herkese açık sayaçları (izlenme, beğeni, yorum). Saatlik grafik buradan çıkar ve uygulama açık kaldığı sürece birikir.
- **Günde iki kez (08:15 ve 20:15):** YouTube Analytics'ten günlük veriler. Etkileşimli izlenme, izlenme süresi, izlenme oranı, abone ve gelir buradan gelir. YouTube bu veriyi 2-3 gün gecikmeyle verir.
- Uygulama kapalıyken kaçan ölçümler açılışta çekilir. Saatlik geçmiş ise sadece uygulama açıkken birikir.

## Kurulum (bir kerelik, ~15 dakika)

### 0. Python

Mac'te Terminal'i aç ve `python3 --version` yaz. 3.10 ya da daha yeni bir sürüm görünmüyorsa [python.org](https://www.python.org/downloads/) adresinden Python'u kur.

### 1. Uygulamayı indir ve başlat

```bash
git clone https://github.com/usbasarir/ugurbasarir.git
cd ugurbasarir
./baslat.command
```

Mac'te sonraki seferlerde Finder'dan `baslat.command` dosyasına çift tıklaman yeterli. İlk açılışta gerekli paketleri kurar, sonra tarayıcıda `http://127.0.0.1:8787` adresini açar.

Önce örnek verilerle denemek istersen: `./baslat.command --demo`

**Mac uygulaması (önerilen):** Bir kez `./mac/uygulama-kur.sh` çalıştır. Xcode kuruluysa `mac/KanalPaneli/KanalPaneli.swift` derlenir ve Uygulamalar klasörüne kendi penceresi olan **Kanal Paneli** gelir; Xcode yoksa paneli tarayıcıda açan basit bir sürüm kurulur. Bundan sonra Terminal'e gerek kalmaz: simgeye tıklayınca uygulama kendini GitHub'dan günceller, sunucuyu arka planda başlatır ve paneli gösterir. Pencereyi kapatınca (⌘W) arka planda veri toplamaya devam eder; tamamen kapatmak için ⌘Q. İlk açılışta macOS Masaüstü izni isteyebilir (Sistem Ayarları → Gizlilik ve Güvenlik → Tam Disk Erişimi → Kanal Paneli). Hata olursa ayrıntı `data/uygulama.log` dosyasında.

### 2. YouTube bağlantısı (Google Cloud, ücretsiz)

1. [console.cloud.google.com](https://console.cloud.google.com/) adresine kanalının bağlı olduğu Google hesabıyla gir. Üstten **yeni proje** oluştur (adı örneğin "Kanal Paneli").
2. **APIs & Services → Library** bölümünde şu iki API'yi bulup **Enable**'a bas:
   - YouTube Data API v3
   - YouTube Analytics API
3. **Google Auth Platform → Branding / Audience** (eski adıyla "OAuth consent screen"):
   - Uygulama adı: "Kanal Paneli". Destek e-postası: kendi adresin.
   - Kitle: **External**.
   - **Test users** listesine kanalın bağlı olduğu Gmail adresini ekle.
   - Bağlantının her hafta kopmaması için **Publish app** ile uygulamayı "In production" durumuna al. Google doğrulama istemez, sadece izin ekranında "Google bu uygulamayı doğrulamadı" uyarısı çıkar. Orada **Gelişmiş → Kanal Paneli'ne git** demen yeterli; uygulama senin.
4. **Clients** (ya da **Credentials → Create credentials → OAuth client ID**): türü **Desktop app** seç, oluştur ve **JSON'u indir**.
5. Uygulamada **Ayarlar → Google OAuth dosyasını ekle** kutusuna indirdiğin JSON dosyasının içeriğini yapıştır ve kaydet.
6. **YouTube'u bağla** düğmesine bas. Tarayıcıda Google izin ekranı açılır; kanalını seç ve izin ver. Kanalın bir "marka hesabı"ndaysa, izin ekranında o kanalı seçtiğinden emin ol.

İlk bağlantıda son 1 yılın günlük verisi ve tüm videolar çekilir. Bu birkaç dakika sürebilir.

> Gelir verisi yalnızca kanal YouTube İş Ortağı Programı'ndaysa gelir. Değilse gelir alanları boş kalır, gerisi çalışır.

### 3. Yapay zekâ bağlantıları (abonelik modu, API kredisi gerekmez)

Uygulama Claude, ChatGPT ve Gemini işlerini bu bilgisayarda, **kendi hesabınla giriş yaptığın resmi araçlar** üzerinden yaptırır. Kullanım API kredisinden değil, aboneliğinin limitinden düşer. Terminal'de her biri için **bir kerelik** şunları yap:

| | Kur | Giriş yap (bir kez) |
|---|---|---|
| **Claude** (Claude Code) | `curl -fsSL https://claude.ai/install.sh \| bash` | `claude` yaz, açılınca `/login` ile Claude hesabına gir |
| **ChatGPT** (Codex) | `brew install node`, sonra `npm install -g @openai/codex` | `codex login` → "Sign in with ChatGPT" |
| **Gemini** (Gemini CLI) | `npm install -g @google/gemini-cli` | `gemini` yaz → "Login with Google" |

`brew` komutu yoksa önce [brew.sh](https://brew.sh) adresindeki tek satırlık komutla Homebrew'u kur.

Sonra uygulamada **Ayarlar → Yapay zekâ bağlantıları** bölümünde her birinin yanındaki **Test et**'e bas. "çalışıyor" mesajı geliyorsa hazırdır.

- Senaryo kuralların her istekte gönderildiği için uzun senaryo oturumları abonelik limitini (özellikle Claude Pro'nun 5 saatlik limitini) daha hızlı doldurur. Limit dolarsa uygulama bunu söyler, bir süre sonra tekrar denersin.
- Araçlar boş bir çalışma klasöründe, dosya yazma ve komut çalıştırma kapalıyken çağrılır. Sadece metin üretirler.
- İstersen herhangi biri için **API** moduna geçip API anahtarı girebilirsin. Anahtarı aşağıdaki API anahtarları bölümüne gir. Bu modda ücret kullandıkça ödenir.

Varsayılan olarak konu önerisi ve rapor **Gemini** ile, senaryo yazımı **Claude** ile yapılır. Bunu Ayarlar'dan değiştirebilirsin.

YouTube izni (ve girersen API anahtarları) yalnızca bu bilgisayarda, `data/` klasöründe saklanır. Bu klasör git'e gönderilmez.

## Kullanım akışı

1. **Kanal profili** sayfasını doldur, sonra **Verilerden profil çıkar**'a bas ve çıkan metni düzelt.
2. **Rapor** sayfasından ilk raporu al.
3. **Konu önerisi**'nde önerileri al ve her birine 👍/👎 ver. 👎 verirken nedenini yazarsan öneriler daha çabuk düzelir.
4. Beğendiğin konuda **Senaryoya dönüştür**'e bas:
   - Claude taslağı yazar.
   - **İncelet:** Gemini ve ChatGPT eleştirip kendi düzeltilmiş hâllerini verir.
   - **Birleştir:** Claude incelemelerden kılavuzuna uyanları alıp yeni sürümü yazar.
   - **Talimatla düzelt:** "hook daha iddialı olsun" gibi tek bir istek.
   - **Elle düzenle:** metni kendin düzeltip yeni sürüm olarak kaydedersin.

## Referans senaryolar

`~/Desktop/Youtube/Script Referans` klasöründeki senaryolar (.txt, .md, .docx, .rtf, .doc) senaryo yazma, inceletme, birleştirme ve düzeltmede bütün yapay zekâlara örnek olarak verilir. En yeni dosyalar önce gelir, toplam ~60 bin karakter. Klasörü **Kanal profili → Referans senaryolarım** bölümünden değiştirebilirsin. Pages ve PDF okunmaz, onları Word ya da metin olarak dışa aktar.

## Video (RedPuppet)

ChatGPT'deki (Codex) RedPuppet becerisi `skills/redpuppet/` klasöründe. Codex'te nasıl çalışıyorsa Claude Code'da da aynı kurallarla çalışacak şekilde uyarlandı. Biri limite takılırsa aynı proje klasöründen öteki devam eder.

1. **Beceriyi Claude Code'a kur (bir kez):** `./skills/kur.sh ~/Downloads/redpuppet.zip`. Zip verilirse referans videolar da kopyalanır. Codex'teki kopyayı da güncellemek istersen sona `--codex` ekle; eskisi yedeklenir.
2. **Senaryo atölyesinde planı çıkar:** **4. Video** kutusundan "Sahne planı + görsel prompt'ları"na bas. Planlama Gemini ile ücretsiz yapılır, Codex ya da Claude kredisi harcanmaz.
3. **Proje klasörünü oluştur:** **Video projesine aktar** düğmesi `~/Desktop/Youtube/Projeler/<video-adı>/` klasörünü açar. İçinde senaryo, sahne planı, görsel prompt'ları ve `gorseller/`, `ses/`, `render/` klasörleri olur.
4. **Görselleri hazırla:** Prompt'ları Gemini'de kendin üretip `gorseller/` klasörüne koyarsan ajan bu işe hiç kredi harcamaz. İstersen bunu da ajana bırakabilirsin.
5. **Render'ı başlat:** Klasörde `claude` (ya da Codex) aç ve şunu yaz: "redpuppet becerisiyle bu projenin 360p ön izlemesini hazırla". Onay ve 1080p adımları becerideki gibi devam eder.

Referans videolar (`*.mp4`) repo herkese açık olduğu için git'e eklenmez. `kur.sh` onları zip'ten kurar.

## Teknik

- Python (FastAPI + SQLite), arayüz düz HTML/JS (Chart.js, marked).
- `app/youtube.py`: YouTube Data API v3 ve Analytics API v2.
- `app/stats.py`: panel hesapları ve yapay zekâya verilen kanal özeti.
- `app/llm.py`: Claude, Gemini ve ChatGPT bağlantıları (abonelik modu: `claude -p`, `codex exec`, `gemini -p`; API modu: resmi SDK'lar).
- `app/ai.py`: profil, konu önerisi, rapor ve senaryo atölyesi.
- Shorts tespiti: Analytics'te içerik türü alanı (`creatorContentType`). Video bazında ise süreye ve `youtube.com/shorts/ID` adresine bakılır.

Elle çalıştırma:

```bash
python3 -m venv .venv && source .venv/bin/activate
pip install -r requirements.txt
python run.py            # ya da: python run.py --demo
```
