// Yıldırım Kent Envanteri — arayüz (2026-11-30)
// Veri: /api/noktalar (hafif: id/konum/sınıf/tür/mahalle) + tıklanınca /api/kayit (popup ayrıntısı).
// Tek envanter katmanı: kovalar KARE (tek renk), işletmeler DAİRE (renk = tür). Düşük güven = soluk + kesik kenar.
// Çok kayıtta (> KUME_ESIK) Supercluster ile istemci tarafı kümeleme; 1355 kayıtta bugünkü gibi tek tek çizilir.
"use strict";

const KUME_ESIK = 3000;
const AZ_HAREKET = window.matchMedia("(prefers-reduced-motion: reduce)").matches;
const MOBIL = window.matchMedia("(max-width: 760px)");

const ISLETME_TUR = {
  market: ["Market / bakkal", "#16a34a"], firin_pastane: ["Fırın / pastane", "#ca8a04"],
  kasap: ["Kasap / şarküteri", "#b91c1c"], manav: ["Manav / kuruyemiş", "#65a30d"],
  yeme_icme: ["Kafe / restoran", "#ea580c"], kuafor_guzellik: ["Kuaför / güzellik", "#db2777"],
  eczane: ["Eczane", "#dc2626"], saglik: ["Sağlık", "#0891b2"], giyim: ["Giyim / aksesuar", "#9333ea"],
  ayakkabi_canta: ["Ayakkabı / çanta", "#7c3aed"], telefon_elektronik: ["Telefon / elektronik", "#2563eb"],
  mobilya_ev: ["Mobilya / ev", "#a16207"], zuccaciye: ["Züccaciye / mutfak-sofra", "#b45309"],
  hirdavat_yapi: ["Hırdavat / yapı", "#57534e"], oto_servis: ["Oto / servis", "#1e3a8a"],
  akaryakit: ["Akaryakıt istasyonu", "#be123c"], kuyumcu: ["Kuyumcu", "#d4a017"], emlak: ["Emlak", "#0d9488"],
  banka_finans: ["Banka / finans", "#065f46"], tasarruf_finansman: ["Tasarruf finansman (banka değil)", "#3f6212"],
  egitim_kurs: ["Eğitim / kurs", "#4f46e5"], ofis_hizmet: ["Ofis / hizmet", "#64748b"],
  kirtasiye_kitap: ["Kırtasiye / fotokopi / kitap", "#0ea5e9"], dugun_eglence: ["Düğün salonu / eğlence", "#c026d3"],
  kahvehane: ["Kahvehane / kıraathane", "#7c2d12"], cicek_bahce: ["Çiçek / fidan / bahçe", "#15803d"],
  sanayi_imalat: ["Sanayi / imalat / atölye", "#475569"], otel_konaklama: ["Otel / konaklama", "#0369a1"],
  spor_fitness: ["Spor salonu / fitness", "#e11d48"], toptan_gross: ["Toptan / gross / depo", "#92400e"],
  evcil_hayvan: ["Pet shop / veteriner", "#a855f7"], kamu: ["Kamu kurumu", "#1d4ed8"],
  diger_dukkan: ["Diğer dükkân", "#94a3b8"], belirsiz: ["Türü belirsiz", "#cbd5e1"], bilinmiyor: ["Türü bilinmiyor", "#cbd5e1"],
};
const KOVA_RENK = "#0e7490";
const YOL_RENK = { iyi: "#16a34a", orta: "#d97706", kotu: "#dc2626" };
const HASAR_TUR = { cukur: "Çukur", timsah_sirti: "Timsah sırtı", boyuna_catlak: "Boyuna çatlak",
  enine_catlak: "Enine çatlak", rogar_hasari: "Rögar hasarı", yama_hasari: "Yama hasarı" };
const BICIM_ALAN = { "metal konteyner": "kova_metal_konteyner", "tekerlekli plastik kova": "kova_tekerlekli_plastik",
  "direk kovası": "kova_direk_kovasi", "giyim kumbarası": "kova_kumbara", "çan cam kumbarası": "kova_kumbara",
  "geri dönüşüm kumbarası": "kova_kumbara" };

