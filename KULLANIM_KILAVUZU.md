# ÖZDİLEK LOJİSTİK SİMÜLASYONU v4 — KULLANIM KILAVUZU (Türkçe)

Bu doküman, projenin ne yaptığını, ekranlarda gördüğünüz her rakamın ne
anlama geldiğini ve sonuçların nasıl yorumlanacağını adım adım anlatır.

> ÖNEMLİ: Bu proje sentetik (üretilmiş) veriyle çalışır. Sayılardaki hiçbir
> değer gerçek Özdilek satış/stok/maliyet verisi değildir; "simülasyon
> varsayımı"dır. Sunumda böyle anlatılmalıdır.

## v4'te ne değişti? (Navlungo tarzı kargo motoru)

| Özellik | Açıklama |
| --- | --- |
| Desi hesabı | Ürün boyutlarından anlık hesaplanır: `(en×boy×yükseklik)/3000`, `max(desi, ağırlık)` |
| **Sepet bazlı desi** | Bir gönderideki **tüm satırların** (birim desi × adet) toplamı alınır — tek bir "en ağır ürün"ün 1 biriminden değil. 10 adetlik bir satır artık tek birim gibi fiyatlanmaz. |
| Kurallar motoru | Kategoriye **ve boyuta** uygun kargo firmaları arasından en ucuzu seçilir (`kargo_tarifeleri.json`). Firmalar `max_desi` tanımlayabilir: bu sınırı aşan gönderiler o firmadan elenir (büyük ürün standart kargodan düşer). |
| **Standart fallback ücret** | Kategori/boyut hiçbir firmaya uymazsa gönderi artık **sessizce 0 TL olmaz** — `shipping.fallback_tariff`'teki standart ücret uygulanır ve `kaynak: STANDARD_FALLBACK` olarak açıkça etiketlenir. |
| Kargo ataması | Her gönderide "MNG Kargo / desi 6 / 87.0 / 3 iş günü" gibi bilgi |
| Navlungo token | `NAVLUNGO_USERNAME/PASSWORD` env'de ise canlı token; yoksa açıkça `SIMULATION_TOKEN_...` |
| Tarifler sentetik | Fiyatlar simülasyon birimidir; `kaynak` alanı her zaman `SIMULATION_TARIFF` veya `STANDARD_FALLBACK`'tir — `REAL_TARIFF` şu an hiçbir kod yolunda üretilmez, gerçek Navlungo sözleşme fiyatı bağlandığında kullanılmak üzere ayrılmıştır. `kargo_demo.py` tutarları TL olarak da gösterir (sadece demo). |
| Maliyet bileşeni görünürlüğü | `order_results.csv` / `strategy_metrics.csv` artık her sipariş/strateji için stok riski, SLA cezası, stok taşıma ve kargo maliyeti toplamlarını ayrı kolonlarda taşır (önceden sadece canlı panoda görünüyordu). |

## v3'te ne değişti?

| Özellik | Açıklama |
| --- | --- |
| FULL/PARTIAL/NONE sınıflandırması | Her depo adet bazlı stok kontrolüyle sınıflandırılır; sipariş sonrası kalan stok ve safety stock açığı gösterilir |
| Fulfillment plan sıralaması | Tek depolu ve kombinasyon planları toplam maliyete göre sıralanır (🥇🥈🥉) — en iyi depo hard-code değildir |
| Gerçek karayolu rotası | OpenRouteService (ücretsiz, OpenStreetMap yol ağı) ile gerçek rota; varsayılan profil ücretsiz+otobansız |
| Düz çizgi yok | Haritada kuş uçuşu çizgi çizilmez; gerçek yol geometrisi yoksa uyarı gösterilir |
| Rota alternatifleri butonu | "🚗 Hızlı/Ücretli Rotaları Göster" — sağlayıcının döndürdüğü kadar alternatif |
| Neden #1? | Reason code'lar + "B vs C" karşılaştırma tablosu + karşı-gerçek metni (gerçek hesaplanan değerlerden) |
| Özel sipariş (custom order) | Bölge + ürün + miktar girip aynı pipeline'ı önizleme olarak çalıştırır (stok tüketmez) |
| .env.example | API anahtarları yalnızca ortam değişkeninden okunur |

