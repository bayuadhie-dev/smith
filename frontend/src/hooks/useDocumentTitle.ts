import { useEffect } from 'react'
import { useLocation } from 'react-router-dom'
import { useGetCompanyPublicQuery } from '../services/api'

const ROUTE_TITLES: Record<string, string> = {
  '/app/dashboard': 'Dashboard',
  '/app/production/work-orders': 'SPK',
  '/app/production/laporan-harian/isi': 'Isi Laporan Harian Produksi',
  '/app/production/laporan-harian': 'Laporan Harian Produksi',
  '/app/production/rencana-bulanan': 'Rencana Bulanan',
  '/app/production/spk/baru': 'Buat SPK',
  '/app/production/spk/setelan': 'Setelan Produksi',
  '/app/production/spk/laporan': 'Laporan Konfirmasi WO',
  '/app/production/spk': 'SPK',
  '/app/production/wo': 'WO dan Batch',
  '/app/production/efisiensi-mesin': 'Efisiensi Mesin',
  '/app/warehouse/terima-barang-jadi': 'Terima Barang Jadi',
  '/app/quality/batch-masuk': 'Batch Barang Masuk',
  '/app/quality/release-batch': 'Release Barang Jadi',
  '/app/production/input': 'Input Produksi',
  '/app/production/daily-controller': 'Daily Controller',
  '/app/production/live-monitoring': 'Live Monitoring',
  '/app/production/packing-list': 'Packing List',
  '/app/production/wip-stock': 'WIP Stock',
  '/app/oee': 'OEE Dashboard',
  '/app/oee/enhanced': 'OEE Enhanced',
  '/app/quality': 'Quality Control',
  '/app/quality/inspections': 'QC Inspections',
  '/app/quality/packing-list': 'QC Packing List',
  '/app/products/dashboard': 'Dashboard Produk',
  '/app/products/analytics': 'Analitik Produk',
  '/app/products/lifecycle': 'Daur Hidup Produk',
  '/app/products/categories': 'Kategori Produk',
  '/app/products/bom': 'BOM (Bill of Materials)',
  '/app/products/boms': 'BOM (Bill of Materials)',
  '/app/products/list': 'Daftar Produk',
  '/app/products': 'Produk',
  '/app/executive/production-monitoring': 'Monitoring Produksi',
  '/app/executive/factory-layout': 'Denah Pabrik',
  '/app/returns': 'Retur',
  '/app/maintenance/records': 'Catatan Perawatan',
  '/app/maintenance/schedules': 'Jadwal Perawatan',
  '/app/maintenance/spare-parts': 'Gudang Suku Cadang',
  '/app/maintenance/spare-part-requests': 'Permintaan Suku Cadang',
  '/app/maintenance/machine-parts': 'Suku Cadang per Mesin',
  '/app/maintenance/analytics': 'Analitik Perawatan',
  '/app/maintenance': 'Perawatan',
  '/app/shipping/orders': 'Surat Jalan',
  '/app/shipping/tracking': 'Pelacakan Kiriman',
  '/app/shipping/providers': 'Ekspedisi',
  '/app/shipping/cetak-ulang': 'Persetujuan Surat Jalan',
  '/app/shipping/calculator': 'Kalkulator Ongkos',
  '/app/shipping/reports': 'Laporan Pengiriman',
  '/app/shipping': 'Pengiriman',
  '/app/assets/list': 'Daftar Aset',
  '/app/assets/depreciation': 'Laporan Penyusutan',
  '/app/assets/spare-parts': 'Suku Cadang',
  '/app/assets/functional-locations': 'Lokasi Fungsional',
  '/app/assets': 'Aset',
  '/app/inventory': 'Inventory',
  '/app/inventory/products': 'Products',
  '/app/inventory/materials': 'Materials',
  '/app/warehouse': 'Inventory',
  '/app/warehouse/transfers': 'Pemindahan & Penerimaan Barang',
  '/app/warehouse/zones': 'Master Gudang',
  '/app/warehouse/locations': 'Lokasi Gudang',
  '/app/warehouse/movements': 'Mutasi Stok',
  '/app/warehouse/adjustments': 'Penyesuaian Stok',
  '/app/warehouse/finished-goods': 'Finished Goods',
  '/app/purchasing': 'Purchasing',
  '/app/purchasing/orders': 'Purchase Orders',
  '/app/purchasing/suppliers': 'Suppliers',
  '/app/sales': 'Sales',
  '/app/sales/orders': 'Sales Orders',
  '/app/sales/customers': 'Customers',
  '/app/hr': 'HR',
  '/app/hr/employees': 'Employees',
  '/app/hr/attendance': 'Attendance',
  '/app/hr/payroll': 'Payroll',
  '/app/finance/bank-transfers': 'Transfer Kas/Bank',
  '/app/production/rolls': 'Roll Spunlace',
  '/app/settings/pengguna': 'Pengguna',
  '/app/settings/akses-grup': 'Akses Grup',
  '/app/settings/audit-trail': 'Jejak Audit',
  '/app/settings/backup-restore': 'Cadangkan & Pulihkan',
  '/app/settings/system-health': 'Kesehatan Sistem',
  '/app/settings/system-config': 'Pengaturan Lanjutan',
  '/app/settings/account-preferences': 'Preferensi Akun',
  '/app/settings/email': 'Pengaturan Email',
  '/app/settings/kpi-targets': 'Target KPI',
  '/app/settings/factory-layout': 'Denah Pabrik',
  '/app/reports/scheduler': 'Penjadwalan Laporan',
  '/app/reports/custom': 'Perancang Laporan',
  '/app/reports/advanced-builder': 'Perancang Laporan Lanjutan',
  '/app/reports/executive': 'Dashboard Eksekutif',
  '/app/reports/production-by-product': 'Produksi per Produk',
  '/app/reports': 'Laporan',
  '/app/settings': 'Pengaturan',
  '/app/users': 'Manajemen Pengguna',
  '/app/rnd': 'R&D',
  '/app/documents': 'Dokumen',
  '/app/approval': 'Persetujuan',
  '/app/manual': 'Panduan',
  '/app/faq': 'Tanya Jawab',
  '/app/dcc': 'Pusat Kendali Dokumen',
  '/app/notifications': 'Notifikasi',
  '/app/profile': 'Profil',
  '/app/search': 'Pencarian',
  '/app/ews': 'Peringatan Dini',
  '/app/waste': 'Manajemen Limbah',
  '/app/tv-display': 'Layar TV',
  '/app/imports': 'Impor & Ekspor Data',
  '/app/master-data': 'Master Data',
  '/app/integrations/accurate': 'Integrasi Accurate',
  '/public/pengawasan-ethanol': 'Kartu Pengawasan Ethanol',
}

