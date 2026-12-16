# Saatten sahneye geçiş

[Onaylı örnek, yalnız efekt sesli](saat-gecisi.mp4) · [Zamanlama fonksiyonu](../scripts/clock-reveal.cjs)

Phil Ivey ikinci bölümünde 18,90–20,90 saniye. Örnek klipte saat 0,40 saniyede belirir. Aşağıdaki süreler saatin ilk karesinden itibaren saniye cinsindendir.

- 0,00–0,59 arasında analog saat hafifçe büyür. Kırmızı yelkovan öğle vakti için 12'ye gelir. Zamanı yeni hikâyeye uyarla.
- 0,50–1,22 arasında arka duvar yukarıdan alçalır ve görünür olur. Saat 0,57–1,29 arasında en önde aşağı kayarak kadrajı terk eder. Aynı anda odanın iki yanındaki eşyalar karşı yönlerden girer.
- 0,68–1,34 arasında masa yükselir. 0,76–1,53 arasında merkezdeki kişi masanın arkasından belirir. Diğer kişiler soldan ve sağdan 0,96 ve 1,05 saniyede yola çıkar. Karakterin başı, gövdesi, elleri ve varsa göz bandı aynı ana katmanla taşınır.
- 1,10–1,81 arasında ön plandaki nesneler 0,07 saniye arayla aşağıdan gelir. Kamera tüm yerleşim sırasında %110,2'den %104'e yavaşça çekilir. Sonraki planda aynı kadraj ve hızdan devam et.
- Boş oda katmanında kişi ve nesnelerin eski gölgelerini temizle. Katmanların birleştiği karelerde çift silüet, kesik el, havada kalan nesne ve kenar boşluğu ara. Saat aşağı inerken arkası zaten dolmaya başlamalı. Araya sert kesme, renkli whip veya tam kadraj bulanıklığı koyma.
- Kısa tikleri ibreye bağla. 0,50 / 0,80 / 1,00 / 1,13 saniyede hafif hava sesleri, 1,31 / 1,52 / 1,71 saniyede kağıt hareketleri ve 1,35 saniyede yumuşak bas vuruşu kullan. Sesi yeni süreyle orantılı hizala.

Yardımcı fonksiyon her katmanın son konumuna eklenecek ekran oranlarını verir. dx değerini kadraj genişliğiyle, dy değerini yüksekliğiyle çarp. Yeni nesnelerin boyutuna göre başlangıçta kadraj dışında kalacakları mesafeyi ayarla. Saati kameradan bağımsız çiz.