## v2'de ne değişti?

| Özellik | Açıklama |
| --- | --- |
| Stok modeli | on_hand / reserved / safety_stock / ATP (satılabilir stok) ayrımı |
| Granüler maliyet | dispatch + mesafe + sürücü/süre + toplama + paketleme + toll + split + stok kıtlığı + SLA |
| Stok-duyarlı optimizer | Kritik stoğu korumak için bazen uzak depoyu seçebilir (scarcity cezası) |
| Karar açıklaması | "Neden bu depo?" gerekçeleri + karşı-gerçek analizi (en yakın depo seçilseydi ne olurdu) |
| Rota profilleri | FASTEST / NO_TOLL (ücretli yoldan kaçınma) karşılaştırması |
| Yönetici özeti | Toplam tasarruf, split etkisi, tasarruf dağılımı, stok fırsatı |
| Ekran sayısı | 6 sekmeden 8 sekmede çıktı |

---

## 1. PROJE BİR CÜMLEYLE NE YAPIYOR?

Bir müşteri siparişi geldiğinde, bu sipariş **hangi depo veya depolardan**
karşılanırsa en ucuza gelir? Sistemi 3 farklı mantıkla çalıştırıp
karşılaştırır:

1. **NearestAvailable (En Yakın Depo)** — Her ürünü, stoku olan en yakın
   depodan gönder. Basit ve naif yöntem. Genellikle çok sayıda ayrı gönderi
   çıkar (çünkü her ürün farklı depodan gelebilir).
2. **Greedy (Açgözlü)** — Sepetin en büyük kısmını tek depodan karşılamaya
   çalışır; kalanı için başka depo arar. Daha az parçalanma hedefler.
3. **Optimizer (Optimum Karar)** — Matematiksel çözücü (OR-Tools) ile
   maliyet hesabını gerçekten optimize eder: stok, mesafe, gönderi sayısı
   ve "split cezası"nı birlikte değerlendirir.

---

## 2. NASIL KULLANILIR?

Kullanıcı arayüzü web tabanlıdır; terminal bilgisi gerektirmez.

1. Proje klasöründeki **`dashboard.bat`** dosyasına çift tıklayın.
2. Birkaç saniye bekleyin — tarayıcınız otomatik açılır
   (açılmazsa adres çubuğuna `http://localhost:8501` yazın).
3. İlk açılış 2-3 dakika sürebilir (simülasyon hazırlanıyor yazısı çıkar).
4. Üstteki sekmelerden dilediğinizi seçin.

> Alternatif: simülasyon raporu (tablo + grafikler + haritalar) istenirse
> `baslat.bat` dosyasına çift tıklayın; çıktılar `data\outputs` klasörüne
> yazılır. Web arayüzü de aynı sonuçları daha okunabilir biçimde gösterir.

---

## 3. KARŞILAŞTIRMA TABLOSU NE ANLAMA GELİYOR?

Bu tablo web arayüzünün **"3. Analizler"** sekmesinde görünür. Aynı tabloyu
isterseniz `baslat.bat` çalıştırıldığında terminalde de görürsünüz. Tablo
şöyle başlar:

| Metric | Nearest | Greedy | Optimizer |
| --- | ---: | ---: | ---: |
| Fulfillment Rate | 0.9350 | 0.9354 | 0.9354 |
| Split Rate | 0.5344 | 0.2546 | 0.2874 |
| Avg Cost / Order | 214.60 | 186.13 | 177.57 |

Satır satır açıklaması:

