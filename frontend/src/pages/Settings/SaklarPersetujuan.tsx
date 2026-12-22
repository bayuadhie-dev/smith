/** Temporary on/off switch for document approvals. The server only lets a super admin change it. */
import { useEffect, useState } from 'react'
import { useSelector } from 'react-redux'
import axiosInstance from '../../utils/axiosConfig'
import { confirmDialog, showError, showSuccess } from '../../components/ui'

interface Riwayat { aktif: boolean; oleh: string; alasan: string | null; waktu: string }

export default function SaklarPersetujuan() {
  const [data, setData] = useState<{ aktif: boolean; riwayat: Riwayat[] } | null>(null)
  const [busy, setBusy] = useState(false)
  const superAdmin = useSelector((s: any) => !!s.auth?.user?.is_super_admin)

  useEffect(() => {
    axiosInstance.get('/api/approval/saklar')
      .then((r) => setData(r.data))
      .catch(() => showError('Saklar persetujuan gagal dimuat'))
  }, [])

  if (!data) return null

  const ubah = async () => {
    const aktif = !data.aktif
    const ya = await confirmDialog(aktif
      ? 'Aktifkan lagi persetujuan? Dokumen baru harus ditinjau dan disetujui orang lain.'
      : 'Nonaktifkan persetujuan? PO, permintaan pembelian, SO, dan dokumen stok akan langsung sah begitu diajukan, tanpa diperiksa orang lain.',
      { confirmText: aktif ? 'Aktifkan' : 'Nonaktifkan', danger: !aktif })
    if (!ya) return
    setBusy(true)
    try {
      const r = await axiosInstance.put('/api/approval/saklar', { aktif })
      setData(r.data)
      showSuccess(aktif ? 'Persetujuan aktif lagi' : 'Persetujuan dinonaktifkan')
    } catch (e: any) {
      showError(e?.response?.data?.error || 'Saklar gagal diubah')
    } finally {
      setBusy(false)
    }
  }

  const akhir = data.riwayat[0]
  return (
    <div className="fn-card flex flex-wrap items-center justify-between gap-4 p-4">
      <div className="max-w-2xl">
        <p className="text-sm font-semibold text-gray-900 dark:text-white">
          Persetujuan dokumen: {data.aktif ? 'aktif' : 'sedang dinonaktifkan'}
        </p>
        <p className="mt-1 text-sm text-gray-600 dark:text-gray-300">
          {data.aktif
            ? 'PO, permintaan pembelian, SO, dan dokumen stok menunggu persetujuan seperti biasa.'
            : 'PO, permintaan pembelian, SO, dan dokumen stok langsung sah begitu diajukan. Pembayaran, biaya, kas kecil, reimbursement, izin, dan rilis QC tetap perlu persetujuan. Dokumen yang sudah menunggu tidak ikut disahkan.'}
        </p>
        {akhir && (
          <p className="mt-1 text-xs text-gray-500 dark:text-gray-400">
            Terakhir {akhir.aktif ? 'diaktifkan' : 'dinonaktifkan'} oleh {akhir.oleh}, {new Date(akhir.waktu).toLocaleString('id-ID')}
            {akhir.alasan ? ` (${akhir.alasan})` : ''}
          </p>
        )}
      </div>
      {superAdmin && (
        <button type="button" onClick={ubah} disabled={busy} className="btn-primary">
          {data.aktif ? 'Nonaktifkan' : 'Aktifkan lagi'}
        </button>
      )}
    </div>
  )
}
