# -*- coding: utf-8 -*-
#
# KARAR DEPOSU — claude_karar.json / claude_tur.json / kova_karar.json için TEK GÜVENLİ YAZICI (2026-11-25, Opus).
#   kova: python karar_deposu.py yaz girdi.json --kaynak=AD --dosya=kova_karar.json   ({"kirp/X.jpg": {"sil": true, "neden": ".."}})
# Neden: elle/betikle yazılan kararlar birbirini sessizce ezdi (d8_uygula: aynı kırpıntıyı paylaşan #104/#132,
# 5 eski doğru karar ezildi; yanlış bir karar testleri bozdu). Kurallar:
#   1. Her yazım önce yedek alır (<ilçe>/_karar_yedek/ ya da YEDEK_KOK tanımlıysa orası — yedek_kok.py; son 40 tutulur) ve günlüğe yazar (<ilçe>/karar_gunluk.jsonl).
#   2. Var olan bir kararı DEĞİŞTİRMEK açık izin ister (ustune_yaz=True ya da anahtar kümesi); yoksa eski korunur
#      ve 'korundu' olarak raporlanır. Yalnız 'neden' farkı değişiklik sayılmaz.
#   3. Aynı toplu yazımda aynı anahtara farklı karar giderse (ortak kırpıntı) HİÇBİR ŞEY yazılmaz (KararCakisma).
#   4. Kayıt -> anahtar eşlemesi kayitlardan(): bir okuma yalnız adı ona EN İYİ uyan kayda bağlanır.
#   5. Her değer biçim denetiminden geçer; yazıcı dışı değişiklik özet (sha256) farkıyla yakalanır (envanter_kontrol D10).
#
#   python karar_deposu.py denetle                         biçim + yazıcı dışı değişiklik denetimi (hata: çıkış 1)
#   python karar_deposu.py yaz girdi.json --kaynak=AD [--dosya=claude_tur.json] [--ustune-yaz] [--kuru]
#        girdi.json: {"kirp/X.jpg|okunan ad": {"sil": true, "neden": "..."}, "__birlestir__": [["kirp/a.jpg", "kirp/b.jpg"]]}
#   python karar_deposu.py gunluk [N]                      son N günlük satırı
#   python karar_deposu.py geri <yedek.json> [--dosya=...] yedekten geri yükle (o da yedeklenir + günlüğe yazılır;
#        2026-12-01: önce biçim denetimi, sonra atomik bayt kopyası + sha256; bozuk yedek reddedilir)
#   python karar_deposu.py kurtar [--dosya=...]            yarıda kalmış yazımı tamamla (karar_checkpoint.json)
#   python karar_deposu.py onayla [--dosya=...]            elle yapılmış değişikliği gözden geçirdikten sonra özeti yenile
import datetime
import glob
import hashlib
import json
import os
import shutil
import sys
import time

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import dukkan_oku as d  # noqa: E402
import yedek_kok  # noqa: E402  (2026-12-01, K4: yedek yolu tek noktadan; YEDEK_KOK tanımsızsa <ilçe>/_karar_yedek)

KARAR, TUR = "claude_karar.json", "claude_tur.json"
# 2026-11-25 (Opus): kova kararları da bu yazıcıdan geçer (eskiden kontrol_sayfa.py doğrudan yazıyordu: yedeksiz,
# günlüksüz, eski kararı sessizce eziyordu). Biçim: {"kirp/X_kova_N.jpg": {"dogru"|"sil": true, "neden": ...,
# "birlestir"?: "kirp/Y.jpg", "bicim"?: KOVA_BICIM}} — anahtar kırpıntının kendisi ('|ad' yok, meta anahtar yok).
KOVA = "kova_karar.json"
DOSYALAR = (KARAR, TUR, KOVA)
KOVA_BICIM = {"metal_konteyner", "tekerlekli_plastik", "direk_kovasi", "park_kovasi", "can_kumbara",
              "giyim_kumbarasi", "kutu_kumbara", "yeralti", "diger"}
