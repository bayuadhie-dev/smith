import React from 'react'
import { Link } from 'react-router-dom'
import { useApprovalsActive } from '../../hooks/useApprovalsActive'

/** Closes the approval pages while the approval switch is off; they reopen by themselves when it is on again. */
export default function ApprovalsGate({ children }: { children: React.ReactNode }) {
  const active = useApprovalsActive()
  if (active === null) return <p className="p-6 text-sm text-gray-500 dark:text-gray-400">Memuat...</p>
  if (active) return <>{children}</>
  return (
    <div className="mx-auto mt-16 max-w-lg p-6 text-center">
      <h1 className="text-xl font-semibold text-gray-900 dark:text-white">Halaman persetujuan dinonaktifkan sementara</h1>
      <p className="mt-3 text-sm text-gray-600 dark:text-gray-300">
        PO, permintaan pembelian, SO, dan dokumen stok yang baru diajukan langsung sah tanpa persetujuan.
      </p>
      <Link to="/app" className="btn-primary mt-6 inline-flex">Kembali ke beranda</Link>
    </div>
  )
}
