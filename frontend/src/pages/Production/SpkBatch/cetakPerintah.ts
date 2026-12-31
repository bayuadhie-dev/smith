import axiosInstance from '../../../utils/axiosConfig'
import { showError } from '../../../components/ui'
import { GAYA, aman } from './cetakSpk'
import { angka, tgl } from './kit'
import type { SpkIndukDetail } from './spkKit'

export function lembarPerintah(d: SpkIndukDetail, perusahaan: string) {
  const info = (a: string, b: string) => `<div><span>${a}</span><b>${b}</b></div>`
  const wo = d.wo.filter((w) => w.status !== 'dibatalkan').map((w) => `<tr><td>${aman(w.nomor_spk)}</td><td>${tgl(w.tanggal)}</td><td>${aman(w.mesin || '-')}</td><td class="k">${angka(w.karton)}</td><td class="k">${angka(w.target)}</td><td>${aman(w.batch_number || '')}</td></tr>`).join('')
  const bahan = d.bahan.map((b) => `<tr><td>${aman(b.kode)}</td><td>${aman(b.nama)}</td><td class="k">${angka(b.butuh, 2)}</td><td>${aman(b.uom)}</td></tr>`).join('')
  return `<section class="spk"><header><div><h1>Surat Perintah Kerja</h1>${aman(perusahaan)}</div><div><b>${aman(d.nomor)}</b><br>${aman(d.jenis_nama)}</div></header>
  <div class="info">${info('Barang', aman(d.product_name))}${info('Kode', aman(d.product_code))}${info('Jumlah', d.quantity ? `${angka(d.quantity)} ${aman(d.uom)}` : '-')}${info('BOM', aman(d.bom))}
  ${info('Jadwal', `${tgl(d.mulai)} sampai ${tgl(d.selesai)}`)}${info('Mesin utama', aman(d.mesin || '-'))}${info('Bagian', aman(d.bagian))}${info('Asal', aman(d.asal.join(', ') || '-'))}</div>
  ${d.catatan ? `<p>Catatan: ${aman(d.catatan)}</p>` : ''}
  <h2>WO (satu WO satu batch)</h2><table><tr><th>Nomor WO</th><th>Rencana</th><th>Mesin</th><th>Karton</th><th>Target (${aman(d.uom)})</th><th>Nomor batch</th></tr>${wo || '<tr><td colspan="6">WO belum dibuat</td></tr>'}</table>
  <h2>Kebutuhan bahan</h2><table><tr><th>Kode</th><th>Bahan</th><th>Jumlah</th><th>Satuan</th></tr>${bahan || '<tr><td colspan="4">Tidak ada bahan dari BOM</td></tr>'}</table>
  <div class="ttd"><div>Dibuat, PPIC<br>Nama dan tanggal</div><div>Diterima, Produksi<br>Nama dan tanggal</div></div></section>`
}

export async function cetakPerintah(d: SpkIndukDetail) {
  const w = window.open('', '_blank')
  if (!w) { showError('Jendela cetak diblokir browser. Izinkan pop-up untuk halaman ini.'); return }
  const pt = await axiosInstance.get('/api/settings/company/public').then((r) => r.data?.company?.name || r.data?.name || '').catch(() => '')
  w.document.write(`<!doctype html><html lang="id"><head><meta charset="utf-8"><title>${aman(d.nomor)}</title><style>${GAYA}</style></head><body>${lembarPerintah(d, pt)}</body></html>`)
  w.document.close()
  w.focus()
  w.print()
}