KOVA_KORU = ("birlestir", "bicim")      # yeni kova kararı bunları vermezse eski değer korunur (uygula dogru/sil verir)
YEDEK_KLASOR = "_karar_yedek"
GUNLUK = "karar_gunluk.jsonl"
OZET = "karar_ozet.json"
# 2026-12-01 (A5-1/A5-2): aşama sınırı işareti. Her yazımda önce "yaziliyor" (beklenen günlük satırları + önceki
# sha256), karar dosyası atomik yazılıp (geçici + fsync + os.replace + sha256 doğrulama) özet ve günlük yazılınca
# "tamam". Yarıda kesilen yazım bir sonraki yazımda (ya da `kurtar`) tamamlanır; günlük satırları islem_id ile
# tekilleştirilir: tekrar çalıştırmada çift kayıt olmaz.
CHECKPOINT = "karar_checkpoint.json"
YEDEK_TUT = 40
EK_ALAN = {"neden", "kaynak", "not"}


class KararHatasi(Exception):
    pass


class KararCakisma(KararHatasi):
    pass


def _yol(ad):
    return os.path.join(d.KLASOR, ad)


def _simdi():
    return datetime.datetime.now().strftime("%Y-%m-%dT%H:%M:%S")


def _sha(yol):
    if not os.path.exists(yol):
        return None
    with open(yol, "rb") as f:
        return hashlib.sha256(f.read()).hexdigest()


def _n(s):
    return " ".join(d._norm(s or ""))


# ---------------- biçim ----------------
def deger_hatasi(dosya, anahtar, v):
    """Tek giriş için hata metni ya da None."""
    if dosya == KOVA:
        if anahtar.startswith("__") or "|" in anahtar or not anahtar.endswith(".jpg"):
            return "kova anahtarı 'kirp/<dosya>.jpg' olmalı (meta anahtar / '|ad' yok)"
        if not isinstance(v, dict):
            return "değer sözlük olmalı"
        if not str(v.get("neden") or "").strip():
            return "'neden' zorunlu (kim/ne zaman/neye bakarak)"
        if len([x for x in ("dogru", "sil") if v.get(x)]) != 1:
            return "tam olarak biri olmalı: dogru | sil"
        b = v.get("birlestir")
        if b is not None and (not isinstance(b, str) or not b.endswith(".jpg") or b == anahtar):
            return "'birlestir' başka bir kırpıntı yolu olmalı"
        if v.get("bicim") is not None and v["bicim"] not in KOVA_BICIM:
            return f"geçersiz biçim '{v['bicim']}' (KOVA_BICIM)"
        fazla = set(v) - EK_ALAN - {"dogru", "sil", "birlestir", "bicim"}
        if fazla:
            return f"bilinmeyen alan {sorted(fazla)}"
        return None
    if anahtar.startswith("__"):
        if anahtar == "__ayri__":      # 2026-11-25: [[[kırpıntı..], [kırpıntı..]], ...] ayrı dükkân kararları
            if not isinstance(v, list) or not all(
                    isinstance(e, list) and len(e) >= 2 and all(isinstance(g, list) and g and all(
                        isinstance(x, str) and x.endswith(".jpg") for x in g) for g in e) for e in v):
                return "__ayri__ = girişlerin listesi; her giriş >=2 kırpıntı grubundan oluşmalı"
            return None
        if anahtar != "__birlestir__":
            return "bilinmeyen meta anahtar"
        if not isinstance(v, list) or not all(isinstance(g, list) and g and all(isinstance(x, str) for x in g)
                                              for g in v):
            return "__birlestir__ = kırpıntı listelerinin listesi olmalı"
        return None
    if "|" not in anahtar or not anahtar.split("|", 1)[0].endswith(".jpg") or not anahtar.split("|", 1)[1].strip():
        return "anahtar biçimi 'kirp/<dosya>.jpg|<okunan ad>' olmalı"
    if not isinstance(v, dict):
        return "değer sözlük olmalı"
    if not str(v.get("neden") or "").strip():
        return "'neden' zorunlu (kim/ne zaman/neye bakarak)"
    if dosya == KARAR:
        secim = [x for x in ("dogru", "ad", "sil") if v.get(x)]
        if len(secim) != 1:
            return "tam olarak biri olmalı: dogru | ad | sil"
        if "ad" in secim and not isinstance(v["ad"], str):
            return "'ad' metin olmalı"
        fazla = set(v) - EK_ALAN - {"dogru", "ad", "sil"}
        if fazla:
            return f"bilinmeyen alan {sorted(fazla)}"
    else:
        import isletme_hat as h
        if not v.get("tur") and not v.get("ad"):
            return "'tur' ya da 'ad' gerekli"
        if v.get("tur") and v["tur"] not in h.TURLER and v["tur"] not in h.DUKKAN_DEGIL and v["tur"] != "belirsiz":
            return f"geçersiz tür '{v['tur']}' (isletme_hat.TURLER / DUKKAN_DEGIL)"
    return None