// ─── yardımcılar ───
const $ = id => document.getElementById(id);
const sayi = n => (n ?? 0).toLocaleString("tr-TR", { maximumFractionDigits: 1 });
const kacis = s => String(s ?? "").replace(/[&<>"']/g, c => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c]));
// bağlantı/görsel adresi yalnız https:// ya da bu sunucunun kare yolu olabilir (javascript:, data: vb. engellenir)
const guvenliUrl = u => (typeof u === "string" && (/^https:\/\/[^\s"'<>]+$/i.test(u) || /^\/canli_kare\/[A-Za-z0-9_-]+\/[A-Za-z0-9._-]+(\?w=\d+)?$/.test(u))) ? u : null;
const TR = { "ç": "c", "ğ": "g", "ı": "i", "i̇": "i", "ö": "o", "ş": "s", "ü": "u", "â": "a", "î": "i", "û": "u" };
const norm = s => String(s ?? "").toLocaleLowerCase("tr").replace(/i̇|[çğıöşüâîû]/g, c => TR[c]).replace(/\s+/g, " ").trim();
const tarihYaz = t => { if (!t) return "—"; const d = new Date(t); return isNaN(d) ? String(t) : d.toLocaleString("tr-TR", { dateStyle: "medium", timeStyle: "short" }); };
const gunYaz = t => { if (!t) return "—"; const d = new Date(t); return isNaN(d) ? String(t) : d.toLocaleDateString("tr-TR", { dateStyle: "medium" }); };

class VeriHatasi extends Error { constructor(m, kod) { super(m); this.kod = kod; } }
async function al(url) {
  let r;
  try { r = await fetch(url); } catch { throw new VeriHatasi("Sunucuya ulaşılamadı (web_app.py çalışıyor mu?).", 0); }
  let veri = null;
  try { veri = await r.json(); } catch { /* boş gövde */ }
  if (!r.ok) throw new VeriHatasi((veri && typeof veri.detail === "string" && veri.detail) || `Veri alınamadı (${r.status}).`, r.status);
  return veri;
}

// ─── durum bandı: eski veri (sarı, role=status) / hata (kırmızı, role=alert) ───
const durum = { envanter: null, envanterHata: null, yolHata: null };
function durumYaz() {
  const el = $("durum");
  const m = durum.envanter;
  if (durum.envanterHata) {
    el.className = "durum hata"; el.setAttribute("role", "alert");
    el.innerHTML = `<span><b>Envanter gösterilemiyor.</b> ${kacis(durum.envanterHata)}</span><button type="button" id="yeniden">Yeniden dene</button>`;
  } else if (m && m.eski) {
    el.className = "durum eski"; el.setAttribute("role", "status");
    el.innerHTML = `<span><b>Eski veri</b> — ${kacis(m.neden || "Canlı kaynak kapalı")}. Gösterilen envanter
      <b>${kacis(tarihYaz(m.tarih))}</b> tarihli kayıtlı kopyadır (${sayi(m.kayit)} kayıt; son elle düzeltmeler eksik olabilir).
      ${durum.yolHata ? "Yol durumu katmanı şu an gösterilemiyor. " : ""}${kacis(m.ipucu || "")}</span>
      <button type="button" id="yeniden">Yeniden dene</button>`;
  } else if (durum.yolHata) {
    el.className = "durum eski"; el.setAttribute("role", "status");
    el.innerHTML = `<span><b>Yol durumu gösterilemiyor:</b> ${kacis(durum.yolHata)}</span><button type="button" id="yeniden">Yeniden dene</button>`;
  } else { el.hidden = true; el.innerHTML = ""; return; }
  el.hidden = false;
  $("yeniden").addEventListener("click", () => location.reload());
}

// ─── harita ───
const harita = L.map("harita", { preferCanvas: true, zoomAnimation: !AZ_HAREKET, fadeAnimation: !AZ_HAREKET,
  markerZoomAnimation: !AZ_HAREKET }).setView([40.19, 29.11], 13);
const ATTR = '© <a href="https://openfreemap.org" target="_blank" rel="noopener">OpenFreeMap</a> © OpenStreetMap · fotoğraflar © Mapillary';
if (L.maplibreGL && window.maplibregl) {
  L.maplibreGL({ style: "https://tiles.openfreemap.org/styles/liberty", attribution: ATTR, maxZoom: 20 }).addTo(harita);
} else {
  L.tileLayer("https://tile.openstreetmap.org/{z}/{x}/{y}.png",
    { maxZoom: 20, maxNativeZoom: 19, attribution: "© OpenStreetMap · fotoğraflar © Mapillary" }).addTo(harita);
}
const kat = { mahalle: L.layerGroup().addTo(harita), yol: L.layerGroup().addTo(harita), envanter: L.layerGroup().addTo(harita) };
const gorunum = (b, o) => harita.fitBounds(b, { ...o, animate: !AZ_HAREKET });

// kare işaret (kovalar): Leaflet canvas çiziminde daire yerine kare
L.Canvas.include({
  _kareCiz(layer) {
    if (!this._drawing || layer._empty()) return;
    const p = layer._point, ctx = this._ctx, r = Math.max(Math.round(layer._radius), 1);
    ctx.beginPath(); ctx.rect(p.x - r, p.y - r, 2 * r, 2 * r);
    this._fillStroke(ctx, layer);
  },
});
const KareIsaret = L.CircleMarker.extend({
  _updatePath() { if (this._renderer._kareCiz) this._renderer._kareCiz(this); else L.CircleMarker.prototype._updatePath.call(this); },
});

// ─── popup ───
function baglarHtml(mly, gm) {
  const m = guvenliUrl(mly), g = guvenliUrl(gm);
  return `<div class="baglar">${m ? `<a class="bag mly" href="${kacis(m)}" target="_blank" rel="noopener noreferrer">Mapillary fotoğrafı</a>`
    : `<span class="bag yok">Mapillary fotoğrafı yok</span>`}${g ? `<a class="bag gm" href="${kacis(g)}" target="_blank" rel="noopener noreferrer">Google Haritalar'da aç</a>`
    : `<span class="bag yok">Google bağlantısı yok</span>`}</div>`;
}
function guvenHtml(g) {
  if (!g) return "";
  const d = { "Yüksek": 3, "Orta": 2, "Düşük": 1 }[g] || 0;
  return `<span class="guven g${d}" title="Doğrulama güveni"><i></i><i></i><i></i> Güven: <b>${kacis(g)}</b></span>`;
}
function fotoHtml(p, alt) {
  const tam = guvenliUrl(p.kare_url), kucuk = guvenliUrl(p.onizleme_url) || tam;
  if (!tam) return `<div class="foto yok">Fotoğraf yok</div>`;
  return `<a class="foto" href="${kacis(tam)}" target="_blank" rel="noopener" title="Fotoğrafı tam boy aç">` +
    `<img src="${kacis(kucuk)}" data-tam="${kacis(tam)}" width="284" height="170" decoding="async" alt="${kacis(alt)}"></a>`;
}
function envanterPopup(p) {
  const kova = p.sinif === "kova", ayrinti = [];
  let baslik, rozet, alt;
  if (kova) {
    baslik = "Çöp kovası";
    rozet = `<span class="rozet"><span class="isaret kare" aria-hidden="true"></span>${kacis(p.kova_bicim || "biçim bilinmiyor")}</span>`;
    alt = `${p.kova_bicim || "Çöp kovası"}, ${p.mahalle || "Yıldırım"} — Mapillary karesi`;
  } else {
    const t = ISLETME_TUR[p.tur];
    baslik = p.ad || "(adı okunamadı)";
    rozet = `<span class="rozet"><span class="isaret daire" style="background:${t ? t[1] : "#94a3b8"}" aria-hidden="true"></span>${kacis(p.tur_ad || (t && t[0]) || "Türü belirsiz")}</span>`;
    alt = `${p.ad || "İşletme"} tabelası, ${p.mahalle || "Yıldırım"} — Mapillary karesi`;
    if (p.tur_kaynak) ayrinti.push(`<span class="k">Tür kaynağı: ${kacis(p.tur_kaynak)}</span>`);
    if (p.guven === "Düşük" && p.guven_neden) ayrinti.push(`<span class="k">Düşük güven nedeni: ${kacis(p.guven_neden)}</span>`);
    if (p.kanit_kirp) ayrinti.push(`<span class="k">Kanıt görüntüsü düzeltildi${p.kanit_durum === "kismi" ? " (kısmi: tabela tam okunmuyor)" : ""}</span>`);
    if (p.guven === "Orta") ayrinti.push(`<b>Orta güven: doğrulanmamış, inceleme için.</b> Bu bandın doğruluğu ölçülmedi; ad ve tür çoğunlukla düşük güvenli.`);
    if (p.alan_m2) ayrinti.push(`${sayi(p.en_m)} × ${sayi(p.boy_m)} m = <b>${sayi(p.alan_m2)} m²</b>${p.olcum_guven ? ` (güven: ${kacis(p.olcum_guven)})` : ""}`);
  }
  if (kova && p.guven === "Orta") ayrinti.push(`<b>Orta güven: doğrulanmamış, inceleme için.</b> Küçük örnekte Orta kovaların yaklaşık yarısı gerçek kova çıktı (20'de 10, tek etiketçi).`);
  if (p.envanter) ayrinti.push(p.envanter === "eslesti" ? "Envanterde zaten var" : "<b>Yeni bulundu</b> (envanterde yok)");
  if (p.gozlem) ayrinti.push(`${sayi(p.gozlem)} karede görüldü`);
  return `<div class="popup">${baglarHtml(p.mapillary_url, p.google_url)}${fotoHtml(p, alt)}
    <h3>${kacis(baslik)}</h3><div class="rozetler">${rozet}${guvenHtml(p.guven)}</div>
    <div class="k">${kacis(p.tam_adres || "adres bulunamadı")}</div><div class="ayrinti">${ayrinti.join("<br>")}</div></div>`;
}
// küçük resim (WebP) açılmazsa tam boy JPEG'e düş (satır içi onerror CSP'de yasak -> dinleyici)
harita.on("popupopen", e => {
  const img = e.popup.getElement()?.querySelector("img[data-tam]");
  if (img) img.addEventListener("error", () => { if (img.src !== new URL(img.dataset.tam, location.href).href) img.src = img.dataset.tam; }, { once: true });
});
const ayrintiOnbellek = new Map();
async function noktaAc(id, latlng) {
  const pop = L.popup({ maxWidth: 312, autoPanPadding: [20, 20] }).setLatLng(latlng)
    .setContent(`<div class="popup" role="status">Yükleniyor…</div>`).openOn(harita);
  try {
    const anahtar = `${secili.ad}/${id}`;
    let p = ayrintiOnbellek.get(anahtar);
    if (!p) { p = await al(`/api/kayit/${encodeURIComponent(secili.ad)}/${encodeURIComponent(id)}`); ayrintiOnbellek.set(anahtar, p); }
    pop.setContent(envanterPopup(p));
    harita.fire("popupopen", { popup: pop });
  } catch (h) {
    pop.setContent(`<div class="popup" role="alert">${kacis(h.message)}</div>`);
  }
}

// ─── envanter verisi ───
const secili = { ad: null, satir: [], meta: null };     // satir: {id, kova, lon, lat, tur, etiket, mahalle, dusuk, orta, ad, ara}
async function envanterGetir(ad) {
  durum.envanterHata = null;
  try {
    const v = await al(`/api/noktalar/${encodeURIComponent(ad)}`);
    const i = Object.fromEntries(v.alanlar.map((a, n) => [a, n]));
    secili.satir = v.satirlar.map(s => ({ id: s[i.id], kova: s[i.sinif] === "k", lon: s[i.lon], lat: s[i.lat], tur: s[i.tur],
      etiket: s[i.etiket], mahalle: s[i.mahalle], dusuk: s[i.dusuk] === 1, orta: s[i.orta] === 1, ad: s[i.ad],
      ara: norm(`${s[i.ad]} ${s[i.etiket]} ${s[i.mahalle]}`) }));
    secili.meta = v.meta; durum.envanter = v.meta;
    secili.ortaN = secili.satir.filter(r => r.orta).length;
  } catch (h) {
    secili.satir = []; secili.ortaN = 0; secili.meta = null; durum.envanter = null; durum.envanterHata = h.message;
  }
  secili.ad = ad; ayrintiOnbellek.clear(); ilkSigdir = true;
  durumYaz();
}

// ─── süzgeç + çizim ───
const ara = $("ara"), mahalleSec = $("mahalle"), canliSec = $("canli-sec"), bicimSec = $("kova-bicim"), turSec = $("canli-tur");
let ilkSigdir = true, kume = null, sayac = { kova: 0, isletme: 0 };
function suz() {
  const mah = mahalleSec.value, q = norm(ara.value);
  const ortaAcik = $("c-orta").checked && !$("c-orta").disabled;     // Orta güven: varsayılan KAPALI (yalnız inceleme için)
  return secili.satir.filter(r => (ortaAcik || !r.orta) && (!mah || r.mahalle === mah) && (!q || r.ara.includes(q)));   // mahalle: TAM eşleşme
}
function seciciDoldur(sel, sayim, ilk, ad) {
  const eski = sel.value, top = Object.values(sayim).reduce((a, b) => a + b, 0);
  sel.innerHTML = `<option value="">${ilk} (${sayi(top)})</option>` + Object.entries(sayim).sort((a, b) => b[1] - a[1])
    .map(([k, n]) => `<option value="${kacis(k)}">${kacis(ad(k))} (${sayi(n)})</option>`).join("");
  sel.value = eski in sayim || eski === "" ? eski : "";
}
function isaretRenk(r) { return r.kova ? KOVA_RENK : (ISLETME_TUR[r.tur]?.[1] ?? "#94a3b8"); }
function isaret(r) {
  const renk = isaretRenk(r), o = r.orta        // Orta güven: BOŞ İÇLİ, renkli kenar, kesiksiz (Düşük: soluk + kesik)
    ? { radius: r.kova ? 6 : 5.5, color: renk, weight: 2, dashArray: null, opacity: 1, fillColor: "#fff", fillOpacity: .9 }
    : { radius: r.kova ? 6 : 5.5, color: r.dusuk ? renk : "#fff", weight: r.dusuk ? 2 : 1,
        dashArray: r.dusuk ? "2 2" : null, opacity: 1, fillColor: renk, fillOpacity: r.dusuk ? .3 : .95 };
  const m = r.kova ? new KareIsaret([r.lat, r.lon], o) : L.circleMarker([r.lat, r.lon], o);
  return m.on("click", e => noktaAc(r.id, e.latlng));
}
function ortaKutuGuncelle() {
  const k = $("c-orta"), n = secili.ortaN || 0;
  k.disabled = n === 0; if (n === 0) k.checked = false;
  $("orta-say").textContent = n ? `(${sayi(n)})` : "(bu çalışmada yok)";
}
function envanterCiz() {
  kat.envanter.clearLayers();
  ortaKutuGuncelle();
  const kovaAcik = $("c-kova").checked, isAcik = $("c-isletme").checked;
  const temel = suz();
  const kovalar = temel.filter(r => r.kova), isler = temel.filter(r => !r.kova);
  const say = (l, f) => l.reduce((m, r) => (m[f(r)] = (m[f(r)] || 0) + 1, m), {});
  seciciDoldur(bicimSec, say(kovalar, r => r.tur || "belirsiz"), "Tüm biçimler", k => k);
  const turSay = say(isler, r => r.tur || "belirsiz");
  const turAd = k => ISLETME_TUR[k]?.[0] ?? (isler.find(r => r.tur === k)?.etiket || k);
  seciciDoldur(turSec, turSay, "Tüm türler", turAd);
  $("tur-lejant").innerHTML = Object.entries(turSay).sort((a, b) => b[1] - a[1]).map(([k, n]) =>
    `<li><span class="isaret daire" style="background:${ISLETME_TUR[k]?.[1] ?? "#94a3b8"}" aria-hidden="true"></span>${kacis(turAd(k))}<span class="n">${sayi(n)}</span></li>`).join("");
  const goster = [
    ...(kovaAcik ? kovalar.filter(r => !bicimSec.value || (r.tur || "belirsiz") === bicimSec.value) : []),
    ...(isAcik ? isler.filter(r => !turSec.value || (r.tur || "belirsiz") === turSec.value) : []),
  ];
  sayac = { kova: kovaAcik ? goster.filter(r => r.kova).length : null, isletme: isAcik ? goster.filter(r => !r.kova).length : null };
  if (goster.length > KUME_ESIK && window.Supercluster) {
    kume = new Supercluster({ radius: 60, maxZoom: 17 }).load(goster.map(r => ({ type: "Feature", r,
      geometry: { type: "Point", coordinates: [r.lon, r.lat] }, properties: {} })));
    kumeCiz();
  } else {
    kume = null;
    for (const r of goster) isaret(r).addTo(kat.envanter);
  }
  if (goster.length && ilkSigdir && !mahalleSec.value) {
    gorunum(L.latLngBounds(goster.map(r => [r.lat, r.lon])), { padding: [30, 30], maxZoom: 18 }); ilkSigdir = false;
  }
  sonucYaz();
}
const kumeIkon = new Map();
function kumeCiz() {
  if (!kume) return;
  kat.envanter.clearLayers();
  const b = harita.getBounds().pad(0.2);
  for (const f of kume.getClusters([b.getWest(), b.getSouth(), b.getEast(), b.getNorth()], Math.round(harita.getZoom()))) {
    const [lon, lat] = f.geometry.coordinates;
    if (!f.properties.cluster) { isaret(f.r).addTo(kat.envanter); continue; }
    const n = f.properties.point_count, boy = n < 100 ? 30 : n < 1000 ? 38 : 46;
    if (!kumeIkon.has(boy + ":" + n)) kumeIkon.set(boy + ":" + n, L.divIcon({ className: "", iconSize: [boy, boy],
      html: `<div class="kume" style="width:${boy}px;height:${boy}px">${f.properties.point_count_abbreviated}</div>` }));
    L.marker([lat, lon], { icon: kumeIkon.get(boy + ":" + n), keyboard: true, title: `${n} kayıt — yakınlaştır` })
      .on("click", () => harita.setView([lat, lon], Math.min(kume.getClusterExpansionZoom(f.properties.cluster_id), 19), { animate: !AZ_HAREKET }))
      .addTo(kat.envanter);
  }
}
harita.on("moveend", () => { if (kume) kumeCiz(); });

// ─── yol (bir kez indirilir; mahalle değişince bellekten yeniden çizilir) ───
const yolVeri = { parca: [], hasar: [] };
async function yolGetir() {
  durum.yolHata = null;
  try {
    const [p, h] = await Promise.all([al("/api/yol"), al("/api/yol_hasar")]);
    yolVeri.parca = p.features; yolVeri.hasar = h.features;
  } catch (e) { durum.yolHata = e.message; }
}
function yolCiz() {
  kat.yol.clearLayers();
  if (!$("k-yol").checked) return;
  const m = mahalleSec.value;
  L.geoJSON({ type: "FeatureCollection", features: yolVeri.parca.filter(f => !m || f.properties.mahalle === m) }, {
    style: f => ({ color: YOL_RENK[f.properties.durum] || "#64748b", weight: 5, opacity: .85 }),
    onEachFeature: (f, l) => {
      const p = f.properties;
      l.bindPopup(() => `<div class="popup">${baglarHtml(p.mapillary, p.google_maps)}
        <h3>${kacis(p.sokak || "Adsız yol")}</h3><div class="rozetler"><span class="rozet"><span class="cizgi ${kacis(p.durum)}" aria-hidden="true"></span>${kacis(p.durum)}</span></div>
        <div class="k">${kacis(p.adres || p.mahalle)}</div>
        <div class="k">${sayi(p.incelenen_m)} m incelendi · puan ${kacis(p.puan)}</div>
        <div class="ayrinti">çukur ${sayi(p.cukur)} · timsah sırtı ${sayi(p.timsah_sirti)} · boyuna ${sayi(p.boyuna_catlak)} · enine ${sayi(p.enine_catlak)}</div></div>`,
      { maxWidth: 312 });
    },
  }).addTo(kat.yol);
  for (const f of yolVeri.hasar.filter(f => !m || f.properties.mahalle === m)) {
    const p = f.properties, [lon, lat] = f.geometry.coordinates, dusuk = p.guven === "dusuk";
    L.circleMarker([lat, lon], { radius: 4.5, color: "#7f1d1d", weight: dusuk ? 1 : 2, dashArray: dusuk ? "2 2" : null,
      fillColor: YOL_RENK.kotu, fillOpacity: dusuk ? .3 : .9 })
      .bindPopup(() => `<div class="popup">${baglarHtml(p.mapillary, p.google_maps)}<h3>${kacis(HASAR_TUR[p.tur] || p.tur)}</h3>
        <div class="rozetler">${guvenHtml(dusuk ? "Düşük" : "Yüksek")}</div>
        <div class="k">${kacis(p.adres || "")}</div>
        <div class="ayrinti">${p.kontrol ? kacis(String(p.kontrol).replace("_", " ")) + " · " : ""}fotoğraf ${kacis(p.foto_tarih || "")}</div></div>`,
      { maxWidth: 312 }).addTo(kat.yol);
  }
}

// ─── mahalleler ───
const mahalleSinir = {};
async function mahalleleriYukle() {
  try {
    const v = await al("/api/mahalleler");
    L.geoJSON(v, { style: { color: "#334155", weight: 1, fill: false, dashArray: "4 3" }, interactive: true,
      onEachFeature: (f, l) => { mahalleSinir[f.properties.mahalle] = l.getBounds(); l.bindTooltip(kacis(f.properties.mahalle), { sticky: true }); },
    }).addTo(kat.mahalle);
  } catch { /* sınır yoksa harita yine çalışır */ }
}

// ─── özet, mahalle tablosu, göstergeler ───
const SUTUN = [["mahalle", "Mahalle"], ["kapsama_yuzde", "Kapsama %"], ["cop_kovasi", "Kova"],
  ["kova_metal_konteyner", "Metal kont."], ["kova_tekerlekli_plastik", "Tekerlekli"], ["kova_direk_kovasi", "Direk"],
  ["kova_kumbara", "Kumbara"], ["isletme", "İşletme"], ["yol_km", "Yol km"], ["yol_hasar", "Yol hasarı"]];
let ozet = null, mahSatir = [], sirala = ["cop_kovasi", -1];
async function ozetYukle(ad) {
  try { ozet = await al(`/api/ozet?ad=${encodeURIComponent(ad)}`); } catch { ozet = null; }
  const adlar = (ozet?.mahalleler || []).map(m => m.mahalle);
  const eski = mahalleSec.value;
  mahalleSec.innerHTML = `<option value="">Tüm mahalleler</option>` + adlar.map(a => `<option value="${kacis(a)}">${kacis(a)}</option>`).join("");
  if (adlar.includes(eski)) mahalleSec.value = eski;
  kaynakYaz();
}
function mahalleOzetle() {
  const satir = new Map((ozet?.mahalleler || []).map(m => [m.mahalle, { mahalle: m.mahalle, kapsama_yuzde: m.kapsama_yuzde,
    yol_km: m.yol_km, yol_hasar: m.yol_hasar, cop_kovasi: 0, kova_metal_konteyner: 0, kova_tekerlekli_plastik: 0,
    kova_direk_kovasi: 0, kova_kumbara: 0, isletme: 0 }]));
  for (const r of secili.satir) {
    const ad = r.mahalle || "(mahalle yok)";
    if (!satir.has(ad)) satir.set(ad, { mahalle: ad, kapsama_yuzde: null, yol_km: 0, yol_hasar: 0, cop_kovasi: 0,
      kova_metal_konteyner: 0, kova_tekerlekli_plastik: 0, kova_direk_kovasi: 0, kova_kumbara: 0, isletme: 0 });
    const m = satir.get(ad);
    if (r.kova) { m.cop_kovasi++; const a = BICIM_ALAN[r.tur]; if (a) m[a]++; } else m.isletme++;
  }
  mahSatir = [...satir.values()];
  tabloYaz(); kpiYaz();
}
function tabloYaz() {
  const t = $("tablo"), [k, yon] = sirala;
  t.tHead.innerHTML = "<tr>" + SUTUN.map(([s, ad]) => `<th scope="col"${sirala[0] === s ? ` aria-sort="${yon < 0 ? "descending" : "ascending"}"` : ""}>` +
    `<button type="button" data-k="${s}">${ad}${sirala[0] === s ? (yon < 0 ? " ↓" : " ↑") : ""}</button></th>`).join("") + "</tr>";
  const satirlar = [...mahSatir].sort((a, b) => typeof a[k] === "string" ? yon * a[k].localeCompare(b[k], "tr") : yon * ((a[k] ?? -1) - (b[k] ?? -1)));
  const sec = mahalleSec.value;
  t.tBodies[0].innerHTML = satirlar.map(m => `<tr tabindex="0" data-m="${kacis(m.mahalle)}" aria-selected="${m.mahalle === sec}">` +
    SUTUN.map(([s]) => { const v = m[s];
      return s === "mahalle" ? `<th scope="row">${kacis(v)}</th>`
        : `<td class="${!v ? "az" : ""}">${v == null ? "—" : sayi(v)}</td>`; }).join("") + "</tr>").join("");
}
function satirSec(tr) {
  const m = tr.dataset.m;
  mahalleSec.value = [...mahalleSec.options].some(o => o.value === m) ? m : "";
  mahalleSec.dispatchEvent(new Event("change"));
  if (MOBIL.matches) cekmece(null);
}
$("tablo").addEventListener("click", e => {
  const b = e.target.closest("th button[data-k]");
  if (b) { const k = b.dataset.k; sirala = [k, sirala[0] === k ? -sirala[1] : (k === "mahalle" ? 1 : -1)]; tabloYaz();
           $("tablo").querySelector(`th button[data-k="${k}"]`).focus(); return; }
  const tr = e.target.closest("tbody tr[data-m]");
  if (tr) satirSec(tr);
});
$("tablo").addEventListener("keydown", e => {
  const tr = e.target.closest("tbody tr[data-m]");
  if (!tr || e.target !== tr) return;
  if (e.key === "Enter" || e.key === " ") { e.preventDefault(); satirSec(tr); }
  else if (e.key === "ArrowDown" || e.key === "ArrowUp") { e.preventDefault(); (e.key === "ArrowDown" ? tr.nextElementSibling : tr.previousElementSibling)?.focus(); }
});
function kpiYaz() {
  const top = { kova: secili.satir.filter(r => r.kova).length, isletme: secili.satir.filter(r => !r.kova).length,
                metal: secili.satir.filter(r => r.kova && r.tur === "metal konteyner").length };
  const kap = ozet?.toplam?.kapsama_yuzde;
  $("kpiler").innerHTML = [[top.kova, "çöp kovası"], [top.isletme, "işletme"],
    [kap == null ? "—" : `%${sayi(kap)}`, "sokak kapsaması"]]
    .map(([v, ad]) => `<div class="kpi ana"><b>${typeof v === "number" ? sayi(v) : v}</b><span>${ad}</span></div>`).join("");
  const ikincil = [[top.metal, "metal konteyner"], [ozet?.yol?.incelenen_km, "km yol incelendi"], [ozet?.yol?.hasar, "yol hasarı"]]
    .map(([v, ad]) => `<div class="kpi"><b>${v == null ? "—" : sayi(v)}</b><span>${ad}</span></div>`).join("");
  $("kpi-ikincil").innerHTML = ikincil; $("kpi-ikincil-mobil").innerHTML = ikincil;
}
function kaynakYaz() {
  const k = ozet?.kaynak?.kapsama, m = durum.envanter;
  const parca = [];
  if (m) parca.push(`<b>Envanter:</b> ${m.kaynak === "postgis" ? "PostGIS (canlı)" : "kayıtlı kopya"}, ${kacis(tarihYaz(m.tarih))}`);
  if (k) parca.push(`<b>Kapsama:</b> ${kacis(k.yontem)}; ${sayi(k.dizi)} dizi, ${sayi(k.kare)} kare, son tarama ${kacis(gunYaz(k.son_tarama))}` +
    `${k.goruntu_tarihi ? `; görüntü tarihi ${kacis(k.goruntu_tarihi)}` : ""} (hesaplandı ${kacis(tarihYaz(k.hesaplandi))})`);
  else parca.push("<b>Kapsama:</b> hesaplanamadı (OSM önbelleği yok)");
  if (/_otomatik$/.test(secili.ad || "")) parca.push("<b>Otomatik çalışma:</b> hiçbir kayıt insan onaylı değil; 'Yüksek' model güvenidir.");
  parca.push("Sayılar yalnız taranan sokakları kapsar; mahalle tablosundaki kapsama sütununa bakın.");
  $("kaynak-not").innerHTML = parca.join("<br>");
}
function sonucYaz() {
  const p = [];
  if (sayac.kova != null) p.push(`<b>${sayi(sayac.kova)}</b> çöp kovası`);
  if (sayac.isletme != null) p.push(`<b>${sayi(sayac.isletme)}</b> işletme`);
  $("sonuc").innerHTML = (p.join(" · ") || "Katman seçin") + (mahalleSec.value ? ` — ${kacis(mahalleSec.value)}` : "") +
    (kume ? ` <span class="k">(kümelendi)</span>` : "");
}

// ─── olaylar ───
let bekle;
ara.addEventListener("input", () => { clearTimeout(bekle); bekle = setTimeout(envanterCiz, 300); });   // yalnız yeniden çizim, indirme yok
mahalleSec.addEventListener("change", () => {
  const b = mahalleSinir[mahalleSec.value];
  if (b) gorunum(b, { padding: [20, 20] });
  envanterCiz(); yolCiz(); tabloYaz();
});
for (const id of ["c-kova", "c-isletme", "c-orta", "kova-bicim", "canli-tur"]) $(id).addEventListener("change", envanterCiz);
$("k-yol").addEventListener("change", yolCiz);
$("k-mahalle").addEventListener("change", e => e.target.checked ? harita.addLayer(kat.mahalle) : harita.removeLayer(kat.mahalle));
canliSec.addEventListener("change", async () => {
  await Promise.all([envanterGetir(canliSec.value), ozetYukle(canliSec.value)]);
  mahalleOzetle(); envanterCiz(); kaynakYaz();
});
$("csv-isletme").addEventListener("click", () => {
  location.href = "/api/isletmeler.csv?" + new URLSearchParams({ ad: secili.ad || "", tur: turSec.value, mahalle: mahalleSec.value, q: ara.value.trim() });
});

// ─── mobil alt çekmece ───
function cekmece(hangi) {
  const c = $("cekmece");
  c.classList.toggle("acik-filtre", hangi === "filtre");
  c.classList.toggle("acik-tablo", hangi === "tablo");
  for (const [ad, sekme] of [["filtre", "sekme-filtre"], ["tablo", "sekme-tablo"]]) {
    $(sekme).setAttribute("aria-selected", String(hangi === ad));
    $(sekme).setAttribute("aria-expanded", String(hangi === ad));
  }
  $("cekmece-kapat").hidden = !hangi;
  setTimeout(() => harita.invalidateSize(), 0);
}
$("sekme-filtre").addEventListener("click", () => cekmece($("cekmece").classList.contains("acik-filtre") ? null : "filtre"));
$("sekme-tablo").addEventListener("click", () => cekmece($("cekmece").classList.contains("acik-tablo") ? null : "tablo"));
$("cekmece-kapat").addEventListener("click", () => { cekmece(null); $("sekme-filtre").focus(); });
document.addEventListener("keydown", e => { if (e.key === "Escape" && MOBIL.matches && !$("cekmece-kapat").hidden) { cekmece(null); $("sekme-filtre").focus(); } });
MOBIL.addEventListener("change", () => { cekmece(null); harita.invalidateSize(); });
// masaüstünde sekme rolleri anlamsız: yalnız mobilde tablist
function rolAyarla() {
  for (const id of ["panel-filtre", "panel-tablo"]) MOBIL.matches ? $(id).setAttribute("role", "tabpanel") : $(id).removeAttribute("role");
}
MOBIL.addEventListener("change", rolAyarla); rolAyarla();

// ─── açılış: her kaynak TEK kez indirilir ───
const baslangic = (async () => {
  let adlar = [];
  try { adlar = await al("/api/canli"); } catch (h) { durum.envanterHata = h.message; durumYaz(); }
  canliSec.innerHTML = adlar.map(a => `<option value="${kacis(a)}">${kacis(a)}</option>`).join("") || `<option value="">çalıştırma yok</option>`;
  const ad = adlar.includes("yildirim_v2") ? "yildirim_v2" : adlar[0];
  if (ad) canliSec.value = ad;
  await Promise.all([ad ? envanterGetir(ad) : null, ozetYukle(ad || "yildirim_v2"), mahalleleriYukle(), yolGetir()]);
  durumYaz(); mahalleOzetle(); envanterCiz(); yolCiz(); kaynakYaz();
})();
window.__baslangic = baslangic;        // test/ölçüm için (Playwright)