| Tablodaki İsim | Türkçesi | Ne Anlama Gelir? | Yorum |
| --- | --- | --- | --- |
| Fulfillment Rate | Karşılama Oranı | Siparişlerin yüzde kaçı TAMAMEN karşılanabildi | 0.9350 = %93,50. 1'e ne kadar yakınsa o kadar iyi. Kalan %6,5 sipariş stok olmadığı için karşılanamadı (bilinçli stok eksikliği varsayımı). |
| Split Rate | Parçalanma Oranı | Siparişlerin yüzde kaçı birden fazla depodan gönderildi | 0.5344 = %53,44. **Bu projenin en önemli sayısı.** Ne kadar düşükse o kadar az parça gönderi demek. |
| Avg Warehouses / Order | Sipariş Başına Ort. Depo Sayısı | Bir sipariş ortalama kaç depodan geldi | 1,7 = birçok sipariş 2'ye yakın depodan geldi. 1'e yakın iyidir. |
| Avg Distance (km) | Ortalama Mesafe | Bir siparişin gönderileri toplam kaç km yol yaptı | Düşük = daha az yol = daha az maliyet. |
| Avg Cost / Order | Sipariş Başına Ort. Maliyet | Sabit gönderi ücreti + km ücreti + depo elleçleme + split cezası | Düşük iyidir. (Para birimi "simülasyon birimi", TL değil!) |
| Total Cost | Toplam Maliyet | 5000 siparişin tamamının toplam tahmini maliyeti | Karşılaştırmada en kritik satır. |
| Single-WH Orders | Tek Depolu Sipariş Sayısı | Kaç sipariş tek depodan karşılandı | Yüksek iyidir. |
| Unfulfilled Orders | Karşılanamayan Sipariş | Network'te hiçbir depoda stok olmadığı için karşılanamayan sipariş sayısı | Düşük iyidir. |
| Avg Split Cost | Parçalı Sipariş Maliyeti | Parçalanan (2+ depodan gönderilen) siparişlerin ortalama maliyeti | Genelde parçalı ~2 kat pahalıdır → parçalanmanın maliyetini gösterir. |
| Avg Non-split Cost | Tek Parça Maliyet | Tek depodan giden siparişlerin ortalama maliyeti | Karşılaştırma için. |

### Tablodan ne sonuç çıkarılır? (bulduğumuz örnek)
- Nearest en çok parçalıyor (%53), maliyeti en yüksek (214,6/ipariş).
- Optimizer parçalanmayı %46 azalttı, maliyeti %17 düşürdü, mesafeyi %14 kısalttı.
- Yorum cümlesi: "Siparişleri akıllıca birleştirerek hem daha az paket
  hem daha düşük maliyet elde edildi. Mesafenin de düşmesi teslimat
  hızını da olumlu etkiler."

### "Optimizer vs Nearest" bölümü
Nearest'e göre Optimizer'ın yüzde farkını gösterir:
- "Split Rate: -46.22% (better)" → %46 daha az parçalanma
- "Avg Distance: -14.41% (better)" → %14 daha az yol

---

## 4. WEB ARAYÜZÜ (dashboard) — SEKMELERİN DETAYLI ANLATIMI (v2, 8 sekme)

`dashboard.bat` çalıştırıldığında tarayıcıda açılan sayfa. Her sekme,
ekranın üstünde "bu sayfa ne anlatıyor" kutusu ve renk açıklamaları
(lejant) ile birlikte gelir.

### SEKME 1 — YÖNETİCİ ÖZETİ
- Uygulamayı açan yöneticinin ilk gördüğü ekran.
- 8 büyük sayı: analiz edilen sipariş, toplam lojistik tasarruf,
  sipariş başına tasarruf, split azalması, mesafe azalması, önlenen
  split, önlenen ek paket, karar değiştirilen sipariş.
- "Neden tasarruf edildi?" kutusu: sonucu tek paragrafta anlatır.
- "En büyük fırsat" kutusu: hangi ürünün stoku yanlış konumlanmış,
  nereye taşınmalı (ör. SKU101 → müşteri yoğun bölge).
- Tasarruf dağılımı tablosu: kaç siparişte 0-10, 10-25, ... birim
  tasarruf var. Kaynak yönetimi kararı için.

