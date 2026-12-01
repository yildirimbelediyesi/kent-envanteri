# -*- coding: utf-8 -*-
r"""Yedek kökü testleri (2026-12-01, kullanıcı kararı K4). Çalıştır: python tests/yedek_kok_test.py
Tamamen geçici klasörlerde: d.KLASOR ve YEDEK_KOK geçici. Canlı karar dosyalarının SHA256'sı önce/sonra aynı olmalı.
  - YEDEK_KOK tanımsız/boş: yollar eskisiyle aynı (<ilçe>/_karar_yedek, _web_onbellek/yedek) -> davranış değişmez
  - YEDEK_KOK=<ayrı klasör>: karar yedeği oraya yazılır, ilçe klasöründe _karar_yedek OLUŞMAZ; o yedekten geri yükleme
    bayt bayt aynı; web yedeği <kök>/web altına yazılır ve sha256 ile okunur
  - aynı disk uyarısı: projeyle aynı sürücüde uyarı var, başka sürücü harfinde yok; süreç başına bir kez basılır
  - GERÇEK ikinci disk: makinede yoksa SINANMADI olarak raporlanır (geçti sayılmaz, kaldı da sayılmaz)
"""
import glob
import hashlib
import io
import json
import os
import shutil
import string
import subprocess
import sys
import tempfile

TESTLER = os.path.dirname(os.path.abspath(__file__))
KOK = os.path.dirname(TESTLER)
sys.path.insert(0, KOK)
os.environ["YEDEK_KOK"] = ""        # .env'deki olası değer bu testi etkilemesin; senaryolar kendi değerini koyar

import dukkan_oku as d  # noqa: E402
import karar_deposu as kd  # noqa: E402
import yedek_kok  # noqa: E402

SONUC = []


def bak(ad, kosul, ek=""):
    SONUC.append(bool(kosul))
    print(f"  [{'GEÇTİ' if kosul else 'KALDI'}] {ad}" + (f"  :: {ek}" if ek and not kosul else ""))


def _sha(yol):
    if not os.path.exists(yol):
        return None
    with open(yol, "rb") as f:
        return hashlib.sha256(f.read()).hexdigest()


def _canli_sha():
    return {n: _sha(os.path.join(d.KLASOR, n)) for n in kd.DOSYALAR}


def varsayilan():
    print("— varsayılan (YEDEK_KOK boş)")
    os.environ["YEDEK_KOK"] = ""
    bak("kök tanımsız", yedek_kok.kok() is None)
    bak("karar yedeği <ilçe>/_karar_yedek (eski yol)",
        yedek_kok.karar_yedek_klasoru(d.KLASOR) == os.path.join(d.KLASOR, "_karar_yedek"))
    bak("web yedeği _web_onbellek/yedek (eski yol)",
        yedek_kok.web_yedek_klasoru() == os.path.join(KOK, "_web_onbellek", "yedek"))
    r = subprocess.run([sys.executable, "-c", "import sys; sys.argv=['x']; import web_app; print(web_app.YEDEK_KLASOR)"],
                       cwd=KOK, env={**os.environ, "YEDEK_KOK": ""}, capture_output=True, text=True,
                       encoding="utf-8", errors="replace")
    bak("web_app.YEDEK_KLASOR değişmedi", r.stdout.strip().splitlines()[-1:] == [os.path.join(KOK, "_web_onbellek", "yedek")],
        r.stdout[-300:] + r.stderr[-300:])