def _karar_ozu(dosya, v):
    """'neden' gibi açıklama alanları hariç kararın kendisi (değişiklik karşılaştırması için)."""
    if not isinstance(v, dict):
        return json.dumps(v, ensure_ascii=False, sort_keys=True)
    if dosya == KARAR:
        return ("dogru" if v.get("dogru") else "", v.get("ad") or "", "sil" if v.get("sil") else "")
    if dosya == KOVA:
        return ("dogru" if v.get("dogru") else "", "sil" if v.get("sil") else "", v.get("birlestir") or "",
                v.get("bicim") or "")
    return (v.get("tur") or "", v.get("ad") or "")


# ---------------- kilit / yedek / günlük ----------------
class _Kilit:
    def __init__(self, yol):
        self.yol = yol + ".kilit"

    def __enter__(self):
        for _ in range(30):
            try:
                os.close(os.open(self.yol, os.O_CREAT | os.O_EXCL | os.O_WRONLY))
                return self
            except FileExistsError:
                if time.time() - os.path.getmtime(self.yol) > 600:     # 10 dk'dan eski kilit: çökmüş yazıcı
                    os.remove(self.yol)
                    continue
                time.sleep(1)
        raise KararHatasi(f"kilit alınamadı: {self.yol} (başka yazıcı çalışıyor mu?)")

    def __exit__(self, *a):
        try:
            os.remove(self.yol)
        except FileNotFoundError:
            pass


def yedek_klasoru():
    """Karar yedeklerinin klasörü (yedek_kok.py; varsayılan <ilçe>/_karar_yedek = eski davranış)."""
    return yedek_kok.karar_yedek_klasoru(d.KLASOR)


def yedekle(dosya):
    kaynak = _yol(dosya)
    if not os.path.exists(kaynak):
        return None
    kl = yedek_klasoru()
    os.makedirs(kl, exist_ok=True)
    yedek_kok.uyar(kl)
    kok = os.path.splitext(dosya)[0]
    hedef = os.path.join(kl, f"{kok}.{datetime.datetime.now().strftime('%Y%m%d_%H%M%S_%f')}.json")
    shutil.copy2(kaynak, hedef)
    eski = sorted(glob.glob(os.path.join(kl, f"{kok}.*.json")))
    for y in eski[:-YEDEK_TUT]:
        os.remove(y)
    return hedef


def _gunluge(satirlar):
    if not satirlar:
        return
    with open(_yol(GUNLUK), "a", encoding="utf-8") as f:
        for s in satirlar:
            f.write(json.dumps(s, ensure_ascii=False) + "\n")


def _ozet_yaz(dosya):
    oz = d._oku_json(_yol(OZET))
    oz[dosya] = {"sha256": _sha(_yol(dosya)), "zaman": _simdi(), "adet": len(d._oku_json(_yol(dosya)))}
    d._yaz_json(_yol(OZET), oz)


# ---------------- atomik yazım + aşama işareti (checkpoint) ----------------
def _json_bayt(veri):
    """dukkan_oku._yaz_json ile BAYT BAYT aynı biçim (metin kipi: satır sonu os.linesep)."""
    return json.dumps(veri, ensure_ascii=False, indent=0).replace("\n", os.linesep).encode("utf-8")