/** Potongan alamat yang tidak boleh jadi judul tab.
 *
 * Judul tab ikut tersimpan di riwayat browser dan terbaca di tiap tangkapan
 * layar. Halaman pengawasan Bea Cukai dibuka lewat tautan yang tokennya ADA DI
 * ALAMAT - tanpa penjaga ini, tokennya terpampang di judul tab (ketahuan
 * 2026-11-26). Potongan yang panjang dan acak tidak pernah jadi judul.
 */
const rahasia = (bagian: string) => bagian.length > 20 && /[A-Z]/.test(bagian) && /[a-z0-9_-]/.test(bagian)

export const getPageTitle = (pathname: string): string => {
  // Exact match
  if (ROUTE_TITLES[pathname]) {
    return ROUTE_TITLES[pathname]
  }
  
  // Check for dynamic routes (e.g., /app/production/work-orders/123)
  for (const [route, title] of Object.entries(ROUTE_TITLES)) {
    if (pathname.startsWith(route + '/')) {
      // Extract ID or action from path
      const suffix = pathname.replace(route + '/', '')
      if (/^\d+\/hasil$/.test(suffix)) return 'Isi Hasil SPK'
      if (/^\d+\/tutup$/.test(suffix)) return 'Tutup Batch'
      if (suffix.match(/^\d+$/)) {
        return `${title} #${suffix}`
      }
      if (suffix === 'create' || suffix === 'new') {
        return `${title} - Baru`
      }
      if (suffix.includes('/edit')) {
        return `${title} - Edit`
      }
      return title
    }
  }
  
  // Fallback: generate title from path
  const parts = pathname.split('/').filter(Boolean).filter((p) => !rahasia(p))
  if (parts.length >= 2) {
    const lastPart = parts[parts.length - 1]
    return lastPart.charAt(0).toUpperCase() + lastPart.slice(1).replace(/-/g, ' ')
  }
  
  return ''
}

export const useDocumentTitle = (pageTitle?: string) => {
  const { data: companyPublic } = useGetCompanyPublicQuery()
  const location = useLocation()
  
  useEffect(() => {
    const companyName = companyPublic?.name || 'ERP System'
    const autoTitle = getPageTitle(location.pathname)
    const title = pageTitle || autoTitle
    document.title = title ? `${title} | ${companyName}` : companyName
  }, [companyPublic, pageTitle, location.pathname])
}