def ayri_kok(tmp_ilce, tmp_kok):
    print("— YEDEK_KOK ayrı klasör (karar_deposu)")
    os.environ["YEDEK_KOK"] = tmp_kok
    gercek = d.KLASOR
    d.KLASOR = tmp_ilce
    try:
        beklenen = os.path.join(tmp_kok, "karar", os.path.basename(tmp_ilce))
        bak("karar yedek klasörü kökte", kd.yedek_klasoru() == beklenen, kd.yedek_klasoru())
        for i in range(2):                                   # 2 yazım: ikincisi ilk hâlin yedeğini alır
            t = kd.Toplu("yedek_kok_test")
            t.ekle(f"kirp/yk{i}.jpg|YEDEK {i}", {"dogru": True, "neden": "test"})
            r = t.yaz()
        y = r.get("yedek")
        bak("yedek dosyası YEDEK_KOK altında", bool(y) and os.path.abspath(y).startswith(beklenen + os.sep), y)
        bak("ilçe klasöründe _karar_yedek oluşmadı", not os.path.exists(os.path.join(tmp_ilce, "_karar_yedek")))
        yedekler = sorted(glob.glob(os.path.join(beklenen, "claude_karar.*.json")))
        bak("kökte en az 1 claude_karar yedeği", len(yedekler) >= 1, yedekler)
        kaynak = yedekler[0]
        kd.geri_yukle(kaynak)
        bak("kökteki yedekten geri yükleme bayt bayt aynı", _sha(kaynak) == _sha(kd._yol(kd.KARAR)))
        bak("geri yükleme önceki hâli de kökte yedekledi", len(glob.glob(os.path.join(beklenen, "claude_karar.*.json")))
            > len(yedekler))
    finally:
        d.KLASOR = gercek


def web_kok(tmp_kok):
    print("— YEDEK_KOK ayrı klasör (web_app._yedek_yaz)")
    kod = ("import sys, json; sys.argv=['x']; import web_app as w; "
           "w._yedek_yaz('deneme', [], 'imza1', '2026-12-01'); y = w._web_yedek_yolu('deneme'); "
           "import os; print(json.dumps({'kl': w.YEDEK_KLASOR, 'var': os.path.isfile(y), "
           "'sha': os.path.isfile(y + '.sha256'), 'saglam': w._yedek_saglam(y)}))")
    r = subprocess.run([sys.executable, "-c", kod], cwd=KOK, env={**os.environ, "YEDEK_KOK": tmp_kok},
                       capture_output=True, text=True, encoding="utf-8", errors="replace")
    try:
        o = json.loads(r.stdout.strip().splitlines()[-1])
    except Exception:
        o = {}
    bak("web YEDEK_KLASOR = <kök>/web", o.get("kl") == os.path.join(tmp_kok, "web"), r.stdout[-300:] + r.stderr[-500:])
    bak("web yedeği kökte yazıldı + .sha256 + sağlam okundu", o.get("var") and o.get("sha") and o.get("saglam"), o)
    bak("web yazımında aynı-disk uyarısı stderr'de (kök projeyle aynı sürücüde)",
        ("AYNI diskte" in r.stderr) == yedek_kok.ayni_disk(tmp_kok), r.stderr[-300:])


def surec_env(tmp_kok):
    """Ortamdan gelen YEDEK_KOK ile AYRI süreçler: biri yazar (2 Toplu yazımı), öteki aynı yedekten okur (geri_yukle).
    Hem yazma hem okuma yolu karar_deposu.yedek_klasoru() tek noktasından çözülür."""
    print("— YEDEK_KOK ortam değişkeni, ayrı süreçte yaz / ayrı süreçte oku")
    ilce = tempfile.mkdtemp(prefix="yedek_ilce_env_")
    kok_env = os.path.join(tmp_kok, "env_kok")
    env = {**os.environ, "YEDEK_KOK": kok_env, "ENVANTER_KLASOR": ilce, "PYTHONIOENCODING": "utf-8"}
    for k in ("ENVANTER_IL", "ENVANTER_ILCE", "ENVANTER_MAHALLE"):
        env.pop(k, None)
    yaz = ("import json, karar_deposu as kd\n"
           "for i in range(2):\n"
           "    t = kd.Toplu('yedek_kok_env'); t.ekle(f'kirp/e{i}.jpg|ENV {i}', {'dogru': True, 'neden': 'test'}); r = t.yaz()\n"
           "print('SONUC ' + json.dumps({'kl': kd.yedek_klasoru(), 'yedek': r.get('yedek')}))\n")
    oku = ("import glob, hashlib, json, os, karar_deposu as kd\n"
           "y = sorted(glob.glob(os.path.join(kd.yedek_klasoru(), 'claude_karar.*.json')))\n"
           "kd.geri_yukle(y[0])\n"
           "h = lambda p: hashlib.sha256(open(p, 'rb').read()).hexdigest()\n"
           "print('SONUC ' + json.dumps({'kl': kd.yedek_klasoru(), 'n': len(y), 'ayni': h(y[0]) == h(kd._yol(kd.KARAR))}))\n")
    try:
        cik = []
        for kod in (yaz, oku):
            r = subprocess.run([sys.executable, "-c", kod], cwd=KOK, env=env, capture_output=True, text=True,
                               encoding="utf-8", errors="replace", timeout=120)
            s = [x for x in r.stdout.splitlines() if x.startswith("SONUC ")]
            cik.append((json.loads(s[-1][6:]) if s else {}, r.stdout[-300:] + r.stderr[-500:]))
        (o1, e1), (o2, e2) = cik
        beklenen = os.path.join(kok_env, "karar", os.path.basename(ilce))
        bak("yazan süreç: yedek klasörü env kökünde", o1.get("kl") == beklenen, e1)
        bak("yazan süreç: yedek dosyası env kökünde", bool(o1.get("yedek")) and
            os.path.abspath(o1["yedek"]).startswith(beklenen + os.sep), e1)
        bak("ilçe klasöründe _karar_yedek yok", not os.path.exists(os.path.join(ilce, "_karar_yedek")))
        bak("okuyan süreç aynı klasörü çözdü + yedeği buldu", o2.get("kl") == beklenen and o2.get("n", 0) >= 1, e2)
        bak("okuyan süreç: env kökündeki yedekten geri yükleme bayt bayt aynı", o2.get("ayni") is True, e2)
    finally:
        shutil.rmtree(ilce, ignore_errors=True)


