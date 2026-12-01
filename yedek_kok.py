# -*- coding: utf-8 -*-
#
# YEDEK KÖKÜ — projenin yazdığı yedeklerin TEK yol kaynağı (2026-12-01, kullanıcı kararı K4: "yedekler başka diske").
#
#   karar yedekleri : karar_deposu.yedekle()  -> karar_yedek_klasoru(<ilçe klasörü>)
#   web PostGIS yedeği: web_app._yedek_yaz()   -> web_yedek_klasoru()
#
# Varsayılan (YEDEK_KOK tanımsız): davranış DEĞİŞMEZ —
#   karar: <ilçe klasörü>/_karar_yedek/      web: <proje>/_web_onbellek/yedek/
# YEDEK_KOK tanımlıysa (ortam değişkeni ya da .env satırı `YEDEK_KOK=D:\cyclomedia_yedek`):
#   karar: <YEDEK_KOK>/karar/<ilçe klasörünün proje köküne göre yolu>/   (proje dışı klasörde: adı)
#   web  : <YEDEK_KOK>/web/
# Yedek kökü projeyle AYNI diskte ise (varsayılan dahil) yazım sırasında süreç başına bir kez stderr'e uyarı basılır;
# disk arızasında yedek de gider. Durum: python yedek_kok.py
#
# Kapsam dışı (bilerek): tests/hepsi.py'nin bellekteki rapor kopyası (diske yedek yazmaz) ve kova_dogrula.py'nin
# kova_turu_v1.json'u (yedek değil, doğrulama girdisi olarak okunur: kova_dogrula.py:181).
# Yalnız standart kütüphane.

import os
import sys

_KOKIN = os.path.dirname(os.path.abspath(__file__))
ORTAM = "YEDEK_KOK"
KARAR_ALT = "_karar_yedek"


def _env_dosyasindan():
    """.env içindeki YEDEK_KOK satırı (python-dotenv gerekmeden; yoksa None)."""
    yol = os.path.join(_KOKIN, ".env")
    try:
        with open(yol, encoding="utf-8-sig") as f:
            for satir in f:
                s = satir.strip()
                if s.startswith(ORTAM + "="):
                    return s.split("=", 1)[1].strip().strip('"').strip("'") or None
    except OSError:
        return None
    return None


def kok():
    """Tanımlı yedek kökü (mutlak yol) ya da None (varsayılan yerler). Her çağrıda okunur (testte değiştirilebilir)."""
    v = os.environ.get(ORTAM)
    if v is None:
        v = _env_dosyasindan()
    v = (v or "").strip()
    return os.path.abspath(v) if v else None


def karar_yedek_klasoru(ilce_klasoru):
    k = kok()
    if not k:
        return os.path.join(ilce_klasoru, KARAR_ALT)
    mutlak = os.path.abspath(ilce_klasoru)
    try:
        gor = os.path.relpath(mutlak, _KOKIN)
    except ValueError:                       # başka sürücü: relpath olmaz
        gor = ".."
    if gor.startswith(".."):
        gor = os.path.basename(mutlak.rstrip("\\/")) or "ilce"
    return os.path.join(k, "karar", gor)


def web_yedek_klasoru():
    k = kok()
    return os.path.join(k, "web") if k else os.path.join(_KOKIN, "_web_onbellek", "yedek")


def _var_olan_ata(yol):
    yol = os.path.abspath(yol)
    while not os.path.exists(yol):
        ust = os.path.dirname(yol)
        if ust == yol:
            break
        yol = ust
    return yol


def ayni_disk(yol, referans=_KOKIN):
    """yol ile referans aynı diskte/birimde mi? Sürücü harfi + (varsa) st_dev karşılaştırması."""
    a, b = os.path.abspath(yol), os.path.abspath(referans)
    sa, sb = os.path.splitdrive(a)[0].lower(), os.path.splitdrive(b)[0].lower()
    if sa != sb:
        return False
    try:
        return os.stat(_var_olan_ata(a)).st_dev == os.stat(_var_olan_ata(b)).st_dev
    except OSError:
        return True


def uyari_metni(yol):
    if not ayni_disk(yol):
        return None
    return (f"UYARI (yedek_kok): yedek klasörü projeyle AYNI diskte: {yol} — disk arızasında yedek de gider. "
            f"İkinci disk için {ORTAM}=<başka disk yolu> tanımlayın (ortam ya da .env).")


_UYARILDI = set()


def uyar(yol, akis=None):
    """Aynı diskteyse süreç başına (klasör başına) bir kez uyarı basar; metni döndürür (yoksa None)."""
    m = uyari_metni(yol)
    if m and yol not in _UYARILDI:
        _UYARILDI.add(yol)
        print(m, file=akis or sys.stderr)
    return m


if __name__ == "__main__":
    k = kok()
    print(f"YEDEK_KOK: {k or '(tanımsız: varsayılan yerler)'}")
    import ilce_ayar
    for ad, yol in (("karar", karar_yedek_klasoru(ilce_ayar.KLASOR)), ("web", web_yedek_klasoru())):
        print(f"  {ad:<5} {yol}  ->  {'AYNI disk (uyarı)' if ayni_disk(yol) else 'ayrı disk'}")
