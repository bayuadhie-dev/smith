import { fireEvent, render, screen, waitFor } from '@testing-library/react'
import { MemoryRouter } from 'react-router-dom'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import axiosInstance from '../../utils/axiosConfig'
import RepeatOrder from './RepeatOrder'

vi.mock('../../contexts/PermissionContext', () => ({ usePermissions: () => ({ hasPermission: () => true, isSuperAdmin: false }) }))

const baris = (id: number, nama: string, telat: number | null) => ({
  customer_id: id, kode: `C${id}`, pelanggan: nama, kontak: null, telepon: null, order_terakhir: '2026-11-01', nomor_so: 'SO-1', order_terakhir_manual: null,
  tiap_hari: telat === null ? null : 30, saran_hari: null, jatuh_tempo: telat === null ? null : '2026-12-01', telat_hari: telat, sebab: telat === null ? null : 'jarak', catatan_terakhir: null, dihubungi: null,
})

describe('Pengingat repeat order', () => {
  beforeEach(() => {
    vi.spyOn(axiosInstance, 'get').mockResolvedValue({ data: { hari_ini: '2026-12-17', pengingat: [baris(1, 'PT Telat', 16), baris(2, 'PT Nanti', -5)], belum_diatur: [baris(3, 'PT Belum', null)] } } as any)
  })
  afterEach(() => vi.restoreAllMocks())

  it('memisahkan yang waktunya, berikutnya, dan belum diatur; hasil kontak terkirim', async () => {
    const post = vi.spyOn(axiosInstance, 'post').mockResolvedValue({ data: {} } as any)
    render(<MemoryRouter><RepeatOrder /></MemoryRouter>)
    expect(await screen.findByText('Waktunya dihubungi (1)')).toBeInTheDocument()
    expect(screen.getByText('Berikutnya (1)')).toBeInTheDocument()
    expect(screen.getByText('Pernah order, belum diatur (1)')).toBeInTheDocument()
    expect(screen.getByText(/lewat 16 hari/)).toBeInTheDocument()
    fireEvent.click(screen.getAllByText('Sudah dihubungi')[0])
    fireEvent.change(screen.getByLabelText('Hasilnya *'), { target: { value: 'Minggu depan' } })
    fireEvent.click(screen.getByText('Simpan'))
    await waitFor(() => expect(post).toHaveBeenCalledWith('/api/sales/customers/1/repeat-order/kontak', { catatan: 'Minggu depan', ingatkan_lagi: '2026-12-24' }))
  })
})