### SEKME 2 — SİPARİŞ KAYNAKLANDIRMA (EN ÖNEMLİ)
- Sipariş seç → sepet + teslimat tipi (standart/ekspres).
- **Depo Uygunluk Sınıflandırması:** her depo için FULL / PARTIAL / NONE +
  "sipariş sonrası stok" + "safety stock açığı" tablosu.
- **Fulfillment Planları:** 🥇🥈🥉 sıralı kartlar — depo(lar), gönderi sayısı,
  mesafe, süre, rota maliyeti, split, stok riski, toplam maliyet ve
  "NEDEN #1?" gerekçe maddeleri.
- **"Neden #1 de #2 değil?"** karşılaştırma tablosu + otomatik sonuç cümlesi.
- **Harita:** numaralı (#1/#2/#3) depo marker'ları; gerçek karayolu polyline'ı
  (API anahtarı varsa). Anahtar yoksa "GERÇEK ROTA VERİSİ MEVCUT DEĞİL" uyarısı
  ve hiç çizgi çizilmez.
- **🚗 Hızlı/Ücretli Rotaları Göster** onay kutusu → FASTEST alternatifleri
  (sağlayıcının döndürdüğü kadar; toll bilinmiyorsa "Bilinmiyor").
- **Özel Sipariş (Custom Order):** bölge + 3 ürün/miktar girip aynı analizi
  önizleme olarak çalıştırır — ana simülasyon stoğu asla tüketilmez (Preview);
  Execute yalnızca stok kopyası üzerinde hesaplar.
- **Optimizer özeti:** en yakın depo karşılaştırması + tasarruf.

### SEKME 3 — STOK HARİTASI
- Ürün (SKU) + miktar + teslimat bölgesi seç.
- Stok bulunan depolar tablosu: stok, mesafe, tahmini maliyet.
- **İçgörü kutusu:** "en yakın depo her zaman en ucuz depo değildir"
  gerçeğini bu sipariş için kanıtlar.
- Ürünün depo-depo stok haritası (nokta büyüklüğü = stok).

### SEKME 4 — ANALİZLER
- Türkçe KPI tablosu + otomatik yorum.
- **Karar su şelalesi (waterfall):** seçilen siparişte En Yakın Depo ile
  Optimizer'ın maliyet bileşenlerini yan yana gösterir (gönderim, mesafe,
  sürücü, toplama, toll, split, stok riski, SLA).
- Senaryo karşılaştırması (varsa).

### SEKME 5 — SPLIT ANALİZİ
- Parçalanma problemi üzerine özel rapor: En Yakın vs Optimizer split
  sayıları, önlenen split, önlenen paket/gönderim maliyeti.
- Bölge bazında parçalanma tablosu (hangi bölgede sorun yoğun).

### SEKME 6 — ROTA EKONOMİSİ
- Seçilen sipariş için en yakın 5 deponun iki rota profili karşılaştırması:
  FASTEST (ücretli yol dahil) vs NO_TOLL (ücretli yoldan kaçın).
- Her satırda km, süre, toll ve toplam rota maliyeti + veri kaynağı
  etiketi (HAVERSINE = tahmin, GOOGLE_ROUTES = gerçek yol).
- Not: Google API anahtarı yoksa toll = 0 ve süreler tahminidir.

### SEKME 7 — NE OLURDU TESTİ (sensitivity analysis)
- Kaydırıcılar: km ücreti, gönderim çıkış, parçalama cezası, paketleme,
  sürücü saatlik ücreti, stok kıtlığı ceza ağırlığı, safety stock oranı,
  stok yokluğu olasılıkları (A/B/C), sipariş sayısı.
- "Testi Çalıştır" → taban vs test karşılaştırması + otomatik yorum.
- Akademik değer: parametre değişince kararların nasıl değiştiği.

### SEKME 8 — SSS / METODOLOJİ
- **Ne görürsün:** Türkiye'nin Marmara/Ege bölgesini kapsayan harita,
  26 depo noktası.
