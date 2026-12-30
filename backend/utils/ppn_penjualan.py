"""How a sales document treats PPN: added to the price, already in it, or none.

The typed unit price is always kept as is. With 'include' the DPP and PPN are
taken out of the line total, so the total stays exactly quantity x price.
"""
EXCLUDE, INCLUDE, NONE = 'exclude', 'include', 'none'
TARIF_UMUM = 11.0


def baca_mode(nilai, bawaan=EXCLUDE):
    """Validated mode; blank means `bawaan` (documents saved before this choice are 'exclude')."""
    mode = (str(nilai).strip().lower() if nilai else '') or bawaan or EXCLUDE
    if mode not in (EXCLUDE, INCLUDE, NONE):
        raise ValueError('Pilihan PPN tidak dikenal')
    return mode


def pecah(kotor, diskon_persen, tarif, mode):
    """(bruto, diskon, dpp, ppn) of one line, all before PPN except `ppn` itself."""
    kotor, tarif = float(kotor or 0), float(tarif or 0)
    bagian = 1 - float(diskon_persen or 0) / 100
    if mode == INCLUDE and tarif:
        total = round(kotor * bagian, 2)
        ppn = round(total * tarif / (100 + tarif), 2)
        dpp = round(total - ppn, 2)
        bruto = dpp if bagian == 1 else round(kotor * 100 / (100 + tarif), 2)
        return bruto, round(bruto - dpp, 2), dpp, ppn
    diskon = kotor * (float(diskon_persen or 0) / 100)
    dpp = kotor - diskon
    return kotor, diskon, dpp, 0.0 if mode == NONE else dpp * (tarif / 100)


def bruto_baris_faktur(item, inv):
    """Invoice line before discount and before PPN, whatever way the price was typed."""
    kotor = float(item.quantity or 0) * float(item.unit_price or 0)
    if getattr(inv, 'tax_mode', None) != INCLUDE:
        return kotor
    dpp, ppn = float(item.total_amount or 0), float(item.tax_amount or 0)
    return round(kotor * dpp / (dpp + ppn), 2) if dpp + ppn else kotor