def _atomik_yaz(yol, bayt):
    """Geçici dosya + fsync + os.replace; ardından hedefin sha256'sı yazılan baytlarla karşılaştırılır.
    Herhangi bir adımda hata: hedef eski hâliyle kalır, geçici dosya silinir. -> sha256"""
    beklenen = hashlib.sha256(bayt).hexdigest()
    gecici = f"{yol}.{os.getpid()}.tmp"
    try:
        with open(gecici, "wb") as f:
            f.write(bayt)
            f.flush()
            os.fsync(f.fileno())
        for deneme in range(10):                  # Windows: antivirüs / dizinleyici kısa süre kilitler
            try:
                os.replace(gecici, yol)
                break
            except PermissionError:
                if deneme == 9:
                    raise
                time.sleep(1 + deneme)
    except BaseException:
        if os.path.exists(gecici):
            os.remove(gecici)
        raise
    if _sha(yol) != beklenen:
        raise KararHatasi(f"atomik yazım doğrulanamadı (sha256 farklı): {yol}")
    return beklenen


def _checkpoint_oku():
    return d._oku_json(_yol(CHECKPOINT))


def _checkpoint_yaz(dosya, kayit):
    c = _checkpoint_oku()
    c[dosya] = kayit
    _atomik_yaz(_yol(CHECKPOINT), _json_bayt(c))


def _gunlukteki_idler():
    if not os.path.exists(_yol(GUNLUK)):
        return set()
    out = set()
    with open(_yol(GUNLUK), encoding="utf-8") as f:
        for s in f:
            if '"islem_id"' in s:
                try:
                    out.add(json.loads(s).get("islem_id"))
                except ValueError:
                    pass
    return out


def kurtar(dosya, sessiz=True):
    """Yarıda kalmış yazımı tamamla (kilit ALTINDA çağrılmalı). -> durum metni.
    'yok' | 'tamam' (işaret zaten tamam) | 'yazilmamis' (karar dosyası eski hâlinde: yalnız işaret kapatılır) |
    'tamamlandi' (karar yazılmış; özet + eksik günlük satırları eklendi). Beklenmeyen sha -> KararHatasi."""
    c = _checkpoint_oku().get(dosya)
    if not c:
        return "yok"
    if c.get("asama") == "tamam":
        return "tamam"
    simdi = _sha(_yol(dosya))
    if simdi == c.get("sha_hedef"):
        _ozet_yaz(dosya)
        if c["islem_id"] not in _gunlukteki_idler():
            _gunluge(c.get("gunluk", []))
        durum = "tamamlandi"
    elif simdi == c.get("sha_once"):
        durum = "yazilmamis"
    else:
        raise KararHatasi(f"{dosya}: yarım yazım işareti var ama dosya ne önceki ne hedef hâlinde "
                          f"(yazıcı dışı değişiklik?); {CHECKPOINT} ve günlüğe bakın")
    _checkpoint_yaz(dosya, {"islem_id": c["islem_id"], "asama": "tamam", "zaman": _simdi(),
                            "kaynak": c.get("kaynak"), "sha_hedef": simdi, "kurtarma": durum})
    if not sessiz:
        print(f"kurtarma {dosya}: {durum}")
    return durum


def _asamali_yaz(dosya, bayt, gun, kaynak):
    """Bir yazım aşaması: yedek -> işaret 'yaziliyor' -> atomik karar -> özet -> günlük -> işaret 'tamam'."""
    islem_id = f"{datetime.datetime.now().strftime('%Y%m%dT%H%M%S%f')}-{os.getpid()}"
    gun = [dict(g, islem_id=islem_id) for g in gun]
    yedek = yedekle(dosya)
    _checkpoint_yaz(dosya, {"islem_id": islem_id, "asama": "yaziliyor", "zaman": _simdi(), "kaynak": kaynak,
                            "sha_once": _sha(_yol(dosya)), "sha_hedef": hashlib.sha256(bayt).hexdigest(),
                            "gunluk": gun})
    sha = _atomik_yaz(_yol(dosya), bayt)
    _ozet_yaz(dosya)
    _gunluge(gun)
    _checkpoint_yaz(dosya, {"islem_id": islem_id, "asama": "tamam", "zaman": _simdi(), "kaynak": kaynak,
                            "sha_hedef": sha})
    return yedek