- **Renklerin anlamı:**
  - Koyu kırmızı = **HUB** (E-ticaret ana dağıtım deposu — İnegöl,
    Osmangazi, Yalova). Geniş ürün yelpazesi, yüksek stok.
  - Mavi = **SATELLITE** (mağaza deposu). Sınırlı ama müşteriye yakın stok.
- **Noktalara tıklayınca:** depo adı, tipi, koordinatları görünür.
- **Ne işe yarar:** "Hangi depo nerede, hangi rolde?" sorusunun cevabı.
  Sunumda "ağımız 26 noktadan oluşuyor" derken bu ekranı gösterirsin.

### SEKME 2 — SİPARİŞ KAYNAKLANDIRMA (Order Sourcing) — EN ÖNEMLİ SEKME
- **Ne yaparsın:** Üstteki açılır menüden bir sipariş seçersin
  (örn. ORD00101).
- **Sol panel:** Aynı siparişin 3 algoritma tarafından nasıl karşılandığı:
  ```
  Basket: SKU173 x1, SKU009 x1, ...   ← müşterinin sepeti
  Nearest: W019 + W010 → 2 gönderi, 77 km, maliyet 175.6
  Greedy : W001 → 1 gönderi, 74 km, maliyet 127.1
  Optimizer: W001 → 1 gönderi, 74 km, maliyet 127.1
  ```
- **Sağ panel:** "Haritada gösterilecek algoritma" seçeneğiyle seçtiğin
  algoritmanın kararını haritada görürsün: yeşil = müşteri, kırmızı = seçilen
  depo, çizgi = gönderi yolu. Haritanın sol alt köşesinde renk açıklaması
  (lejant) bulunur.
- Her strateji kartının altında **"Neden bu karar?"** kutusu, o algoritmanın
  mantığını tek cümleyle açıklar.
- Sekmenin en altındaki "Bu ekran nasıl okunur?" kutusu adım adım
  yönlendirme verir.
- **Ne işe yarar:** "Optimizasyon neden kazanıyor?" sorusunun en somut
  kanıtı. Tek siparişte bile Nearest'in 2 paket gönderirken Optimizer'ın
  1 pakette birleştirdiğini görürsün. Sunumun kalbi bu ekrandır.

### SEKME 3 — ANALİZLER (Analizler)
- **Ne görürsün:** Karşılaştırma tablosunun okunabilir Türkçe hali (yüzdeler
  % olarak, her sütunun anlamı başlıkta) + tablonun altında otomatik
  yazılmış **"Sonuç ne anlatıyor?"** yorum kutusu + 6 grafik. Her grafiğin
  altında o grafiğin ne anlattığı tek cümleyle yazılıdır.
- Grafiklerde renk kodu: kırmızı = En Yakın Depo, turuncu = Açgözlü,
  yeşil = Optimizasyon.
- **Alt kısım:** Senaryo karşılaştırması tablosu (varsa).
- **Ne işe yarar:** Sunumdaki "büyük resim" slaytları buradan alınır.

### SEKME 4 — STOK ZEKÂSI (Inventory Intelligence)
- **Ürün stok haritası:** Üstten bir ürün (SKU) seçersin (örn. SKU001).
  Haritada her deponun o üründen KAÇ adet stoğu olduğu nokta büyüklüğüyle
  gösterilir. Sol alttaki lejant: büyük mavi = bol stok, küçük mavi = az
  stok, gri = yok. Altında ürünün depo-depo stok tablosu bulunur.
  → "Bu ürün ağda nerede tutuluyor?" sorusunun cevabı.
- **Parçalama yoğunluk haritası:** Bölgelere göre siparişlerin yüzde kaçının
  parçalandığını gösterir; pembe/sarı ısı alanı = yoğun parçalanma, kırmızı
  nokta = yüksek parçalanan bölge. Altında bölge tablosu ve "Bu harita ne
  söylüyor?" açıklama kutusu vardır. → "Parçalanma problemi coğrafi olarak
  nerede?" sorusunun cevabı.

