import { useEffect, useState } from 'react'
import axiosInstance from '../../utils/axiosConfig'
import { showError, showSuccess } from '../ui'
import { usePermissions } from '../../contexts/PermissionContext'

/** Tick that lets PPIC take this order into the monthly plan. Works on confirmed orders too. */
export default function UntukProduksi({ order }: { order: { id: number; status: string; untuk_produksi?: boolean } }) {
  const [nilai, setNilai] = useState(!!order.untuk_produksi)
  const [simpan, setSimpan] = useState(false)
  const { hasPermission } = usePermissions()
  useEffect(() => setNilai(!!order.untuk_produksi), [order.untuk_produksi])
  const ubah = async (v: boolean) => {
    setSimpan(true)
    try {
      await axiosInstance.put(`/api/sales/orders/${order.id}`, { untuk_produksi: v })
      setNilai(v)
      showSuccess(v ? 'Pesanan masuk pilihan Rencana Bulanan' : 'Pesanan tidak lagi ditawarkan ke produksi')
    } catch (e: any) { showError(e?.response?.data?.error || 'Gagal menyimpan') } finally { setSimpan(false) }
  }
  return (
    <label className="flex items-start gap-3">
      <input type="checkbox" className="mt-1 h-4 w-4 rounded border-gray-300" checked={nilai} disabled={simpan || order.status === 'cancelled' || !hasPermission('sales_orders.edit')} onChange={(e) => ubah(e.target.checked)} />
      <span className="text-sm font-medium text-gray-900 dark:text-white">Untuk produksi
        <span className="block text-xs font-normal text-gray-500 dark:text-gray-400">{nilai ? 'PPIC bisa mengambilnya di Rencana Bulanan' : 'Belum ditawarkan ke PPIC'}</span></span>
    </label>
  )
}
