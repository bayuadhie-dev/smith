import { fireEvent, render, screen, waitFor } from '@testing-library/react'
import { MemoryRouter } from 'react-router-dom'
import { beforeEach, expect, it, vi } from 'vitest'
import axiosInstance from '../../../utils/axiosConfig'
import TerbitkanSpk from './TerbitkanSpk'

vi.mock('../../../components/SearchableSelect', () => ({
  default: ({ options, value, onChange, placeholder }: any) => (
    <select aria-label={placeholder} value={value ?? ''} onChange={(e) => onChange(e.target.value ? Number(e.target.value) : null)}>
      <option value="" />{options.map((o: any) => <option key={o.id} value={o.id}>{o.name}</option>)}
    </select>),
}))

const produk = (id: number, nama: string) => ({ product_id: id, kode: `K${id}`, nama, mesin: [{ machine_id: 7 }] })
const kirim = vi.fn()

beforeEach(() => {
  kirim.mockReset()
  vi.spyOn(axiosInstance, 'get').mockImplementation(async (url: string, c?: any) => ({
    data: url.endsWith('/pilihan') ? { jenis: [{ kode: 'produksi', nama: 'Produksi' }], bagian: ['EPD'], sales_orders: [] }
      : url.endsWith('/setelan') ? { produk: [produk(1, 'Wipes A'), produk(2, 'Wipes B')], mesin: [{ id: 7, nama: 'Mesin 7' }], tangki: [] }
      : { bom: c.params.product_id === 1
          ? [{ id: 10, nama: 'BOM utama', utama: true, versi: '1.3', nomor: 'B1', keterangan: null },
             { id: 11, nama: 'Kain supplier B', utama: false, versi: '1.0', nomor: 'B2', keterangan: 'Saat kain utama kosong' }]
          : [{ id: 20, nama: 'BOM utama', utama: true, versi: '1.0', nomor: 'B3', keterangan: null }] },
  }) as any)
  vi.spyOn(axiosInstance, 'post').mockImplementation(async (_u: string, d: any) => {
    kirim(d)
    return { data: { spk: [], jumlah_spk: 1, uom: 'PCK', isi_karton: 10, karton_per_batch: 1, total_karton: 1, total_fg: 10, selisih_pesanan: 0 } } as any
  })
})

it('sends the alternate BOM, shows its remark, and forgets it when the product changes', async () => {
  render(<MemoryRouter><TerbitkanSpk /></MemoryRouter>)
  await screen.findByRole('option', { name: 'Wipes A' })
  fireEvent.change(screen.getByLabelText('Pilih produk'), { target: { value: '1' } })
  const bom = await screen.findByLabelText<HTMLSelectElement>('BOM')
  expect(bom.selectedOptions[0].textContent).toBe('BOM utama (v1.3)')
  fireEvent.change(bom, { target: { value: '11' } })
  expect(screen.getByText('Saat kain utama kosong')).toBeInTheDocument()
  const jumlah = screen.getAllByRole('textbox')[0]
  fireEvent.change(jumlah, { target: { value: '100' } })
  await waitFor(() => expect(kirim).toHaveBeenLastCalledWith(expect.objectContaining({ product_id: 1, bom_id: 11 })))

  fireEvent.change(screen.getByLabelText('Pilih produk'), { target: { value: '2' } })
  await waitFor(() => expect(screen.queryByLabelText('BOM')).toBeNull())
  await waitFor(() => expect(kirim).toHaveBeenLastCalledWith(expect.objectContaining({ product_id: 2, bom_id: null })))
})
