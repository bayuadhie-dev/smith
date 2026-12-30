import { aman } from '../SpkBatch/cetakSpk'
import { angka, persen, tgl } from '../SpkBatch/kit'
import { KELOMPOK, OUTPUT, troublePerBagian, type Laporan } from './kit'

const GAYA = `@page{size:A4 landscape;margin:11mm}*{box-sizing:border-box}body{font:10.5px/1.4 Arial,sans-serif;color:#111;margin:0}
header{display:flex;justify-content:space-between;align-items:flex-end;border-bottom:2px solid #111;padding-bottom:7px;margin-bottom:10px}h1{font-size:17px;margin:0}h2{font-size:12.5px;margin:14px 0 5px}
table{width:100%;border-collapse:collapse}thead{display:table-header-group}tr{break-inside:avoid}th,td{border:1px solid #999;padding:4px 6px;text-align:left;vertical-align:top}th{background:#eee}
.k{text-align:right;white-space:nowrap}.m{color:#b3401b;font-weight:bold}p{margin:6px 0 0;color:#444}`

/** The sheet the president director reads: result, waste and trouble on A4 landscape. */
export function lembarLaporan(rows: Laporan[], dari: string, sampai: string, batas: number, perusahaan: string) {
  const banyakHari = dari !== sampai
  const sel = (r: Laporan) => KELOMPOK.map(({ kode }) => {
    const b = r.bahan[kode]
    return `<td class="k">${b.konsumsi === null ? '-' : `${angka(b.konsumsi, 2)} ${aman(b.satuan)}`}</td><td class="k ${b.persen !== null && b.persen > batas ? 'm' : ''}">${persen(b.persen)}</td>`
  }).join('')
  const hasil = rows.map((r) => `<tr>${banyakHari ? `<td>${tgl(r.tanggal)}</td>` : ''}<td>${aman(r.mesin)}</td><td>${r.shift}</td><td>${aman(r.produk)}</td><td>${aman(r.operator || '-')}</td><td>${aman(r.mtc || '-')}</td>
    ${OUTPUT.map(({ kode }) => `<td class="k">${angka(r[kode], 2)}</td>`).join('')}${sel(r)}<td class="k">${angka(r.trouble_menit)}</td></tr>`).join('')
  const trouble = rows.flatMap((r) => r.trouble.map((t) => ({ r, t }))).sort((a, b) => (b.t.menit || 0) - (a.t.menit || 0))
  return `<header><div><h1>Laporan Harian Produksi</h1>${aman(perusahaan)}</div><b>${tgl(dari)}${banyakHari ? ` sampai ${tgl(sampai)}` : ''}</b></header>
  <h2>Hasil dan waste per mesin</h2><table><thead><tr>${banyakHari ? '<th>Tanggal</th>' : ''}<th>Mesin</th><th>Shift</th><th>Produk</th><th>Operator</th><th>MTC</th>${OUTPUT.map((o) => `<th>${o.label}</th>`).join('')}${KELOMPOK.map((k) => `<th>${k.label}</th><th>Waste</th>`).join('')}<th>Trouble (menit)</th></tr></thead><tbody>${hasil}</tbody></table>
  <p>Waste = konsumsi dikurangi kebutuhan menurut BOM untuk Grade A. Merah = di atas ${angka(batas)}%. Tanda "-" = konsumsi belum diisi atau BOM belum ada.</p>
  <h2>Trouble</h2>${trouble.length ? `<table><thead><tr>${banyakHari ? '<th>Tanggal</th>' : ''}<th>Mesin</th><th>Shift</th><th>Waktu</th><th>Menit</th><th>Issue</th><th>PIC (bagian)</th></tr></thead><tbody>${trouble.map(({ r, t }) => `<tr>${banyakHari ? `<td>${tgl(r.tanggal)}</td>` : ''}<td>${aman(r.mesin)}</td><td>${r.shift}</td><td>${t.awal} - ${t.akhir}</td><td class="k">${angka(t.menit)}</td><td>${aman(t.issue)}</td><td>${aman(t.bagian)}</td></tr>`).join('')}</tbody></table>
  <p><b>Per bagian:</b> ${troublePerBagian(rows).map(([b, m]) => `${aman(b)} ${angka(m)} menit`).join(', ')}</p>` : '<p>Tidak ada trouble.</p>'}`
}

export const halamanCetak = (isi: string) => `<!doctype html><html lang="id"><head><meta charset="utf-8"><title>Laporan Harian Produksi</title><style>${GAYA}</style></head><body>${isi}</body></html>`