### SEKME 5 — NE OLURDU TESTİ (What-If)
- **Ne yaparsın:** Kaydırıcıları değiştirip "Testi Çalıştır"a basarsın.
  Her kaydırıcının altında o ayarın anlamı Türkçe yazılıdır:
  - **Km ücreti** → gönderinin her kilometresi için eklenen maliyet
  - **Gönderi sabit ücreti** → her gönderi için mesafeden bağımsız ücret
  - **Parçalama cezası** → sipariş 2+ depodan gelirse eklenen ceza
    (yüksekse algoritma birleştirmeye önem verir)
  - **A/B/C ürünü stok yokluğu olasılığı** → çok satan/orta/az satan
    ürünlerin hiçbir depoda bulunamama olasılığı
  - **Test sipariş sayısı** → testin hızını/güvenilirliğini belirler
- **Ne çıkar:** Alt tabloda "Taban (mevcut)" vs "Test (yeni ayarlar)"
  karşılaştırması: parçalanma farkı, maliyet farkı, karşılama oranı.
  En altta otomatik **"Yorum:"** kutusu sonucu tek cümleyle özetler.
- **Ne işe yarar:** Yönetime "ya km pahalılaşırsa / ya parçalama cezası
  artarsa?" gibi soruların cevabını canlı gösterir.

### SEKME 6 — SIK SORULAN SORULAR

---

## 5. ÇIKTI DOSYALARI (data\outputs) — NE NEREDE?

| Dosya | İçerik | Hangi programla açılır |
| --- | --- | --- |
| `strategy_metrics.csv` | 3 algoritmanın tüm KPI'ları | Excel |
| `order_results.csv` | Her siparişin her algoritmadaki sonucu (depo sayısı, mesafe, maliyet, karşılandı mı) | Excel / Power BI |
| `shipment_assignments.csv` | Parça parça: hangi sipariş, hangi depodan, hangi ürün, kaç adet, kaç km | Excel / Power BI |
| `scenario_comparison.csv` | 6 senaryoda 3 algoritmanın sonuçları | Excel |
| `monte_carlo_summary.csv` | Farklı seed'lerde ortalama ve standart sapma (sonuçların ne kadar tutarlı olduğu) | Excel |
| `charts\*.png` | Grafikler | Herhangi bir görüntüleyici |
| `maps\warehouse_network.html` | Depo haritası | **Çift tıkla → tarayıcıda açılır** |
| `maps\order_ORD00002_*.html` | Örnek siparişin her algoritmadaki haritası | Çift tıkla → tarayıcı |

Power BI / Tableau kullanacaksan: `order_results.csv`, `shipment_assignments.csv`
ve `scenario_comparison.csv` yeterli — onları veri kaynağı olarak ekle.

---

## 6. SIK KULLANILAN TERİMLER — SÖZLÜK

