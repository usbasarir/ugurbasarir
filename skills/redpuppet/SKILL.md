---
name: redpuppet
description: YouTube belgeselleri için RedPuppet tarzı 2.5D animasyon üret. Phil Ivey, siyah-beyaz fotoğraf dokusu, kırmızı vurgular, paralaks, harita kolajı veya MP3’ten bölüm istendiğinde kullan.
---

# RedPuppet

Kullanıcının güncel talebi önceliklidir. Bu tercihleri yeni hikâyeye uyarla. Video üretiminde aşağıdaki iki aşamalı onay sürecini uygula.

## Hangi ajanla çalışıyorsun (Codex ya da Claude Code)

Bu beceri hem Codex'te hem Claude Code'da aynı kurallarla çalışır. Bir ajanın limiti dolarsa öteki aynı proje klasöründen devam eder.

- **Proje klasörü:** Kanal Paneli'nin "Video projesine aktar" düğmesi `~/Desktop/Youtube/Projeler/<video-adı>/` klasörünü açar. İçinde `senaryo.md`, `sahne-plani.md` ve `gorsel-promptlari.md` bulunur. Sahne planı ve görsel prompt'ları hazırsa onları baştan yazma: kontrol et, ses kaydına göre zamanla ve üretime geç. Böylece planlama için kredi harcanmaz.
- **Görseller:** `gorseller/` klasöründe hazır görsel varsa önce onları kullan. Kullanıcı prompt'ları Gemini'de kendisi üretip bu klasöre koyabilir. Eksik görselleri Gemini'de üret: Codex'te uygulama içi tarayıcıyla, Claude Code'da Claude in Chrome uzantısıyla kullanıcının açık Gemini oturumunda. Gemini'ye erişilemiyorsa başka bir görsel aracına kendiliğinden geçme; hangi görsellerin eksik olduğunu listele ve kullanıcıya sor.
- **Referans videolar:** Videoları (`references/*.mp4`) izleyemiyorsan FFmpeg ile birkaç kare çıkarıp onlara bak.
- **Önceki işin yolları:** `~/Documents/Codex/...` gibi önceki Codex çalışma yolları yalnızca örnek. Claude Code'da bu dosyalar varsa okuyabilirsin. Yoksa aynı işlevleri proje klasöründe yeniden yaz.
- **Kredi:** Ön izleme ve onay sürecini aynen uygula. Gereksiz tekrar render, kare analizi ve uzun açıklamadan kaçın.

## Önceki üretimde kullanılan araçlar

Phil Ivey 13A V3’te yeni görseller Gemini’de hazırlandı. Sahne katmanları Node.js ve `@napi-rs/canvas` ile kare kare birleştirildi. RGBA kareler FFmpeg’e aktarıldı, 30 fps H.264 olarak kodlandı ve lens odağı ayrı bir geçişte işlendi. 1080p çıktıya ayrı SFX miksi AAC olarak eklendi. `scripts/focus.py` Python 3, FFmpeg ve ffprobe gerektirir. Saat geçişinin zamanlaması `scripts/clock-reveal.cjs` içinde yer alır.

Bölüm notlarındaki eski proje yolları ve `~/Desktop/B-Roll/Assets/Sfx/` önceki çalışmanın yerel kaynaklarını gösterir. Yeni işte kullanıcının sağladığı proje klasöründeki karşılıklarını bul. Kaynak ses, sahne katmanları ve özgün SFX dosyaları bölüm girdileridir. Eksik kaynakları veya Gemini erişiminin durumunu üretime başlamadan belirle.

## Yeni bölüm ve görsel üretimi