# ---------------- toplu yazım ----------------
class Toplu:
    """Kararları biriktir, sonra tek seferde güvenli yaz.
        t = Toplu("goz_kontrol_d8")                # kaynak: günlükte görünür
        t.ekle("kirp/a.jpg|OKUNAN", {"ad": "DOĞRU AD", "neden": "..."}, kim="#12")
        t.kayitlardan([{"no": 12, "ad": "OKUNAN", "kanit": [...], "deger": {...}}, ...])
        rapor = t.yaz()                            # çakışma varsa KararCakisma, hiçbir şey yazılmaz
    """

    def __init__(self, kaynak, dosya=KARAR):
        if dosya not in DOSYALAR:
            raise KararHatasi(f"desteklenmeyen dosya {dosya}")
        if "haiku" in str(kaynak).lower():       # 2026-12-02: Haiku üçüncü sinyaldir; karar dosyalarına YAZILMAZ (sinyal dosyalarında kalır)
            raise KararHatasi(f"kaynak '{kaynak}' reddedildi: Haiku sonucu {dosya} dosyasına yazılamaz (yalnız haiku sinyal dosyası)")
        self.kaynak, self.dosya = kaynak, dosya
        self.yeni = {}            # anahtar -> (deger, kim)
        self.cakisma = {}         # anahtar -> [(kim, deger), ...]
        self.gruplar = []
        self.ayrilar = []
        self.hatalar = []

    def ekle(self, anahtar, deger, kim=None):
        deger = dict(deger)
        deger.setdefault("neden", self.kaynak)
        h = deger_hatasi(self.dosya, anahtar, deger)
        if h:
            self.hatalar.append(f"{anahtar}: {h}")
            return
        if anahtar in self.yeni and _karar_ozu(self.dosya, self.yeni[anahtar][0]) != _karar_ozu(self.dosya, deger):
            self.cakisma.setdefault(anahtar, [self.yeni[anahtar][::-1]]).append((kim, deger))
            return
        self.yeni.setdefault(anahtar, (deger, kim))

    def birlestir(self, grup):
        g = sorted(set(grup))
        h = deger_hatasi(self.dosya, "__birlestir__", [g]) or (None if len(g) >= 2 else "grup en az 2 kırpıntı olmalı")
        if h:
            self.hatalar.append(f"__birlestir__ {g}: {h}")
        else:
            self.gruplar.append(g)

    def ayir(self, gruplar):
        """Açık 'ayrı dükkân' kararı: verilen kırpıntı grupları hiçbir otomatik adımda birleşmez (dukkan_oku)."""
        e = [sorted(set(g)) for g in gruplar]
        h = deger_hatasi(self.dosya, "__ayri__", [e])
        if not h and set(e[0]).intersection(*e[1:]):
            h = "gruplar ortak kırpıntı içeremez"
        if not h:
            tum = [k for g in e for k in g]
            if len(tum) != len(set(tum)):
                h = "gruplar ortak kırpıntı içeremez"
        if h:
            self.hatalar.append(f"__ayri__ {e}: {h}")
        else:
            self.ayrilar.append(e)

    def kayitlardan(self, kayitlar, okuma=None):
        """kayitlar: [{"no", "ad" (envanterdeki/okunan ad), "kanit": [kırpıntılar], "deger": {...}}].
        Her kanıt kırpıntısındaki her okuma YALNIZ adı ona en iyi uyan kayda bağlanır (tam eşit > sıkı benzer >
        gevşek benzer). Eşit puanlı iki kayıt farklı karar veriyorsa çakışmadır. Döner: {no: [anahtarlar]}."""
        okuma = okuma if okuma is not None else d._oku_json(d.OKUMA_YOL)
        aday = {}
        for r in kayitlar:
            a = _n(r["ad"])
            for kk in r["kanit"]:
                for x in okuma.get(kk, {}).get("dukkanlar", []):
                    oku = x["ad"] or x["metin"]
                    b = _n(oku)
                    p = 3 if a == b else 2 if d._ayni_kesin(a, b) else 1 if d._ayni(a, b) else 0
                    if p:
                        aday.setdefault(kk + "|" + oku, []).append((p, r))
        bagli = {}
        for anahtar, L in aday.items():
            en = max(p for p, _ in L)
            kazanan = [r for p, r in L if p == en]
            if len({_karar_ozu(self.dosya, r["deger"]) for r in kazanan}) > 1:
                for r in kazanan:
                    self.cakisma.setdefault(anahtar, []).append((r["no"], r["deger"]))
                continue
            self.ekle(anahtar, kazanan[0]["deger"], kim=kazanan[0]["no"])
            bagli.setdefault(kazanan[0]["no"], []).append(anahtar)
        return bagli

    def yaz(self, ustune_yaz=False, kuru=False):
        """ustune_yaz: False | True | {anahtar,...} (yalnız bu anahtarların eski kararı değişebilir).
        Döner rapor: {ekle, ayni, degistir, korundu, birlestir, yedek}. Çakışma/biçim hatasında hiç yazmaz."""
        if self.hatalar:
            raise KararHatasi("biçim hatası, hiçbir şey yazılmadı:\n  " + "\n  ".join(self.hatalar[:30]))
        if self.cakisma:
            satir = [f"{k}: " + " / ".join(f"{kim}->{json.dumps(v, ensure_ascii=False)}" for kim, v in L)
                     for k, L in self.cakisma.items()]
            raise KararCakisma(f"{len(self.cakisma)} anahtara farklı kararlar (ortak kırpıntı?), hiçbir şey "
                               "yazılmadı:\n  " + "\n  ".join(satir[:30]))
        yol = _yol(self.dosya)
        rapor = {"ekle": [], "ayni": [], "degistir": [], "korundu": [], "birlestir": [], "yedek": None}
        with _Kilit(yol):
            if not kuru:
                rapor["kurtarma"] = kurtar(self.dosya)   # önceki yarım yazım varsa önce tamamla (idempotent)
            K = d._oku_json(yol)
            gun = []
            for k, (v, kim) in self.yeni.items():
                eski = K.get(k)
                if self.dosya == KOVA and isinstance(eski, dict):     # birleştirme/biçim bilgisi kaybolmasın
                    v = {**{x: eski[x] for x in KOVA_KORU if x in eski}, **v}
                if eski is None:
                    rapor["ekle"].append(k)
                    islem = "ekle"
                elif _karar_ozu(self.dosya, eski) == _karar_ozu(self.dosya, v):
                    rapor["ayni"].append(k)
                    continue                         # karar aynı: eski 'neden' korunur, günlüğe yazılmaz
                elif ustune_yaz is True or (isinstance(ustune_yaz, (set, list, tuple)) and k in ustune_yaz):
                    rapor["degistir"].append(k)
                    islem = "degistir"
                else:
                    rapor["korundu"].append(k)
                    gun.append({"zaman": _simdi(), "dosya": self.dosya, "kaynak": self.kaynak, "islem": "korundu",
                                "anahtar": k, "eski": eski, "yeni": v, "kim": kim})
                    continue
                gun.append({"zaman": _simdi(), "dosya": self.dosya, "kaynak": self.kaynak, "islem": islem,
                            "anahtar": k, "eski": eski, "yeni": v, "kim": kim})
                K[k] = v
            if self.gruplar:
                var = [set(g) for g in K.get("__birlestir__", [])]
                for g in self.gruplar:
                    if any(set(g) <= v for v in var):
                        continue
                    K.setdefault("__birlestir__", []).append(g)
                    var.append(set(g))
                    rapor["birlestir"].append(g)
                    gun.append({"zaman": _simdi(), "dosya": self.dosya, "kaynak": self.kaynak, "islem": "birlestir",
                                "anahtar": "__birlestir__", "yeni": g})
            for e in self.ayrilar:
                if e in K.get("__ayri__", []):
                    continue
                K.setdefault("__ayri__", []).append(e)
                rapor["birlestir"].append({"ayri": e})
                gun.append({"zaman": _simdi(), "dosya": self.dosya, "kaynak": self.kaynak, "islem": "ayri",
                            "anahtar": "__ayri__", "yeni": e})
            if kuru:
                return rapor
            if rapor["ekle"] or rapor["degistir"] or rapor["birlestir"]:
                rapor["yedek"] = _asamali_yaz(self.dosya, _json_bayt(K), gun, self.kaynak)
            else:
                _gunluge(gun)                        # yalnız 'korundu' satırları (dosya değişmedi)
        return rapor


