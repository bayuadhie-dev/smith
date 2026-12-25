import { fireEvent, render, screen, waitFor, within } from '@testing-library/react'
import { MemoryRouter, Route, Routes } from 'react-router-dom'
import { beforeEach, expect, test, vi } from 'vitest'

const { get, post, put } = vi.hoisted(() => ({ get: vi.fn(), post: vi.fn(), put: vi.fn() }))
vi.mock('../../utils/axiosConfig', () => ({ default: { get, post, put } }))
vi.mock('../../components/ui', () => ({ showError: vi.fn(), showSuccess: vi.fn() }))
import StockTransferForm from './StockTransferForm'

const baris = (id: number, code: string, name: string, batch: string) =>
  ({ material_id: null, product_id: id, item_code: code, item_name: name, uom: 'KG', quantity: 900, batch_number: batch })

beforeEach(() => {
  post.mockReset().mockResolvedValue({ data: { id: 1, transfer_number: 'KB/1' } })
  get.mockImplementation((url: string) => Promise.resolve({ data:
    url.endsWith('/sources') ? { sources: [] }
      : url.endsWith('/locations') ? { locations: [{ id: 11, location_code: 'KAIN-01', label: 'Gudang Kain', item_count: 2 }, { id: 13, location_code: 'LAM', label: 'Gudang Laminasi', item_count: 0 }] }
        : url.includes('/location-stock/') ? { lines: [baris(119, '3022001006', 'MR PEARL DOT', 'BR570'), baris(5, '3022001001', 'SPUNLACE GREEN', 'B9')] }
          : { options: [] } }))
})

test('cari barang menyaring daftar, isian di baris tersembunyi tetap tersimpan', async () => {
  render(<MemoryRouter><StockTransferForm /></MemoryRouter>)
  await screen.findAllByText(/Gudang Kain/)
  const [asal, tujuan] = screen.getAllByRole('combobox').slice(-2)
  fireEvent.change(asal, { target: { value: '11' } })
  await screen.findByDisplayValue('MR PEARL DOT')
  fireEvent.change(tujuan, { target: { value: '13' } })

  const kotak = screen.getByLabelText('Cari barang')
  fireEvent.change(kotak, { target: { value: 'dot pearl' } })
  expect(screen.queryByDisplayValue('SPUNLACE GREEN')).toBeNull()
  const isian = screen.getByDisplayValue('MR PEARL DOT').closest('tr')!.querySelectorAll('input')[1]
  fireEvent.change(isian, { target: { value: '100' } })

  fireEvent.change(kotak, { target: { value: '3022001001' } })
  expect(screen.queryByDisplayValue('MR PEARL DOT')).toBeNull()
  fireEvent.change(kotak, { target: { value: 'tidak ada' } })
  expect(screen.getByText(/Tidak ada barang yang cocok/)).toBeTruthy()

  fireEvent.click(screen.getByText('Simpan draft'))
  await waitFor(() => expect(post).toHaveBeenCalled())
  expect(post.mock.calls[0][1].lines).toMatchObject([{ product_id: 119, quantity: 100 }])
})

const jumlah = (nilai: string) => screen.getAllByDisplayValue(nilai).map((e) => e.closest('tr')!.querySelectorAll('input')[1])

test('satu barang dipecah jadi beberapa baris, totalnya tetap dibatasi stok', async () => {
  render(<MemoryRouter><StockTransferForm /></MemoryRouter>)
  fireEvent.click(await screen.findByText('Stok Gudang'))
  await screen.findAllByText(/Gudang Kain/)
  const [asal, tujuan] = screen.getAllByRole('combobox').slice(-2)
  fireEvent.change(asal, { target: { value: '11' } })
  await screen.findByDisplayValue('MR PEARL DOT')
  fireEvent.change(tujuan, { target: { value: '13' } })

  const tombol = () => within(screen.getAllByDisplayValue('MR PEARL DOT')[0].closest('tr')!).getByText('+ Pecah baris')
  fireEvent.click(tombol())
  fireEvent.click(tombol())
  const isi = ['300', '250', '400']
  jumlah('MR PEARL DOT').forEach((el, n) => fireEvent.change(el, { target: { value: isi[n] } }))
  fireEvent.click(screen.getByText('Simpan draft'))
  expect(post).not.toHaveBeenCalled()                       // 950 of 900

  fireEvent.click(screen.getAllByText('Hapus baris')[1])
  fireEvent.click(screen.getByText('Simpan draft'))
  await waitFor(() => expect(post).toHaveBeenCalled())
  expect(post.mock.calls[0][1].lines).toMatchObject([
    { product_id: 119, batch_number: 'BR570', quantity: 300 }, { product_id: 119, batch_number: 'BR570', quantity: 250 }])
})