| Terim | Türkçesi | Açıklama |
| --- | --- | --- |
| Warehouse | Depo | 26 lojistik noktası (HUB veya SATELLITE rolünde) |
| SKU | Ürün kodu | Satılan her farklı ürünün kodu (SKU001...SKU200) |
| HUB | Ana dağıtım deposu | Geniş ürün çeşidi + yüksek stok (3 adet) |
| SATELLITE | Mağaza deposu | Müşteriye yakın ama sınırlı stok (23 adet) |
| Order | Sipariş | Bir müşterinin sepeti |
| Basket | Sepet | Bir siparişteki ürün listesi |
| Shipment | Gönderi | Bir depodan müşteriye yapılan tek gönderi |
| Split / Order Split | Sipariş parçalama | Tek siparişin birden fazla depodan gelmesi |
| Split Rate | Parçalanma oranı | Kaç sipariş parçalandı (%) |
| Fulfillment | Karşılama | Siparişin tamamen karşılanması |
| Stockout | Stok yokluğu | Ürünün depoda bulunmaması |
| Stockout Probability | Stok yokluğu olasılığı | A: %5, B: %15, C: %35 (varsayım) |
| Fulfillment Rate | Karşılama oranı | Karşılanan sipariş yüzdesi |
| Cost | Maliyet | "Simülasyon birimi" cinsinden tahmini maliyet (TL DEĞİL) |
| Split Penalty | Parçalama cezası | Her ekstra gönderinin maliyete eklenen cezası (varsayım: 15) |
| Seed | Rastgelelik anahtarı | Aynı seed = aynı veri. Deneyin tekrarlanabilir olması için |
| Scenario | Senaryo | Parametrelerin değiştirildiği deney (A-F arası 6 senaryo) |
| Monte Carlo | Çoklu deneme | Farklı seed'lerle tekrar edilip ortalama/std hesabı |
| Baseline | Başlangıç/yeni sonuç | Karşılaştırmanın dayanağı (Nearest) |
| Trade-off | Takas | Bir şeyi iyileştirirken diğerinin kötüleşmesi (örn. az parça → daha çok yol) |
| Candidate warehouse | Aday depo | Müşteriye en yakın N depo (önce hepsine sorgu atılmaz) |
| Haversine | Kuş uçuşu mesafe | İki nokta arası düz çizgi mesafesi (gerçek yol değil!) |

---

## 7. SIK SORULAN SORULAR

**S: Split oranı düşük ama mesafe yüksek çıktı, sorun mu?**
Hayır, bu bir takas (trade-off). Az parça için bazen uzak depo seçilir.
"Split cezası" değeri bu dengeyi belirler. Config'den oynayabilirsin.

**S: Neden bazı siparişler karşılanamıyor (%6,5)?**
Varsayımsal stok eksikliği: A %5, B %15, C %35 olasılıkla ürünler
network'te hiçbir depoda yok. Bu bilinçli; yoksa simülasyon çok
"mükemmel" olur ve parçalama problemi oluşmaz. Stok olasılıklarını
`config\simulation.yaml` dosyasından düşürerek %100'e yaklaştırabilirsin.

**S: Gerçek Özdilek verisi nereden gelecek?**
Şu an yok — hepsi sentetik. Gerçek veri geldiğinde sadece veri yükleme
katmanı değişecek, algoritmalar aynı kalacak (README "14. Replacing
Synthetic Data" bölümü).

**S: Harita neden düz çizgi gösteriyor?**
Haversine = kuş uçuşu. Gerçek karayolu için Google API anahtarı gerekir
(`GOOGLE_MAPS_API_KEY` ortam değişkeni + `REAL_ROUTE` modu); anahtar
yoksa sistem düz çizgi ile çalışır ve bunu "HAVERSINE" etiketiyle belirtir.

**S: Dashboard yavaş açılıyor?**
Normal. İlk açılışta 5000 siparişlik simülasyonu yeniden çalıştırır
(~2-3 dk). Sonraki sekmeler hızlıdır.

**S: Projeyi başka bilgisayara taşıdım, çalışmıyor.**
`pip install -r requirements.txt` çalıştır. Proje klasörünün yolu
değiştiyse sorun olmaz (yollar otomatik bulunur).

---

## 8. SUNUMDA 3 DAKİKADA ANLATMA REÇETESİ

1. "26 depomuz var, müşteri siparişi geldiğinde hangi depodan karşılayalım?"
2. "En yakın depo mantığı (Nearest) siparişleri parçalıyor → Göster:
   ORD00002 örneği, 2 gönderi 175,6 vs 1 gönderi 127,1."
3. "Akıllı karar (Optimizer) parçalanmayı %46 azalttı, toplam maliyeti
   %17 düşürdü." → Tabloyu göster.
4. "Ne kadar güvenli? Monte Carlo: sonuçlar seed'e bağlı değil, ±%2
   oynuyor." → Dashboard Analytics.
5. "Bunların hepsi sentetik varsayım; gerçek veri geldiğinde aynı motor
   aynen çalışır." → Kapanış.