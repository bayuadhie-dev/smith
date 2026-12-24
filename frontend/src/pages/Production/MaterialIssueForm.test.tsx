import { fireEvent, render, screen, waitFor } from '@testing-library/react'
import { MemoryRouter } from 'react-router-dom'
import { expect, test, vi } from 'vitest'
import MaterialIssueForm from './MaterialIssueForm'

const { get, post } = vi.hoisted(() => ({ get: vi.fn(), post: vi.fn() }))
vi.mock('../../utils/axiosConfig', () => ({ default: { get, post, put: vi.fn() } }))

const kain = { id: 119, code: '3022001006', name: 'MR PEARL DOT', uom: 'KG', stock_available: 400 }

test('satu barang diminta dalam beberapa baris, stoknya dihitung bersama', async () => {
  get.mockImplementation((url: string) => Promise.resolve({
    data: url.endsWith('/pilihan') ? { materials: [], products: [kain], work_orders: [], zones: [{ id: 1, name: 'Gudang Kain' }] }
      : url.endsWith('/satuan') ? { options: [{ code: 'KG', factor: 1 }] } : {} }))
  post.mockResolvedValue({ data: { id: 5 } })
  render(<MemoryRouter><MaterialIssueForm /></MemoryRouter>)
  await screen.findAllByText('Gudang Kain')
  fireEvent.change(screen.getAllByRole('combobox').find((e) => e.textContent?.includes('Gudang pengirim'))!, { target: { value: '1' } })
  fireEvent.click(screen.getByText('Cari/Pilih Barang & Jasa...'))
  fireEvent.click(await screen.findByText(/MR PEARL DOT/))

  fireEvent.click(await screen.findByText('+ Pecah baris'))
  fireEvent.click(screen.getAllByText('+ Pecah baris')[1])
  const isi = ['100,5', '150', '200']
  screen.getAllByDisplayValue('MR PEARL DOT').forEach((el, n) =>
    fireEvent.change(el.closest('tr')!.querySelectorAll('input')[2], { target: { value: isi[n] } }))
  expect(screen.getByText('1 Barang (450,5)')).toBeTruthy()
  expect(screen.getByText('kurang 50,5')).toBeTruthy()          // only the row that passes the 400 in stock

  fireEvent.click(screen.getByText('Simpan'))
  await waitFor(() => expect(post).toHaveBeenCalled())
  expect(post.mock.calls[0][1].items.map((x: any) => [x.product_id, x.required_quantity])).toEqual([[119, 100.5], [119, 150], [119, 200]])
})