- Phil Ivey belgeseline devam ederken [13A V3 kurgu ve üretim notlarını](references/bolum-13a.md) ve [11 V2 ile 12. bölüm notlarını](references/bolum-11-12.md) uygula. Çelişkide 13A V3 önceliklidir. Eski girişi ilgili teknikler için kullan.
- Tanınması gereken karakter için döneme uygun, yüzü net bir fotoğrafı üretime referans olarak ekle. Yürüyüş planlarında mekânı baştan insansız üret. Hareketli karakteri ve varsa ön plandaki kişileri ayrı katmanlara al. 
- Önemli olayları farklı bakış açılarıyla sahnele. Karar anında kişinin tepkisini, nesnenin hareketini ve sonucunu göster. Belge üzerindeki tutarı doğrudan kâğıt dokusuna yerleştir.
- Ses efektlerini seyrek tut. Her kesmeye veya harekete vurgu ekleme. Darbe sesinin ilk belirgin atağını temas karesine hizala. Para sayaçlarının özel kuralları aşağıda.
- Önce kullanıcının fotoğraflarını ve mevcut sahne katmanlarını değerlendir. Gereken yeni fotoğraf, karakter, dekor ve sahne görsellerini **Gemini’de** üret. Kullanıcı başka bir araç istemedikçe ImageGen’e geçme. Gemini erişilemiyorsa mevcut kaynaklarla devam et, eksik görsel üretimi için engeli bildir. 12. bölümdeki temsili hâkim mevcut haliyle onaylandı.
- Gerçek fotoğrafları bantsız bırak. Canlandırmalarda göz hizasına ince, kırmızı kuru fırça bandı koy ve başla birlikte hareket ettir. Önceden onaylanmış özel sahnelerin istisnalarını koru.

## Ses, onay ve teslim

1. Kullanıcının ses kaydını ana zaman çizgisi olarak kullan. Cümle başlangıçlarını, vurguları, duraklamaları ve bitişi işaretle. Planları, karakter hareketlerini ve efektleri bu noktalara senkronla. Anlatım ve ses efektlerini (SFX) ayrı kanallarda tut. Sadece metin geldiyse sahne planını hazırla ve ses kaydını iste. Kayıt gelmeden sesli ön izlemeyi üretme.
2. İlk teslim yalnızca 640×360 ön izleme olsun. Kullanıcının orijinal sesini duyulur tut. Hazır efektler varsa ayrı kanaldan anlatımı örtmeyecek düzeyde ekle. Ön izlemeyi sun ve kullanıcının bu sürüme açık onayını bekle. Revizyon istenirse yeni 360p sürümü aynı sesle sun. Metin veya sahne planı onayını video onayı sayma.
3. Onaydan sonra aynı projeyi kaynak katmanlardan 1920×1080 olarak yeniden render et. Onaylanan süreyi, kesmeleri ve efekt zamanlarını kare düzeyinde koru. 360p dosyayı büyütme. Nihai videonun sesinde yalnızca sahneyle senkron SFX olsun. Anlatım, konuşma ve müzik kanallarını dışa aktarma. “1080 al” açık onaydır. Kredi tasarrufu için doğrudan render al. Yalnız ayrı SFX kaynağını eşleştir ve çıktı bilgilerini kısaca doğrula. Tekrar kare analizi, görsel karşılaştırma veya ayrıntılı ses incelemesi yapma. Böylece kullanıcı kendi kaydını başlangıçtan itibaren tekrar hizalayabilir.
4. İki aşamada da varsayılan 30 fps, H.264 MP4 ve AAC ses kullan. Farklı en-boy oranı istenirse kompozisyonu koruyarak ön izleme ve final boyutlarını uyarla.

## Belgesel kurgusu ve harita

Phil Ivey tarzı kolaj, harita, renkli geçiş, kapanış veya benzer bir hook hazırlarken [onaylanan kurgu notlarını](references/phil-ivey.md) ve [örnek videoyu](references/phil-ivey.mp4) incele. Önce kontrol kareleri al. İstenen kapsam tek sahneyse önizlemeyi o sahneyle sınırla.

