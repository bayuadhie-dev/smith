import { fireEvent, render, screen, waitFor } from '@testing-library/react'
import { MemoryRouter } from 'react-router-dom'
import { beforeEach, expect, it, vi } from 'vitest'
import axiosInstance from '../../../utils/axiosConfig'
import BuatSpk from './BuatSpk'

vi.mock('../../../components/SearchableSelect', () => ({
  default: ({ options, value, onChange, placeholder }: any) => (
    <select aria-label={placeholder} value={value ?? ''} onChange={(e) => onChange(e.target.value ? Number(e.target.value) : null)}>
      <option value="" />{options.map((o: any) => <option key={o.id} value={o.id}>{o.name}</option>)}
    </select>),
}))

const produk = (id: number) => ({ product_id: id, kode: `K${id}`, nama: `P${id}`, mesin: [{ machine_id: 7 }] })
const rencana = (id: number, product_id: number, nama: string, sisa: number) => ({ id, bulan: '2099-01', product_id, nama, kode: 'K', uom: 'PCK', mulai: '2099-01-05', selesai: '2099-01-20', jumlah: 1000, sisa, asal: ['SO-1'] })
const kirim = vi.fn()

beforeEach(() => {
  kirim.mockReset()
  vi.spyOn(axiosInstance, 'get').mockImplementation(async (url: string, c?: any) => ({
    data: url.endsWith('/pilihan') ? { jenis: [{ kode: 'produksi', nama: 'Produksi' }], bagian: ['EPD'], rencana: [rencana(3, 1, 'Wipes A', 600), rencana(4, 2, 'Wipes B', 50)] }
      : url.endsWith('/setelan') ? { produk: [produk(1), produk(2)], mesin: [{ id: 7, nama: 'Mesin 7' }], tangki: [] }
      : url.endsWith('/kebutuhan') ? { bahan: [{ nama: 'Kain', kode: 'KN', uom: 'KG', per_satuan: 1, butuh: Number(c.params.quantity), stok: 100 }] }
      : { bom: c.params.product_id === 1
          ? [{ id: 10, nama: 'BOM utama', utama: true, versi: '1.3', nomor: 'B1', keterangan: null },
             { id: 11, nama: 'Kain supplier B', utama: false, versi: '1.0', nomor: 'B2', keterangan: 'Saat kain utama kosong' }]
          : [{ id: 20, nama: 'BOM utama', utama: true, versi: '1.0', nomor: 'B3', keterangan: null }] },
  }) as any)
  vi.spyOn(axiosInstance, 'post').mockImplementation(async (_u: string, d: any) => { kirim(d); return { data: { id: 9, nomor: 'SPK/EPD/2701001' } } as any })
})

it('takes the plan row, sends the chosen BOM, and forgets it when the product changes', async () => {
  render(<MemoryRouter initialEntries={['/x?rencana=3']}><BuatSpk /></MemoryRouter>)
  // Generous wait: under a full parallel test run the first render can take over a second.
  const bom = await screen.findByRole('option', { name: 'Kain supplier B (v1.0)' }, { timeout: 5000 }).then(() => screen.getByLabelText<HTMLSelectElement>('BOM'))
  expect(screen.getByLabelText<HTMLInputElement>('Jumlah').value).toMatch(/^600/)
  await screen.findByText('500')                                   // 600 needed, 100 in stock
  fireEvent.change(bom, { target: { value: '11' } })
  expect(screen.getByText('Saat kain utama kosong')).toBeInTheDocument()

  fireEvent.change(screen.getByLabelText('Pilih barang'), { target: { value: '4' } })
  await screen.findByRole('option', { name: 'BOM utama (v1.0)' })
  fireEvent.change(screen.getByLabelText('Jumlah'), { target: { value: '51' } })
  expect(screen.getByText('Terbitkan SPK')).toBeDisabled()         // more than the plan has left
  fireEvent.change(screen.getByLabelText('Jumlah'), { target: { value: '40' } })
  fireEvent.click(screen.getByText('Terbitkan SPK'))
  await waitFor(() => expect(kirim).toHaveBeenCalledWith(expect.objectContaining({ rencana_id: 4, quantity: 40, bom_id: null, machine_id: 7 })))
})
