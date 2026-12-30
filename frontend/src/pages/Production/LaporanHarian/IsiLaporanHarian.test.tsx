import { cleanup, fireEvent, render, screen, waitFor } from '@testing-library/react'
import { MemoryRouter } from 'react-router-dom'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import axiosInstance from '../../../utils/axiosConfig'
import { lembarLaporan } from './cetak'
import IsiLaporanHarian from './IsiLaporanHarian'
import { hitungWaste, menit, type Laporan } from './kit'

vi.mock('../../../components/SearchableSelect', () => ({
  default: ({ options, value, onChange, placeholder }: any) => (
    <select aria-label={placeholder} value={value ?? ''} onChange={(e) => onChange(e.target.value ? Number(e.target.value) : null)}>
      <option value="" />{options.map((o: any) => <option key={o.id} value={o.id}>{o.name}</option>)}
    </select>),
}))
const kirim = vi.fn()
beforeEach(() => {
  kirim.mockReset()
  vi.spyOn(axiosInstance, 'get').mockImplementation(async (url: string) => ({
    data: url.endsWith('/pilihan')
      ? { batas_waste: 2, bagian: ['Produksi', 'Gudang'], mesin: [{ id: 7, nama: 'Mesin 7' }], produk: [{ id: 1, kode: 'W', nama: 'Wipes', uom: 'PCK', ada_bom: true }], spk: [{ id: 9, nomor: 'WO/EPD/2612001-1', batch: null, machine_id: 7, product_id: 1 }] }
      : { ada_bom: true, kelompok: { kain: { satuan: 'KG', per_pack: 0.12, bahan: ['JR'] }, ingredient: { satuan: 'KG', per_pack: 0.2, bahan: ['Air'] }, packaging: { satuan: 'PCS', per_pack: 1, bahan: ['PACKAGING W'] } } },
  }) as any)
  vi.spyOn(axiosInstance, 'post').mockImplementation(async (_u: string, d: any) => { kirim(d); return { data: {} } as any })
})
afterEach(() => { cleanup(); vi.restoreAllMocks() })

const baris = (x: Partial<Laporan> = {}): Laporan => ({
  id: 1, tanggal: '2026-12-30', shift: 1, machine_id: 7, mesin: 'Mesin 7', product_id: 1, produk: 'Wipes <b>', uom: 'PCK', batch_id: null, nomor_spk: null, operator: null, mtc: null,
  grade_a: 7500, grade_b: 120, grade_c: 30, setting_pack: 150, trouble: [{ awal: '08:10', akhir: '08:35', menit: 25, issue: 'Sensor', bagian: 'Gudang' }], trouble_menit: 25, catatan: null,
  bahan: { kain: { konsumsi: 927, satuan: 'KG', kebutuhan: 900, waste: 27, persen: 3 }, ingredient: { konsumsi: 1515, satuan: 'KG', kebutuhan: 1500, waste: 15, persen: 1 }, packaging: { konsumsi: null, satuan: 'PCS', kebutuhan: 7500, waste: null, persen: null } }, ...x })

describe('laporan harian produksi', () => {
  it('menghitung menit, juga lewat tengah malam', () => {
    expect(menit('08:10', '08:35')).toBe(25)
    expect(menit('23:50', '00:15')).toBe(25)
    expect(menit('', '10:00')).toBeNull()
  })
  it('waste kosong selama BOM atau konsumsi belum ada', () => {
    expect(hitungWaste(927, 0.12, 7500).persen).toBeCloseTo(3)
    expect(hitungWaste('', 0.12, 7500).waste).toBeNull()
    expect(hitungWaste(927, null, 7500).kebutuhan).toBeNull()
  })
  it('output mesin dan produk yang berbeda tidak dijumlahkan', () => {
    const h = lembarLaporan([baris(), baris({ id: 2, mesin: 'Mesin 3', produk: 'Lain', grade_a: 3000 })], '2026-12-30', '2026-12-30', 2, 'PT')
    expect(h).not.toContain('Jumlah')
    expect(h).not.toContain('10.500')
  })
  it('cetakan menandai waste di atas batas dan tidak menyisipkan HTML dari nama', () => {
    const h = lembarLaporan([baris()], '2026-12-30', '2026-12-30', 2, 'PT')
    expect(h).toContain('class="k m">3%')
    expect(h).not.toContain('Wipes <b>')
  })
  it('SPK mengisi mesin dan produk, waste tampil, dan simpan lanjut mengosongkan isian', async () => {
    render(<MemoryRouter><IsiLaporanHarian /></MemoryRouter>)
    fireEvent.change(await screen.findByLabelText('SPK / batch (boleh kosong)'), { target: { value: '9' } })
    expect((screen.getByLabelText('Mesin') as HTMLSelectElement).value).toBe('7')
    fireEvent.change(screen.getByLabelText('Grade A'), { target: { value: '7500' } })
    fireEvent.change(screen.getByLabelText('Konsumsi Kain'), { target: { value: '927' } })
    await waitFor(() => expect(screen.getByText('3%')).toBeTruthy())
    fireEvent.click(screen.getByText('Simpan, isi mesin berikutnya'))
    await waitFor(() => expect(kirim).toHaveBeenCalled())
    expect(kirim.mock.calls[0][0]).toMatchObject({ machine_id: 7, product_id: 1, batch_id: 9, grade_a: '7500' })
    await waitFor(() => expect((screen.getByLabelText('Mesin') as HTMLSelectElement).value).toBe(''))
  })
})