- Haritalarda mekânları tam bina silüetiyle göster. Bütün binalara aynı ince kırık beyaz sticker kenarını ve hafif sağ alt gölgeyi uygula. 1080p için yaklaşık 6 px dış kenarla başla. Çatıyı, bacaları ve giriş basamaklarını kadrajda tut. Fotoğraf çerçevesi kullanma. Kaynak eksikse uygun tam görünüm ara veya kullanıcının onayladığı temsili tamamlamayı açıkça belirt.
- Binanın tabanını gerçek şehir noktasına hizala. Harita, kırmızı raptiyeler, rota ve bina tabanları pan ve zoom boyunca birlikte hareket etsin. Kırmızı kesik rotayı iki raptiye arasına çiz. Şehir adı ve tutarı altta ayrı şeritlerde göster. Çakışmaları hareketin başı, ortası ve sonunda denetle.
- Kalıcı palet siyah beyaz ve seçici kırmızı. Renkli sola whip pan yalnız seçilmiş mekân ve anlatı değişimlerinde kullanılır. Mor ve kırmızı renkler hareketin ortasında kısa süreli görünür, planlara renk filtresi taşmaz. Aynı mekânda paralaks ve lens odağı, sürprizde kısa yaklaşma, dramatik anda yavaş kamera ve bloom tercih et.
- Kullanıcının istediği kapanış metninde her sözcük ayrı ayrı aşağıdan yukarı yükselerek sıfır opaklıktan görünür hale gelir. Ölçek sabit kalır. Dişli seslerini sözcük vuruşlarına hizala. Ek anahtar kelimelerle anlatımı tekrarlama.

## Para sayaçları

- Her para miktarı geçtiğinde tutarı sesli sayaçla göster. Para birimini koru. Belirsiz miktarlara kesin rakam uydurma.
- Kaynak klasör `~/Desktop/B-Roll/Assets/Sfx/`. Sayaç çalışırken `Calculating Data Ui Sound.mp3` için −13 dB kazanç ve 10 kHz alçak geçiren filtre uygula. Son karede sayma sesini bitir.
- `Cash Register 01.mp3` için −11,5 dB uygula. Metalik “ching” vuruşunu son değerin ilk karesine hizala. Dosyanın başından yaklaşık 0,25 saniye sonrasını kontrol et ve vuruşun gerçek konumuna göre sesi öne çek. Her iki efekti de anlatımdan bağımsız SFX kanalında tut.

## Görsel referans

[Netlik örneği v9](references/v9.mp4) bu beceriyle birlikte gelir. Yeni sahnenin temposunu ve renklerini belirlerken incele. V9 yalnızca kompozisyon ve hareket referansıdır. Bulanıklığı fazla güçlüdür. Odak için aşağıdaki daha hafif değerleri kullan. Örnek düşük çözünürlüklü bir stil referansıdır. Süre, kişiler, mekân ve nesneler yeni metne göre değişir.

## Sahne ve renk

- Anlatımı tekrarlayan anahtar kelimeleri, eylem etiketlerini ve ek açıklama kartlarını kendiliğinden yazma. Hareketi görselle anlat. Kimlik, yer, tarih ve tutar gibi gerekli bilgileri kısa tut. Kullanıcı açıkça belirli bir yazı isterse yalnızca istenen ifadeyi kullan. Henüz tanıtılmamış kişileri önceki planlarda gösterme.

- Anlatımın her cümlesini bir eylem veya bilgiyle eşleştir. Metin ve kayıt farklıysa zamanlamada kaydı esas al.
- Verilen görsel referanslarda kimlik, saç, kıyafet, oturma sırası ve mekân yönlerini koru. Yeni görseller gerekiyorsa aynı ana kareden tutarlı açıları, temiz arka planı ve ayrı hareket edecek öğeleri hazırla. Mekânı ilk gösterdiğinde orada olması gereken kişiler ve sonraki planın nesneleri yerlerinde olsun.
- Fotoğraf gerçekliğinde, gümüş tonlu siyah-beyaz ortam, yüzlerde okunaklı ışık ve doğal omuz anatomisi kullan. Doygun kırmızıyı hikâyedeki kilit nesneye, kumaş detayına veya küçük göstergelere ayır. Örnekte kart sırtı, fişler, cep mendili ve çiçekler kırmızı. Metinde önemli bir renk varsa koru. Vurguyu baş arkasına dekoratif şeritlerle taşıma.
- Karakterlerde sticker varsayılan olarak kapalıdır. Harita binalarına yukarıdaki beyaz kenarı uygula. Sticker istenirse belirtilen zaman kodundaki aynı karakter katmanlarının dışına ince kırık beyaz kontur ve sağ alta kırmızı gölge ekle. Ön izleme istenmişse ayrı PNG ver.

## Hareket

