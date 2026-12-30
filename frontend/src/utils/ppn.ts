/** How a sales document treats PPN. Mirrors backend/utils/ppn_penjualan.py; the server's figures are final. */
export type ModePpn = 'exclude' | 'include' | 'none'

/** Same as PPN_RATE_MAP in backend/utils/tax_helpers.py. */
export const TARIF_KODE_PPN: Record<string, number> = { Y: 11, A: 1.1, B: 1.2, L: 12 }

const bulat = (n: number) => Math.round((n + Number.EPSILON) * 100) / 100

/** Splits one line (qty x typed price) into its value before discount, discount, DPP and PPN. */
export function pecahPpn(kotor: number, diskonPersen: number, tarif: number, mode: ModePpn) {
  const bagian = 1 - (diskonPersen || 0) / 100
  if (mode === 'include' && tarif) {
    const total = bulat(kotor * bagian)
    const ppn = bulat((total * tarif) / (100 + tarif))
    const dpp = bulat(total - ppn)
    const bruto = bagian === 1 ? dpp : bulat((kotor * 100) / (100 + tarif))
    return { bruto, diskon: bulat(bruto - dpp), dpp, ppn }
  }
  const diskon = kotor * (1 - bagian)
  const dpp = kotor - diskon
  return { bruto: kotor, diskon, dpp, ppn: mode === 'none' ? 0 : dpp * (tarif / 100) }
}