def uyari():
    print("— aynı disk uyarısı")
    surucu = os.path.splitdrive(KOK)[0]
    bak("proje sürücüsündeki yol: aynı disk + uyarı metni", yedek_kok.ayni_disk(os.path.join(KOK, "x"))
        and yedek_kok.uyari_metni(os.path.join(KOK, "x")) is not None)
    if surucu:
        baska = next(c for c in "ZYXWVUTSRQ" if c + ":" != surucu.upper()) + r":\yedek_yok"
        bak(f"başka sürücü harfi ({baska[:2]}): ayrı disk, uyarı yok", not yedek_kok.ayni_disk(baska)
            and yedek_kok.uyari_metni(baska) is None)
    akis = io.StringIO()
    yol = os.path.join(KOK, "_yedek_uyari_test_yok")
    yedek_kok.uyar(yol, akis)
    yedek_kok.uyar(yol, akis)
    bak("uyarı süreç başına bir kez", akis.getvalue().count("UYARI") == 1, akis.getvalue())


def ikinci_disk():
    print("— gerçek ikinci disk")
    surucu = os.path.splitdrive(KOK)[0].upper()
    diger = [f"{c}:" for c in string.ascii_uppercase if f"{c}:" != surucu and os.path.isdir(f"{c}:\\")]
    if not diger:
        print("  [SINANMADI] makinede ikinci yazılabilir sürücü yok; gerçek ikinci-disk yazımı ölçülmedi "
              "(yol kullanıcıdan gerekli). Mantık ayrı klasörle sınandı.")
    else:
        print(f"  [SINANMADI] başka sürücüler var ({', '.join(diger)}); kullanıcı onayı olmadan yazılmadı.")


def main():
    once = _canli_sha()
    tmp_ilce = tempfile.mkdtemp(prefix="yedek_ilce_")
    tmp_kok = tempfile.mkdtemp(prefix="yedek_kok_")
    try:
        varsayilan()
        ayri_kok(tmp_ilce, tmp_kok)
        web_kok(tmp_kok)
        surec_env(tmp_kok)
        uyari()
        ikinci_disk()
    finally:
        os.environ["YEDEK_KOK"] = ""
        shutil.rmtree(tmp_ilce, ignore_errors=True)
        shutil.rmtree(tmp_kok, ignore_errors=True)
    bak("canlı karar dosyaları SHA256 aynı", _canli_sha() == once)
    print(f"SONUÇ: yedek kökü {sum(SONUC)}/{len(SONUC)} geçti")
    return 0 if all(SONUC) else 1


if __name__ == "__main__":
    sys.exit(main())