- Zaman atlaması veya öğle arası gibi uygun anlatı anlarında [saatten sahneye geçişi](references/saat-gecisi.md) kullan. Saat aşağı inerken mekân, masa, karakterler ve ön plan nesneleri birbirini takip ederek kadrajı doldurur. Örnek klip ve yeniden kullanılabilir zamanlama fonksiyonu bağlantıdaki notta yer alır.
- Phil Ivey ikinci bölümünde gerçek çocukluk ve aile fotoğraflarını göz bandı olmadan, kişileri oynatmadan göster. “8 yaşında” etiketi ekleme. Ofis canlandırmasında iş arkadaşlarının kırmızı bantları başlarıyla hareket eder. Phil’in yüzü açık kalır. Etikette ve kartta Jerome yazılır.

- Geniş ana kadrajdan yola çık. Temiz salonu, oyuncuları, masayı ve kameraya yakın nesneleri ayrı derinliklere yerleştir. Yavaş kamera hareketinde öndeki nesneler daha fazla yer değiştirsin. Örtüşmeler doğal kalsın. Açılan kapının ardındaki kişilere kesmeden yaklaş. Mekân içinde bağlantılı nesnelere yumuşak kaydırmayla geç.
- Baş, gövde ve masaya dayanan önkolları ayrı katmanlarda eklemle. Baş boyun çevresinde, gövde bel çevresinde kendi zamanlamasıyla dönsün. Ölçeği koru. Gövdeyi sıkıştırarak eğilme verme. Bakış hareketiyle başı yönlendir, omuzları hafif geciktir. Örnekte baş yaklaşık 2–6°, gövde 1–2° dönüyor. Karakterlerin tepkilerini farklı zamanla. Dirsek, bilek ve parmak temasını sabitle. Hareket ederek açılan alanları temiz arka planla doldur.
- Kart ve fiş gibi nesneleri aynı masa düzlemine perspektif projeksiyonuyla oturt. Yakın kenar genişlesin, uzak kenarlar ortak kaçış noktasına yönelsin. Deste kalınlığını, temas gölgesini ve elin nesneyi bırakma anını kontrol et.

## Görüntü ve lens odağı

- Tüm planlarda dreamy bloom kullan. Parlak alanları ve üst orta tonları ayır, dar ve geniş iki yumuşak ışık katmanını ekran karışımıyla ekle. 1080p başlangıç değerleri yaklaşık 20 ve 90 piksel bulanıklık, yüzde 48 ve 44 opaklık. Yüz ve desenleri okunur tut. Hafif vinyet ve ince, hareketli film greniyle bitir.
- Lensin odağı nazikçe bulması hissini hedefle. Açılışta öndeki nesne netken yüzleri yalnızca hafifçe yumuşat. Gözler ve mimikler her an okunabilsin. 1080p ekranda karakterler için yaklaşık 2–3 px sigma ile başla, 0,5–3,5 saniye arasında yavaşça sıfıra indir. Aynı anda temiz arka planı 3–5 px sigmaya kadar yumuşat. Her katmanı ayrı işle. Kamera büyütmesini hesaba kat. 360p için değerleri üçe böl. Dreamy bloom ile birlikte yüzler puslanıyorsa önce netlik efektini azalt.
- Açı değişiminde gerekirse kesmeden 0,47 saniye önce kademeli yumuşat, kesmeden sonra 0,8 saniyede netleştir. Kosinüs eğrisiyle 1080p için 3 px, 360p için 1 px tepe sigma kullan. Yüz katmanında zaten odak değişimi varsa aynı anda tam kadraj efekti ekleme. Kesintisiz kaydırmalarda netliği koru. İsteğe bağlı scripts/focus.py yalnızca sabit kare hızlı videolardaki kesmeleri işler ve giriş sesini korur. Ona her aşamanın doğru ses miksini ver. Örnek komut beceri klasöründen çalışır, son sayılar kesme zamanlarıdır.

```sh
python3 scripts/focus.py input.mp4 output.mp4 6.5 9
```

- İlk ön izlemede küçük kontrol kareleri kullan. Çıktının süresini ve kare sayısını doğrula. Kesme öncesi, kesme anı ve sonrasını incele. Baş çevresinde çift görüntü, kol birleşiminde çizgi, kayıp temas, zemin üzerinde kayan nesne veya siyah kadraj kenarı varsa düzelt. Hareketten emin olmak için gerektiğinde sabit kameralı kısa bir deneme al.
