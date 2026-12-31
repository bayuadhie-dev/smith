import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { cleanup, fireEvent, render, screen, waitFor } from '@testing-library/react'

let keadaan: any
const get = vi.fn((_url: string) => Promise.resolve({ data: keadaan }))
const post = vi.fn((_url: string, _body?: any) => Promise.resolve({ data: { message: 'ok' } }))
vi.mock('../../utils/axiosConfig', () => ({ default: { get: (u: string) => get(u), post: (u: string, b: any) => post(u, b) } }))
vi.mock('../ui', () => ({ confirmDialog: () => Promise.resolve(true) }))
vi.mock('./unduh', () => ({ simpanBlob: vi.fn(), pesanGagal: vi.fn() }))

import CetakSuratJalan from './CetakSuratJalan'

const dasar = { sudah_dicetak: 0, boleh_cetak: true, menunggu: null, penyetuju: ['Hizkia'], saya_penyetuju: false, riwayat: [] }
const buka = (batal = false) => render(<CetakSuratJalan shippingId={7} nomor="SHP-1" batal={batal} />)

beforeEach(() => { post.mockClear() })
afterEach(cleanup)

describe('CetakSuratJalan', () => {
  it('prints once on the chosen paper', async () => {
    keadaan = dasar
    buka()
    const tombol = await screen.findByText('Cetak surat jalan', { selector: 'button' })
    fireEvent.change(screen.getByLabelText('Ukuran kertas'), { target: { value: 'a4' } })
    fireEvent.click(tombol)
    await waitFor(() => expect(post).toHaveBeenCalledWith('/api/shipping/orders/7/cetak', { kertas: 'a4' }))
  })

  it('after that asks for a reason instead of printing', async () => {
    keadaan = { ...dasar, sudah_dicetak: 1, boleh_cetak: false }
    buka()
    const ajukan = await screen.findByText('Ajukan cetak ulang')
    expect(screen.queryByText('Cetak surat jalan', { selector: 'button' })).toBeNull()
    expect((ajukan as HTMLButtonElement).disabled).toBe(true)
    fireEvent.change(screen.getByLabelText('Alasan cetak ulang *'), { target: { value: 'Kertas macet' } })
    fireEvent.click(ajukan)
    await waitFor(() => expect(post).toHaveBeenCalledWith('/api/shipping/orders/7/cetak-ulang', { alasan: 'Kertas macet' }))
  })

  it('shows the decision only to an approver', async () => {
    const menunggu = { id: 3, status: 'menunggu', alasan: 'Sobek', diminta_oleh: 'Jessica', diminta_pada: null }
    keadaan = { ...dasar, sudah_dicetak: 1, boleh_cetak: false, menunggu }
    buka()
    await screen.findByText(/Menunggu persetujuan Hizkia/)
    expect(screen.queryByText('Setujui cetak ulang')).toBeNull()
    cleanup()
    keadaan = { ...keadaan, saya_penyetuju: true }
    buka()
    fireEvent.click(await screen.findByText('Setujui cetak ulang'))
    await waitFor(() => expect(post).toHaveBeenCalledWith('/api/shipping/cetak-ulang/3/putuskan', { setuju: true, catatan: undefined }))
  })

  it('a waiting change blocks printing and shows old and new to the approver', async () => {
    const ubah = { id: 4, status: 'menunggu', alasan: 'Sopir diganti', diminta_oleh: 'Lisa', diminta_pada: null, perubahan: [{ nama: 'Sopir', lama: 'Andi', baru: 'Budi' }] }
    keadaan = { ...dasar, boleh_cetak: false, ubah_menunggu: ubah, saya_penyetuju: true }
    buka()
    fireEvent.click(await screen.findByText('Setujui perubahan'))
    expect(screen.getByText('Budi')).toBeTruthy()
    expect(screen.queryByText('Cetak surat jalan', { selector: 'button' })).toBeNull()
    expect(screen.queryByText('Ajukan cetak ulang')).toBeNull()
    await waitFor(() => expect(post).toHaveBeenCalledWith('/api/shipping/cetak-ulang/4/putuskan', { setuju: true, catatan: undefined }))
  })

  it('a cancelled delivery note cannot be printed', async () => {
    keadaan = { ...dasar, boleh_cetak: false }
    buka(true)
    await screen.findByText(/sudah dibatalkan/)
    expect(screen.queryByText('Pratinjau')).toBeNull()
  })
})
