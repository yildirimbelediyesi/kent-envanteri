r"""İçe aktarma duman testi: çekirdek modüller içe aktarılabiliyor ve tüm .py dosyaları sözdizimsel olarak geçerli mi.

Çalıştır: python tests/import_test.py
- Çekirdek modüller ayrı alt süreçte, temiz sys.argv ile içe aktarılır (içe aktarma anında çökme = FAIL).
- Üçüncü taraf eksikliği (ultralytics, pycolmap vb. C:\yv ortamında) FAIL değil, SKIP sayılır.
- Diğer .py dosyaları yalnız derlenir (çalıştırılmaz): sözdizimi hatası = FAIL.
"""
import ast
import glob
import os
import subprocess
import sys

KOK = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
CEKIRDEK = ["isletme_hat", "isletme_hakem", "dukkan_oku", "dukkan_teyit", "envanter_kontrol", "envanter_cikti",
            "postgis_aktar", "karar_deposu", "cikti_kapisi", "ilce_ayar", "kontrol_sayfa", "envanter", "net_kirp",
            "pano_bakis", "ad_duzeltme_test", "kapi_test", "yan_dukkan", "otomatik_suzme"]
YEREL = {os.path.splitext(os.path.basename(f))[0] for f in glob.glob(os.path.join(KOK, "*.py"))}


def calistir():
    hata, atla, gecti = [], [], 0
    for m in CEKIRDEK:
        if m not in YEREL:
            continue
        kod = f"import sys; sys.argv=['x']; sys.path.insert(0, r'{KOK}'); import {m}"
        r = subprocess.run([sys.executable, "-c", kod], cwd=KOK, capture_output=True, text=True,
                           encoding="utf-8", errors="replace", env={**os.environ, "PYTHONIOENCODING": "utf-8"})
        if r.returncode == 0:
            gecti += 1
            continue
        son = (r.stderr.strip().splitlines() or [""])[-1]
        if "ModuleNotFoundError" in son and not any(f"'{y}'" in son for y in YEREL):
            atla.append((m, son))
        else:
            hata.append((m, son))
    sozdizim = []
    for f in sorted(glob.glob(os.path.join(KOK, "*.py"))):
        try:
            ast.parse(open(f, encoding="utf-8").read(), f)
        except SyntaxError as e:
            sozdizim.append((os.path.basename(f), str(e)))
    return gecti, atla, hata, sozdizim


if __name__ == "__main__":
    g, a, h, s = calistir()
    for m, e in a:
        print(f"  [SKIP] {m}: {e}")
    for m, e in h:
        print(f"  [FAIL] {m}: {e}")
    for f, e in s:
        print(f"  [FAIL] sözdizimi {f}: {e}")
    print(f"SONUÇ: içe aktarma {g} geçti, {len(a)} atlandı, {len(h)} hata; sözdizimi hatası {len(s)}")
    sys.exit(1 if (h or s) else 0)
