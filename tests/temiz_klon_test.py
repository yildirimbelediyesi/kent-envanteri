# -*- coding: utf-8 -*-
r"""Temiz klon testi (2026-11-30): depodaki (git'te izlenen) .py dosyalarının içe aktardığı ya da adıyla
çalıştırdığı YEREL modüllerin hepsi de git'te izleniyor mu?

Neden: `.gitignore` kuralları (ör. eski genel `*_test.py`) bir modülü diskte bırakıp depodan düşürebilir;
yerel makinede her şey çalışır, temiz klonda `ModuleNotFoundError` çıkar. Bu test onu yakalar.

Çalıştır: python tests/temiz_klon_test.py
- İzlenen her .py (kök, arac/, tests/) ast ile taranır: `import x`, `from x import y`, işlev içi içe aktarmalar,
  `importlib.import_module("x")` ve "x.py" biçimli dize sabitleri (envanter.py'nin adım dosyaları gibi).
- "Yerel" = kökte ya da içe aktaranın kendi klasöründe `x.py` olarak duran dosya.
- Yerel ama `git ls-files` listesinde olmayan her başvuru FAIL. git yoksa SKIP (çıkış 0).
"""
import ast
import os
import subprocess
import sys

KOK = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


def izlenenler():
    try:
        r = subprocess.run(["git", "ls-files", "-z"], cwd=KOK, capture_output=True, check=True)
    except (OSError, subprocess.CalledProcessError):
        return None
    return {p.replace("\\", "/") for p in r.stdout.decode("utf-8", "replace").split("\0") if p}


def basvurular(yol):
    """Dosyanın içe aktardığı / dize olarak andığı modül adları (yalnız ilk bileşen)."""
    with open(yol, encoding="utf-8") as f:
        agac = ast.parse(f.read(), yol)
    adlar = set()
    for d in ast.walk(agac):
        if isinstance(d, ast.Import):
            adlar.update(a.name.split(".")[0] for a in d.names)
        elif isinstance(d, ast.ImportFrom) and d.module and d.level == 0:
            adlar.add(d.module.split(".")[0])
        elif (isinstance(d, ast.Call) and getattr(d.func, "attr", getattr(d.func, "id", "")) == "import_module"
              and d.args and isinstance(d.args[0], ast.Constant) and isinstance(d.args[0].value, str)):
            adlar.add(d.args[0].value.split(".")[0])
        elif isinstance(d, ast.Constant) and isinstance(d.value, str) and d.value.endswith(".py") \
                and len(d.value) < 120 and "\n" not in d.value:
            adlar.add(("DOSYA", d.value.replace("\\", "/")))
    return adlar


def denetle():
    izli = izlenenler()
    if izli is None:
        return None, []
    taranan = sorted(p for p in izli if p.endswith(".py") and ("/" not in p or p.split("/")[0] in ("arac", "tests")))
    eksik = []
    for p in taranan:
        tam = os.path.join(KOK, p)
        if not os.path.exists(tam):
            continue
        klasor = os.path.dirname(p)
        for b in basvurular(tam):
            if isinstance(b, tuple):  # "x.py" dize sabiti: kökte ya da yanında var olan dosyaysa izlenmeli
                adaylar = [b[1]] + ([f"{klasor}/{b[1]}"] if klasor else [])
            else:
                adaylar = [f"{b}.py"] + ([f"{klasor}/{b}.py"] if klasor else [])
            for a in adaylar:
                if os.path.isfile(os.path.join(KOK, a)) and a not in izli:
                    eksik.append((p, a))
    return len(taranan), sorted(set(eksik))


if __name__ == "__main__":
    n, eksik = denetle()
    if n is None:
        print("SONUÇ: SKIP — git yok ya da depo değil")
        sys.exit(0)
    for p, a in eksik:
        print(f"  [FAIL] {p} -> {a} git'te izlenmiyor (temiz klonda eksik olur)")
    print(f"SONUÇ: temiz klon {n} izlenen .py tarandı, izlenmeyen yerel başvuru {len(eksik)}")
    sys.exit(1 if eksik else 0)