test('ubah draft: jumlah tiap batch dan pecahannya kembali ke baris masing-masing', async () => {
  const bawaan = get.getMockImplementation()!
  get.mockImplementation((url: string) => url.endsWith('/stock-transfers/7')
    ? Promise.resolve({ data: { id: 7, status: 'draft', source_type: 'manual', from_location_id: 11, to_location_id: 13, transfer_date: '2026-12-24',
      lines: [['B1', 100], ['B2', 40], ['B2', 60]].map(([b, q]) => ({ ...baris(119, '3022001006', 'MR PEARL DOT', b as string), quantity: q })) } })
    : url.includes('/location-stock/')
      ? Promise.resolve({ data: { lines: [baris(119, '3022001006', 'MR PEARL DOT', 'B1'), baris(119, '3022001006', 'MR PEARL DOT', 'B2')] } })
      : bawaan(url))
  put.mockResolvedValue({ data: { id: 7 } })
  render(<MemoryRouter initialEntries={['/t/7/edit']}><Routes><Route path="/t/:id/edit" element={<StockTransferForm />} /><Route path="*" element={null} /></Routes></MemoryRouter>)
  await waitFor(() => expect(screen.getAllByDisplayValue('MR PEARL DOT')).toHaveLength(3))
  fireEvent.click(screen.getByText('Simpan draft'))
  await waitFor(() => expect(put).toHaveBeenCalled())
  expect(put.mock.calls[0][1].lines.map((l: any) => [l.batch_number, l.quantity])).toEqual([['B1', 100], ['B2', 40], ['B2', 60]])
})

test('draft dari permintaan: batch tiap roll bisa dipilih dan dibatasi stok batch-nya', async () => {
  const bawaan = get.getMockImplementation()!
  const roll = (q: number) => ({ ...baris(119, '3022001006', 'MR PEARL DOT', ''), batch_number: null, quantity: q })
  get.mockImplementation((url: string) => url.endsWith('/stock-transfers/7')
    ? Promise.resolve({ data: { id: 7, status: 'draft', source_type: 'material_issue', source_id: 40, from_location_id: 11, to_location_id: 13,
      transfer_date: '2026-12-24', lines: [roll(90), roll(85.2), roll(60)] } })
    : url.includes('/location-stock/')
      ? Promise.resolve({ data: { lines: [{ ...roll(100), batch_number: 'B23' }, { ...roll(900), batch_number: 'B28' }] } })
      : url.endsWith('/sources')
        ? Promise.resolve({ data: { sources: [{ source_type: 'material_issue', source_id: 40, key: 'material_issue:40', source_number: '015A', from_location_id: null, lines: [roll(235.2)] }] } })
        : bawaan(url))
  put.mockReset(); put.mockResolvedValue({ data: { id: 7 } })
  render(<MemoryRouter initialEntries={['/t/7/edit']}><Routes><Route path="/t/:id/edit" element={<StockTransferForm />} /><Route path="*" element={null} /></Routes></MemoryRouter>)
  await waitFor(() => expect(screen.getAllByLabelText(/^Batch /)).toHaveLength(3))
  const pilih = (n: number, v: string) => fireEvent.change(screen.getAllByLabelText(/^Batch /)[n], { target: { value: v } })
  pilih(0, 'B23'); pilih(1, 'B23')
  fireEvent.click(screen.getByText('Simpan draft'))
  expect(put).not.toHaveBeenCalled()                       // 175.2 of the 100 in B23
  pilih(1, 'B28')
  fireEvent.click(screen.getByText('Simpan draft'))
  await waitFor(() => expect(put).toHaveBeenCalled())
  expect(put.mock.calls[0][1].lines.map((l: any) => [l.batch_number, l.quantity])).toEqual([['B23', 90], ['B28', 85.2], [null, 60]])
})
