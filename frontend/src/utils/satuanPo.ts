// The order is written in the purchase unit (60 ROLL), stock in the item's base
// unit (PCS). Both spellings of a unit must find the same conversion.
export type OpsiSatuan = { code: string; factor: number }

const SAMA = [['PCS', 'PC', 'PIECE'], ['PCK', 'PACK', 'PAK', 'PACKAG', 'PACKAGE'], ['ROL', 'ROLL']]

export const satuanSama = (a?: string | null, b?: string | null) => {
  const x = (a || '').trim().toUpperCase()
  const y = (b || '').trim().toUpperCase()
  return x === y || SAMA.some((g) => g.includes(x) && g.includes(y))
}

export const cariOpsi = (opsi: OpsiSatuan[] | undefined, satuan?: string | null) =>
  opsi?.find((o) => o.code === satuan) || opsi?.find((o) => satuanSama(o.code, satuan))

/** Base units in one `satuan`; 1 when the item has no conversion for it. */
export const faktorSatuan = (opsi: OpsiSatuan[] | undefined, satuan?: string | null) => cariOpsi(opsi, satuan)?.factor || 1