def geri_yukle(kaynak, dosya=KARAR):
    """Yedekten geri yükleme (2026-12-01, A5-1): kaynak UTF-8 JSON sözlük olmalı ve HER giriş biçim denetiminden
    (deger_hatasi) geçmeli; değilse KararHatasi, hiçbir şey yazılmaz. Yazım aşamalı ve atomik (_asamali_yaz):
    önceki hâl yedeklenir, kaynak BAYT BAYT kopyalanır (sha256 doğrulanır), özet + günlük yazılır. -> önceki hâlin yedeği"""
    if dosya not in DOSYALAR:
        raise KararHatasi(f"desteklenmeyen dosya {dosya}")
    try:
        with open(kaynak, "rb") as f:
            bayt = f.read()
        veri = json.loads(bayt.decode("utf-8"))
    except (OSError, ValueError) as e:
        raise KararHatasi(f"yedek okunamadı/JSON değil: {kaynak}: {e}")
    if not isinstance(veri, dict):
        raise KararHatasi(f"yedek sözlük değil ({type(veri).__name__}): {kaynak}")
    hatalar = [f"{k}: {h}" for k, v in veri.items() for h in [deger_hatasi(dosya, k, v)] if h]
    if hatalar:
        raise KararHatasi(f"yedekte biçim hatası {len(hatalar)}, geri yüklenmedi:\n  " + "\n  ".join(hatalar[:30]))
    with _Kilit(_yol(dosya)):
        kurtar(dosya)
        gun = [{"zaman": _simdi(), "dosya": dosya, "kaynak": "geri", "islem": "geri", "anahtar": "*",
                "eski": _sha(_yol(dosya)), "yeni": kaynak, "adet": len(veri)}]
        return _asamali_yaz(dosya, bayt, gun, "geri")


