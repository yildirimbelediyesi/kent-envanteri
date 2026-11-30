# -*- coding: utf-8 -*-
r"""Canlı çalışma klasörlerinin yolu (2026-11-30). Yalnız stdlib: sistem Python'u ve C:\yv ortamı içe aktarabilir.

Eski çalışmalar (yildirim, eflak, eflak_tam) _canli\ altından _arsiv\canli_eski\ altına taşındı (silinmedi);
web "çalışma" listesi artık yalnız _canli\ altındaki aktif çalışmaları gösterir. Önbellekler yerinde kaldı:
_canli\mly_kareler (canli_hat panorama önbelleği, ~565 MB) ve _canli\adres.json (canli_zenginlestir adres
önbelleği) taşınırsa ilk çalıştırmada yeniden indirilirdi.

calisma("ad"): _canli\<ad> varsa o; yoksa _arsiv\canli_eski\<ad> varsa o; ikisi de yoksa _canli\<ad> (yeni çalışma).
"""
import os

KOK = os.path.dirname(os.path.abspath(__file__))
CANLI = os.path.join(KOK, "_canli")                          # aktif çalışmalar + önbellekler
ESKI = os.path.join(KOK, "_arsiv", "canli_eski")             # arşivlenmiş eski çalışmalar
MLY_KARELER = os.path.join(CANLI, "mly_kareler")             # canli_hat panorama önbelleği (yerinde)
ADRES_ONBELLEK = os.path.join(CANLI, "adres.json")           # canli_zenginlestir adres önbelleği (yerinde)
ESKI_ADLAR = ("yildirim", "eflak", "eflak_tam")


def calisma(ad):
    """Çalışma klasörünün mutlak yolu (aktif ya da arşiv)."""
    aktif = os.path.join(CANLI, ad)
    if os.path.isdir(aktif):
        return aktif
    arsiv = os.path.join(ESKI, ad)
    return arsiv if os.path.isdir(arsiv) else aktif


if __name__ == "__main__":
    for a in ESKI_ADLAR + ("yildirim_v2",):
        print(f"{a:<12} {calisma(a)}")
    print(f"{'mly_kareler':<12} {MLY_KARELER}\n{'adres.json':<12} {ADRES_ONBELLEK}")
