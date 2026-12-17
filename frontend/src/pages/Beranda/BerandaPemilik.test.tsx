import { act, fireEvent, render, screen } from '@testing-library/react'
import { MemoryRouter } from 'react-router-dom'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import axiosInstance from '../../utils/axiosConfig'
import BerandaPemilik from './BerandaPemilik'

const maju = (ms: number) => act(async () => { await vi.advanceTimersByTimeAsync(ms) })

describe('Beranda Pemilik menyegarkan sendiri', () => {
  let kas = 100
  let putus = false
  beforeEach(() => {
    kas = 100; putus = false
    vi.useFakeTimers()
    vi.spyOn(axiosInstance, 'get').mockImplementation(async (url: string) => {
      if (putus) throw new Error('putus')
      if (url.endsWith('/ringkasan')) return { status: 200, data: { nama: 'Bayu', mandek: [], lubang_data: [], tanpa_konfigurasi_persetujuan: [], uang: { kas_bank: kas, piutang: 0, utang: 0 } } } as any
      if (url.endsWith('/pengguna-aktif')) return { status: 200, data: { waktu_server: new Date().toISOString(), pengguna: [] } } as any
      if (url.endsWith('/rincian/kas-bank')) return { status: 200, data: { total: kas, akun: [{ id: 1, kode: '1', nama: 'Bank A', mata_uang: 'IDR', saldo: kas, masuk_bulan_ini: 0, keluar_bulan_ini: 0, terakhir: null, jumlah_mutasi: 0 }] } } as any
      return { status: 200, data: { mutasi: [{ id: 1, tanggal: '2026-12-16', nomor: `JV-${kas}`, keterangan: '', masuk: 1, keluar: 0 }] } } as any
    })
  })
  afterEach(() => { vi.useRealTimers(); vi.restoreAllMocks() })

  it('kartu, rincian, dan mutasi yang terbuka ikut berubah tanpa ditekan; putusnya disebut', async () => {
    render(<MemoryRouter><BerandaPemilik /></MemoryRouter>)
    await maju(0)
    expect(screen.getByRole('status')).toHaveTextContent('Langsung')
    fireEvent.click(screen.getByText('Kas & bank'))
    await maju(0)
    fireEvent.click(screen.getByText('Bank A'))
    await maju(0)
    expect(screen.getByText('JV-100')).toBeInTheDocument()
    kas = 250
    await maju(10_000)
    expect(screen.getAllByText(/Rp\s?250/).length).toBeGreaterThanOrEqual(2)
    expect(screen.getByText('JV-250')).toBeInTheDocument()
    putus = true
    await maju(10_000)
    expect(screen.getByRole('status')).toHaveTextContent(/Terputus. Data terakhir pukul/)
    expect(screen.getByText('JV-250')).toBeInTheDocument()
  })
})