def rapor_yaz(rapor):
    print(f"eklenen {len(rapor['ekle'])} · aynı (dokunulmadı) {len(rapor['ayni'])} · değişen {len(rapor['degistir'])} · "
          f"KORUNAN (eski karar farklıydı, üstüne yazılmadı) {len(rapor['korundu'])} · yeni birleştirme "
          f"{len(rapor['birlestir'])}" + (f"\n  yedek: {rapor['yedek']}" if rapor.get("yedek") else ""))
    for k in rapor["korundu"][:20]:
        print("  korundu:", k)
    if rapor["korundu"]:
        print("  (bilerek değiştirmek için: --ustune-yaz ya da ustune_yaz={anahtarlar}; günlük: karar_gunluk.jsonl)")


# ---------------- denetim ----------------
def denetle(sessiz=False):
    """-> {"hata": [...], "uyari": [...]}. hata: biçim bozuk (FAIL). uyari: yazıcı dışında değişmiş (WARN)."""
    hata, uyari = [], []
    oz = d._oku_json(_yol(OZET))
    for dosya in DOSYALAR:
        if dosya == KOVA and not os.path.exists(_yol(dosya)):
            continue                                   # kova adımı henüz çalışmamış ilçe
        K = d._oku_json(_yol(dosya))
        for k, v in K.items():
            h = deger_hatasi(dosya, k, v)
            if h:
                hata.append(f"{dosya} {k}: {h}")
        s = _sha(_yol(dosya))
        if dosya not in oz:
            uyari.append(f"{dosya}: özet yok (python karar_deposu.py onayla --dosya={dosya})")
        elif oz[dosya]["sha256"] != s:
            uyari.append(f"{dosya}: son güvenli yazımdan ({oz[dosya]['zaman']}) sonra YAZICI DIŞINDA değişti "
                         f"(adet {oz[dosya]['adet']} -> {len(K)}); gözden geçirip: python karar_deposu.py onayla --dosya={dosya}")
        c = _checkpoint_oku().get(dosya)
        if c and c.get("asama") != "tamam":
            uyari.append(f"{dosya}: yarıda kalmış yazım ({c.get('zaman')}, {c.get('kaynak')}): "
                         f"python karar_deposu.py kurtar --dosya={dosya}")
    if not sessiz:
        for x in hata[:30]:
            print("  HATA", x)
        for x in uyari:
            print("  UYARI", x)
        print(f"karar deposu: hata {len(hata)} · uyarı {len(uyari)}")
    return {"hata": hata, "uyari": uyari}


