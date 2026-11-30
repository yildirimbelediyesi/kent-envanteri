# -*- coding: utf-8 -*-
r"""DIZIN.md güncellik testi: git'te izlenen her kök .py dosyası docs/DIZIN.md'de anılıyor mu?
Yeni betik eklenip haritaya yazılmazsa FAIL (harita eskimesin). Çalıştır: python tests/dizin_test.py"""
import os
import subprocess
import sys

KOK = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
try:
    izl = subprocess.run(["git", "ls-files", "-z"], cwd=KOK, capture_output=True, check=True).stdout.decode("utf-8", "replace").split("\0")
except (OSError, subprocess.CalledProcessError):
    print("SONUÇ: dizin SKIP (git yok)"); sys.exit(0)
kok_py = sorted(p for p in izl if p.endswith(".py") and "/" not in p)
metin = open(os.path.join(KOK, "docs", "DIZIN.md"), encoding="utf-8").read()
eksik = [p for p in kok_py if p not in metin and p[:-3] not in metin]
if eksik:
    print("FAIL: docs/DIZIN.md'de anılmayan kök dosyalar:", ", ".join(eksik)); sys.exit(1)
print(f"SONUÇ: dizin haritası {len(kok_py)} kök .py dosyasını kapsıyor")
