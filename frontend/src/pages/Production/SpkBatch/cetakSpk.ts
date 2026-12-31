import axiosInstance from '../../../utils/axiosConfig'
import { showError } from '../../../components/ui'
import { API, angka, persen, tgl, type SpkDetail } from './kit'

export const aman = (t: unknown) => String(t ?? '').replace(/[&<>"']/g, (c) => `&#${c.charCodeAt(0)};`)

export const GAYA = `@page{size:A4;margin:14mm}*{box-sizing:border-box}body{font:11px/1.45 Arial,sans-serif;color:#111;margin:0}
.spk{page-break-after:always}.spk:last-child{page-break-after:auto}h1{font-size:17px;margin:0}header{display:flex;justify-content:space-between;border-bottom:2px solid #111;padding-bottom:8px;margin-bottom:10px}
.info{display:grid;grid-template-columns:repeat(2,1fr);gap:3px 24px;margin-bottom:12px}.info div{display:flex;gap:8px}.info span{width:100px;color:#555;flex:none}
table{width:100%;border-collapse:collapse;margin-bottom:12px}th,td{border:1px solid #999;padding:4px 6px;text-align:left;vertical-align:top}th{background:#eee}.k{text-align:right;white-space:nowrap}
.ttd{display:grid;grid-template-columns:repeat(2,1fr);gap:40px;margin-top:24px;break-inside:avoid}.ttd div{border-top:1px solid #111;margin-top:60px;padding-top:4px}h2{font-size:12px;margin:0 0 4px}`

export function lembarSpk(d: SpkDetail, perusahaan: string) {
  const info = (a: string, b: string) => `<div><span>${a}</span><b>${b}</b></div>`
  const shift = d.isian.map((i) => `${i.shift} (${tgl(i.tanggal)})`).join(', ')
  const terencana = d.efisiensi_shift.flatMap((i) => i.downtime).filter((x) => x.kategori === 'Terencana').reduce((t, x) => t + Number(x.menit), 0)
  const total = d.efisiensi_shift.reduce((t, i) => t + i.downtime_menit, 0)
  const bahan = d.bahan.map((b) => `<tr><td>${aman(b.nama)}${b.tambahan ? ' (tambahan)' : ''}</td><td>${b.lots.map(aman).join('<br>') || '-'}</td>
    <td>${aman(b.uom)}</td><td class="k">${b.tambahan ? '-' : angka(b.teoritis)}</td><td class="k">${angka(b.aktual)}</td>
    <td class="k">${b.persen === null ? '-' : `${angka(b.waste)} (${persen(b.persen)})`}</td></tr>`).join('')
  const isian = d.isian.map((i) => `<tr><td>${tgl(i.tanggal)}</td><td>${i.shift}</td><td class="k">${angka(i.karton)}</td><td class="k">${angka(i.fg)}</td>
    <td>${aman(i.shift_leader || '-')}</td><td>${aman(i.operator || '-')}</td></tr>`).join('')
  const mesin = d.efisiensi_shift.map((i) => `<tr><td>${tgl(i.tanggal)}</td><td>${i.shift}</td><td class="k">${angka(i.output_mesin)}</td><td class="k">${persen(i.efisiensi)}</td>
    <td>${i.downtime.map((x) => `${aman(x.keterangan || x.kategori)} ${angka(Number(x.menit))} menit`).join('<br>') || '-'}</td></tr>`).join('')
  return `<section class="spk"><header><div><h1>Laporan WO</h1>${aman(perusahaan)}</div><div><b>${aman(d.nomor_spk)}</b><br>${aman(d.jenis_nama)}</div></header>
  <div class="info">${info('Produk', aman(d.product_name))}${info('SPK', aman(d.spk || '-'))}${info('Nomor batch / ED', `${aman(d.batch_number || '-')} / ${tgl(d.expiry_date)}`)}
  ${info('Mesin', aman(d.mesin || '-'))}${info('Shift', shift || '-')}
  ${info('Target', `${angka(d.target)} ${aman(d.uom)}`)}${info('Output FG', `${angka(d.fg)} ${aman(d.uom)}${d.target ? ` (${persen((d.fg / d.target) * 100)})` : ''}`)}
  ${info('Output mesin', d.efisiensi_shift.length ? `${angka(d.output_mesin)} ${aman(d.uom)}` : '-')}${info('Efisiensi', persen(d.efisiensi))}
  ${info('Downtime', `${angka(total)} menit (terencana ${angka(terencana)}, lainnya ${angka(total - terencana)})`)}${info('Status', d.tutup ? `Ditutup ${tgl(d.tutup.tanggal)}` : 'Belum ditutup')}</div>
  <h2>Hasil per shift</h2><table><tr><th>Tanggal</th><th>Shift</th><th>Karton</th><th>FG</th><th>Shift leader</th><th>Operator</th></tr>
  ${isian || '<tr><td colspan="6">Belum ada hasil</td></tr>'}</table>
  <h2>Efisiensi mesin</h2><table><tr><th>Tanggal</th><th>Shift</th><th>Output mesin</th><th>Efisiensi</th><th>Downtime</th></tr>
  ${mesin || '<tr><td colspan="5">Belum diisi</td></tr>'}</table>
  <h2>Pemakaian bahan</h2><table><tr><th>Bahan</th><th>Nomor lot</th><th>Satuan</th><th>Teoritis</th><th>Aktual</th><th>Waste</th></tr>
  ${bahan || '<tr><td colspan="6">Terisi setelah batch ditutup</td></tr>'}</table>
  <div class="ttd"><div>Dibuat, Admin Produksi<br>Nama dan tanggal</div><div>Diperiksa, Shift Leader<br>Nama dan tanggal</div></div></section>`
}

/** Buka jendela cetak A4, satu halaman per SPK. Jendelanya dibuka dulu supaya tidak diblokir. */
export async function cetakSpk(ids: number[]) {
  const w = window.open('', '_blank')
  if (!w) { showError('Jendela cetak diblokir browser. Izinkan pop-up untuk halaman ini.'); return }
  w.document.write('<p style="font-family:Arial;padding:24px">Menyiapkan laporan WO...</p>')
  try {
    const [pt, ...spk] = await Promise.all([
      axiosInstance.get('/api/settings/company/public').then((r) => r.data?.company?.name || r.data?.name || '').catch(() => ''),
      ...ids.map((id) => axiosInstance.get(`${API}/${id}`).then((r) => r.data as SpkDetail)),
    ])
    w.document.open()
    w.document.write(`<!doctype html><html lang="id"><head><meta charset="utf-8"><title>Laporan WO</title><style>${GAYA}</style></head><body>${spk.map((d) => lembarSpk(d as SpkDetail, pt as string)).join('')}</body></html>`)
    w.document.close()
    w.focus()
    w.print()
  } catch {
    w.close()
    showError('Laporan WO gagal disiapkan')
  }
}