def sayac():
    """Çalışma geçmişi için açıklayıcı sayılar: sil kararları, birleştirilen kırpıntı, dükkân-dışı tür kararları."""
    import isletme_hat as h
    K, T = d._oku_json(_yol(KARAR)), d._oku_json(_yol(TUR))
    kv = d._oku_json(_yol("kova_karar.json"))
    return {"sil": sum(1 for k, v in K.items() if isinstance(v, dict) and v.get("sil")),
            "birlestir_kirp": sum(len(g) for g in K.get("__birlestir__", [])),
            "tur_dukkan_degil": sum(1 for v in T.values() if isinstance(v, dict) and v.get("tur") in h.DUKKAN_DEGIL
                                    and v.get("tur") != "kamu"),
            "kova_sil": sum(1 for v in kv.values() if isinstance(v, dict) and v.get("sil")),
            "anahtar": len(K)}


def _arg(ad, vars=None):
    return next((a.split("=", 1)[1] for a in sys.argv if a.startswith(f"--{ad}=")), vars)


def main():
    a = [x for x in sys.argv[1:] if not x.startswith("--")]
    komut = a[0] if a else "denetle"
    dosya = _arg("dosya", KARAR)
    if komut == "denetle":
        sys.exit(1 if denetle()["hata"] else 0)
    if komut == "yaz":
        if not _arg("kaynak"):
            sys.exit("--kaynak=<kim/neden> zorunlu (günlükte görünür)")
        girdi = json.load(open(a[1], encoding="utf-8-sig"))       # Windows araçları BOM ekleyebilir
        t = Toplu(_arg("kaynak"), dosya)
        for k, v in girdi.items():
            if k == "__birlestir__":
                for g in v:
                    t.birlestir(g)
            elif k == "__ayri__":
                for e in v:
                    t.ayir(e)
            else:
                t.ekle(k, v, kim="girdi")
        try:
            r = t.yaz(ustune_yaz="--ustune-yaz" in sys.argv, kuru="--kuru" in sys.argv)
        except KararHatasi as e:
            sys.exit(f"YAZILMADI: {e}")
        rapor_yaz(r)
        if "--kuru" in sys.argv:
            print("(kuru: dosyaya yazılmadı)")
    elif komut == "gunluk":
        n = int(a[1]) if len(a) > 1 else 20
        if os.path.exists(_yol(GUNLUK)):
            for s in open(_yol(GUNLUK), encoding="utf-8").readlines()[-n:]:
                print(s.rstrip())
    elif komut == "geri":
        try:
            y = geri_yukle(a[1], dosya)
        except KararHatasi as e:
            sys.exit(f"GERİ YÜKLENMEDİ: {e}")
        print(f"geri yüklendi: {a[1]} -> {dosya} (önceki hali: {y})")
    elif komut == "kurtar":
        with _Kilit(_yol(dosya)):
            kurtar(dosya, sessiz=False)
    elif komut == "onayla":
        _gunluge([{"zaman": _simdi(), "dosya": dosya, "kaynak": "onayla", "islem": "dis_onay", "anahtar": "*",
                   "yeni": {"sha256": _sha(_yol(dosya)), "adet": len(d._oku_json(_yol(dosya)))}}])
        yedekle(dosya)
        _ozet_yaz(dosya)
        print(f"özet yenilendi: {dosya}")
    else:
        sys.exit(__doc__ or "komut: denetle | yaz | gunluk | geri | onayla")


if __name__ == "__main__":
    main()
