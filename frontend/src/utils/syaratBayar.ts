/** Syarat pembayaran faktur penjualan dan jumlah harinya. */
export const SYARAT_BAYAR: Record<string, { label: string; hari: number }> = {
  due_on_receipt: { label: 'COD / Tunai saat diterima', hari: 0 },
  net_7: { label: 'NET 7', hari: 7 },
  net_15: { label: 'NET 15', hari: 15 },
  net_30: { label: 'NET 30', hari: 30 },
  net_45: { label: 'NET 45', hari: 45 },
  net_60: { label: 'NET 60', hari: 60 },
  net_90: { label: 'NET 90', hari: 90 },
}

/** Tanggal (YYYY-MM-DD) ditambah sekian hari, tanpa terpengaruh zona waktu. */
export const tambahHari = (tanggal: string, hari: number) => {
  const d = new Date(`${tanggal}T00:00:00Z`)
  if (Number.isNaN(d.getTime())) return ''
  d.setUTCDate(d.getUTCDate() + hari)
  return d.toISOString().slice(0, 10)
}

export const jatuhTempoDari = (tanggal: string, syarat: string) =>
  tanggal && SYARAT_BAYAR[syarat] ? tambahHari(tanggal, SYARAT_BAYAR[syarat].hari) : ''

/** Kode syarat dari jumlah hari di master pelanggan; '' kalau harinya tidak ada di daftar. 0 hari = COD. */
export const syaratDariHari = (hari?: number | null) =>
  hari == null ? '' : Object.keys(SYARAT_BAYAR).find((k) => SYARAT_BAYAR[k].hari === Number(hari)) || ''

/** Tulisan TOP pelanggan. 0 hari adalah COD, bukan "belum diisi". */
export const labelHari = (hari?: number | null) =>
  hari == null ? 'Belum diisi' : Number(hari) === 0 ? 'COD' : `${hari} hari`
