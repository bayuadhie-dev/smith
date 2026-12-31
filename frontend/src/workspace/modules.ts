export interface ModuleDef {
  id: string
  label: string
  prefixes: string[]
}

// Modules that get a top-level workspace tab; every other /app/* page renders normally.
export const MODULES: ModuleDef[] = [
  { id: 'finance', label: 'Finance', prefixes: ['/app/finance', '/app/accounting'] },
  { id: 'sales', label: 'Sales', prefixes: ['/app/sales', '/app/returns'] },
  { id: 'purchasing', label: 'Purchasing', prefixes: ['/app/purchasing'] },
  { id: 'production', label: 'Production', prefixes: ['/app/production', '/app/mrp', '/app/oee', '/app/waste'] },
  { id: 'warehouse', label: 'Warehouse', prefixes: ['/app/warehouse', '/app/wms'] },
  { id: 'hr', label: 'Human Resources', prefixes: ['/app/hr'] },
  { id: 'quality', label: 'Quality', prefixes: ['/app/quality', '/app/quality-enhanced'] },
  { id: 'maintenance', label: 'Maintenance', prefixes: ['/app/maintenance', '/app/assets'] },
  { id: 'products', label: 'Products', prefixes: ['/app/products', '/app/master-data', '/app/rnd'] },
  { id: 'shipping', label: 'Shipping', prefixes: ['/app/shipping'] },
  { id: 'settings', label: 'Settings', prefixes: ['/app/settings', '/app/imports'] },
]

export const MAX_TABS_PER_MODULE = Number.POSITIVE_INFINITY

export function moduleForPath(pathname: string): ModuleDef | null {
  return MODULES.find((m) => m.prefixes.some((p) => pathname === p || pathname.startsWith(p + '/'))) || null
}

export function moduleById(id: string): ModuleDef | undefined {
  return MODULES.find((m) => m.id === id)
}

export function splitPath(path: string): { pathname: string; search: string } {
  const q = path.indexOf('?')
  const h = path.indexOf('#')
  const end = h >= 0 ? h : path.length
  return q >= 0 && q < end ? { pathname: path.slice(0, q), search: path.slice(q, end) } : { pathname: path.slice(0, end), search: '' }
}

const SEGMENT_WORDS: Record<string, string> = {
  new: 'Baru', edit: 'Ubah', create: 'Baru',
  'petty-cash': 'Kas Kecil', 'inventory-mutation': 'Nilai Persediaan',
  'inventory-by-warehouse': 'Kuantitas per Gudang', 'bank-transfers': 'Transfer Kas/Bank',
  rolls: 'Roll Spunlace',
  'shipping/orders': 'Surat Jalan',
  'from-qc': 'Dari QC', scheduler: 'Penjadwalan',
  custom: 'Perancang Laporan', 'advanced-builder': 'Perancang Lanjutan',
  'production-by-product': 'Produksi per Produk', settings: 'Pengaturan', pengguna: 'Pengguna', 'akses-grup': 'Akses Grup',
  'audit-trail': 'Jejak Audit', 'backup-restore': 'Cadangkan & Pulihkan',
  'system-health': 'Kesehatan Sistem', 'system-config': 'Pengaturan Lanjutan',
  'account-preferences': 'Preferensi Akun', 'kpi-targets': 'Target KPI', returns: 'Retur', 'production-monitoring': 'Monitoring Produksi', 'factory-layout': 'Denah Pabrik', request: 'Permintaan', 'parts-requests': 'Permintaan Suku Cadang',
  // Judul tab yang kalau tidak dipetakan muncul dalam bahasa Inggris.
  orders: 'Pesanan', tracking: 'Pelacakan', providers: 'Ekspedisi',
  calculator: 'Kalkulator', reports: 'Laporan', records: 'Catatan',
  schedules: 'Jadwal', analytics: 'Analitik', 'spare-parts': 'Suku Cadang',
  'spare-part-requests': 'Permintaan Suku Cadang', 'machine-parts': 'Suku Cadang Mesin',
  'checklist-ng': 'Temuan NG', assets: 'Aset', depreciation: 'Penyusutan',
  'functional-locations': 'Lokasi Fungsional', products: 'Produk',
  categories: 'Kategori', lifecycle: 'Daur Hidup', list: 'Daftar',
  rnd: 'R&D', projects: 'Proyek', approvals: 'Persetujuan', imports: 'Impor & Ekspor', spc: 'SPC',
  'work-center': 'Pusat Kerja', 'job-costs': 'Job Costing', 'wip-analytics': 'Analitik WIP',
  wip: 'WIP', mrp: 'MRP', converting: 'Converting',
  documents: 'Dokumen', templates: 'Template', generate: 'Buat Dokumen',
  manual: 'Panduan', faq: 'Tanya Jawab', approval: 'Persetujuan',
  waste: 'Limbah', notifications: 'Notifikasi',
  profile: 'Profil', search: 'Pencarian', ews: 'Peringatan Dini',
}

// Fallback tab title when nothing was clicked (e.g. a deep link): "penerimaan-penjualan" -> "Penerimaan Penjualan".
export function pathLabel(path: string): string {
  const { pathname } = splitPath(path)
  const parts = pathname.split('/').filter(Boolean).slice(1) // drop "app"
  const named = parts.filter((p) => !/^\d+$/.test(p))
  const last = named[named.length - 1] || parts[0] || 'Halaman'
  // Satu kata terakhir kadang ambigu ("orders" ada di pembelian, penjualan,
  // dan pengiriman), jadi pasangan dua segmen diperiksa lebih dulu.
  const pair = named.length >= 2 ? `${named[named.length - 2]}/${last}` : ''
  const word = SEGMENT_WORDS[pair] || SEGMENT_WORDS[last]
    || last.replace(/[-_]/g, ' ').replace(/\b\w/g, (c) => c.toUpperCase())
  const hasId = parts.some((p) => /^\d+$/.test(p))
  if (hasId && !SEGMENT_WORDS[last]) return `${word} #${parts.find((p) => /^\d+$/.test(p))}`
  if (hasId) return `${named[named.length - 2] ? named[named.length - 2].replace(/[-_]/g, ' ').replace(/\b\w/g, (c) => c.toUpperCase()) : ''} ${word}`.trim()
  return word
}

export function isFormPath(pathname: string): boolean {
  return /\/(new|edit|create|input)(\/|$)/.test(pathname)
}
