import React, { useCallback, useEffect, useMemo, useState } from 'react'
import { reloadList, useItemsChanged } from '../../utils/itemsChanged'
import toast from 'react-hot-toast'
import { PlusIcon, ArrowPathIcon } from '@heroicons/react/24/outline'
import axiosInstance from '../../utils/axiosConfig'
import LoadingSpinner from '../../components/Common/LoadingSpinner'
import AccessibleModal from '../../components/ui/AccessibleModal'
import SearchableSelect from '../../components/SearchableSelect'
import NumberInput from '../../components/ui/NumberInput'
import { confirmDialog } from '../../components/ui/ConfirmDialog'
import { useListTools, type ListColumn } from '../../hooks/useListTools'
import { ListToolbar, SortTh } from '../../components/ui/ListTools'

interface Roll {
  id: number
  roll_number: number
  display_number: string
  cycle: number
  roll_type: string
  product_id: number
  product_code: string | null
  product_name: string | null
  machine_name: string | null
  work_order_id: number | null
  work_order_number: string | null
  is_trial?: boolean
  produced_at: string
  shift: string | null
  gross_weight_kg: number
  net_weight_kg: number
  /** Biaya per kg kain roll ini. Kosong = ikut BOM SPK lalu harga pokok
   *  master; roll trial tidak punya keduanya, jadi tanpa ini kainnya masuk
   *  stok bernilai nol (Giwa, 2026-12-07). */
  unit_cost?: number | null
  length_m: number | null
  width_cm: number | null
  gramasi_gsm?: number | null
  thickness_micron?: number | null
  speed_m_per_min?: number | null
  minutes_per_roll?: number | null
  grade: string
  status: string
  notes: string | null
  created_by_name: string | null
  batch_number: string | null
  stock_remaining_kg?: number
}

const API = '/api/production/rolls'
const kg = (n: number | null | undefined) => `${Number(n || 0).toLocaleString('id-ID', { maximumFractionDigits: 2 })} kg`
const tanggal = (s: string) => new Date(s).toLocaleDateString('id-ID', { day: '2-digit', month: 'short', year: 'numeric' })
const ymd = (d: Date) => `${d.getFullYear()}-${String(d.getMonth() + 1).padStart(2, '0')}-${String(d.getDate()).padStart(2, '0')}`

// Berat kain bisa diturunkan dari setelan mesinnya: gramasi (g/m2) x lebar (m)
// x panjang (m). Dipakai sebagai usulan, bukan pengganti timbangan - yang
// diketik operator selalu menang.
const beratDariGramasi = (gsm: any, lebarCm: any, panjangM: any) => {
  const g = Number(gsm) || 0, l = Number(lebarCm) || 0, p = Number(panjangM) || 0
  return g && l && p ? Math.round((g * (l / 100) * p) / 10) / 100 : 0
}
const menitDariSpeed = (panjangM: any, speed: any) => {
  const p = Number(panjangM) || 0, v = Number(speed) || 0
  return p && v ? Math.round((p / v) * 100) / 100 : 0
}
const angka = (n: number) => n.toLocaleString('id-ID', { maximumFractionDigits: 2 })

const GRADE_CLASS: Record<string, string> = {
  A: 'bg-primary-50 text-primary-700 dark:bg-primary-900/30 dark:text-primary-300',
  B: 'bg-amber-100 text-amber-800 dark:bg-amber-900/30 dark:text-amber-200',
  C: 'bg-red-100 text-red-700 dark:bg-red-900/30 dark:text-red-300',
}
const STATUS_LABEL: Record<string, string> = {
  available: 'Di stok', consumed: 'Terpakai', shipped: 'Terkirim', cancelled: 'Dibatalkan',
}

const COLUMNS: ListColumn<Roll>[] = [
  { key: 'display_number', label: 'No. Roll', value: (r) => r.display_number },
  { key: 'produced_at', label: 'Tanggal', type: 'date', value: (r) => r.produced_at },
  { key: 'product', label: 'Jenis Kain', value: (r) => [r.product_code, r.product_name].filter(Boolean).join(' - ') },
  { key: 'shift', label: 'Shift', value: (r) => r.shift || '' },
  { key: 'gross_weight_kg', label: 'Berat Kotor (kg)', type: 'number', value: (r) => r.gross_weight_kg },
  { key: 'net_weight_kg', label: 'Berat Bersih (kg)', type: 'number', value: (r) => r.net_weight_kg },
  { key: 'unit_cost', label: 'Biaya/kg', type: 'number', value: (r) => r.unit_cost ?? null },
  { key: 'nilai', label: 'Nilai', type: 'number', value: (r) => (r.unit_cost ? Number(r.unit_cost) * Number(r.net_weight_kg || 0) : null) },
  { key: 'length_m', label: 'Panjang (m)', type: 'number', value: (r) => r.length_m ?? '' },
  { key: 'width_cm', label: 'Lebar (cm)', type: 'number', value: (r) => r.width_cm ?? '' },
  { key: 'gramasi_gsm', label: 'Gramasi (g/m2)', type: 'number', value: (r) => r.gramasi_gsm ?? '' },
  { key: 'thickness_micron', label: 'Thickness (mikron)', type: 'number', value: (r) => r.thickness_micron ?? '' },
  { key: 'speed_m_per_min', label: 'Speed (m/menit)', type: 'number', value: (r) => r.speed_m_per_min ?? '' },
  { key: 'minutes_per_roll', label: 'Waktu/Roll (menit)', type: 'number', value: (r) => r.minutes_per_roll ?? '' },
  { key: 'batch_number', label: 'No. Batch Stok', value: (r) => r.batch_number || '' },
  { key: 'stock_remaining_kg', label: 'Sisa di Stok (kg)', type: 'number', value: (r) => r.stock_remaining_kg ?? '' },
  { key: 'grade', label: 'Grade', value: (r) => r.grade },
  { key: 'status', label: 'Status', value: (r) => r.status, exportValue: (r) => STATUS_LABEL[r.status] || r.status },
  { key: 'notes', label: 'Catatan', value: (r) => r.notes || '' },
]

export default function RollList() {
  const [rows, setRows] = useState<Roll[]>([])
  const [loading, setLoading] = useState(true)
  const [form, setForm] = useState<Roll | 'new' | null>(null)
  const [pemakaian, setPemakaian] = useState(false)
  const [potong, setPotong] = useState<Roll | null>(null)
  const [detail, setDetail] = useState<number | null>(null)
  const [ringkas, setRingkas] = useState<any>(null)

  const load = useCallback(() => {
    setLoading(true)
    Promise.all([
      axiosInstance.get(API, { params: { per_page: 1000 } }),
      axiosInstance.get(`${API}/summary`),
    ])
      .then(([a, b]) => { setRows(a.data?.rolls || []); setRingkas(b.data) })
      .catch(() => toast.error('Gagal memuat daftar roll'))
      .finally(() => setLoading(false))
  }, [])
  useEffect(() => { load() }, [load])

  const tools = useListTools<Roll>(rows, COLUMNS, {
    filename: 'Roll_Spunlace', initialSort: { key: 'produced_at', dir: 'desc' }, dateColumn: 'produced_at',
  })

  const batalkan = async (r: Roll) => {
    const ok = await confirmDialog(`Batalkan roll ${r.display_number} (${kg(r.net_weight_kg)})? Catatannya tetap tersimpan sebagai dibatalkan.`,
      { title: 'Batalkan roll', confirmText: 'Batalkan' })
    if (!ok) return
    try {
      await axiosInstance.post(`${API}/${r.id}/cancel`, { reason: 'dibatalkan dari daftar' })
      toast.success('Roll dibatalkan')
      load()
    } catch (e: any) {
      toast.error(e?.response?.data?.error || 'Gagal membatalkan roll')
    }
  }

  if (loading) return <LoadingSpinner />

  return (
    <div className="space-y-6 p-4 sm:p-6">
      <div className="flex flex-wrap items-center justify-between gap-3">
        <div>
          <div className="fn-label mb-1.5">PRODUKSI · ROLL SPUNLACE</div>
          <h1 className="text-xl font-semibold text-gray-900 dark:text-white sm:text-[28px] tracking-tight leading-tight">Roll Spunlace</h1>
          <p className="mt-1 text-sm text-gray-600 dark:text-gray-300">
            Catat roll yang keluar dari mesin spunlace: nomor, berat, dan grade-nya.
          </p>
        </div>
        <div className="flex flex-wrap gap-2">
          <button type="button" onClick={load} className="btn-secondary">
            <ArrowPathIcon className="mr-1.5 h-4 w-4" aria-hidden="true" /> Perbarui
          </button>
          <button type="button" onClick={() => setPemakaian(true)} className="btn-secondary">
            Pemakaian Bahan
          </button>
          <button type="button" onClick={() => setForm('new')} className="btn-primary">
            <PlusIcon className="mr-1.5 h-5 w-5" aria-hidden="true" /> Catat Roll
          </button>
        </div>
      </div>

      {ringkas && (
        <div className="grid grid-cols-1 gap-3 sm:grid-cols-2 lg:grid-cols-4">
          <Kartu label="Jumlah roll" nilai={String(ringkas.rolls)} />
          <Kartu label="Berat bersih" nilai={kg(ringkas.net_kg)} />
          <Kartu label="Berat kotor" nilai={kg(ringkas.gross_kg)} />
          <Kartu
            label="Per grade"
            nilai={(ringkas.by_grade || []).map((g: any) => `${g.grade}: ${g.rolls}`).join('  ') || '-'}
          />
        </div>
      )}

      <div className="card space-y-4 p-4 sm:p-6">
        <ListToolbar tools={tools} placeholder="Cari nomor roll, kain, shift" />
        <div className="overflow-x-auto">
          <table className="min-w-full text-sm">
            <thead className="bg-gray-50 text-xs uppercase text-gray-500 dark:bg-gray-900 dark:text-gray-400">
              <tr>
                <SortTh tools={tools} col="display_number" className="px-3 py-2 text-left">No. Roll</SortTh>
                <SortTh tools={tools} col="produced_at" className="px-3 py-2 text-left">Tanggal</SortTh>
                <SortTh tools={tools} col="product" className="px-3 py-2 text-left">Jenis Kain</SortTh>
                <SortTh tools={tools} col="work_order_number" className="px-3 py-2 text-left">SPK</SortTh>
                <SortTh tools={tools} col="shift" className="px-3 py-2 text-left">Shift</SortTh>
                <SortTh tools={tools} col="gross_weight_kg" align="right" className="px-3 py-2 text-right">Kotor</SortTh>
                <SortTh tools={tools} col="net_weight_kg" align="right" className="px-3 py-2 text-right">Bersih</SortTh>
                <SortTh tools={tools} col="stock_remaining_kg" align="right" className="px-3 py-2 text-right">Sisa di Stok</SortTh>
                <SortTh tools={tools} col="grade" className="px-3 py-2 text-left">Grade</SortTh>
                <SortTh tools={tools} col="status" className="px-3 py-2 text-left">Status</SortTh>
                <th className="px-3 py-2 text-right">Aksi</th>
              </tr>
            </thead>
            <tbody key={tools.rowsKey} className="ui-rows divide-y divide-gray-200 dark:divide-gray-700">
              {tools.rows.map((r) => (
                <tr key={r.id} className={r.status === 'cancelled' ? 'text-gray-400 line-through dark:text-gray-500' : ''}>
                  <td className="px-3 py-2 font-medium">
                    <button
                      type="button"
                      onClick={() => setDetail(r.id)}
                      className="text-primary-700 hover:underline dark:text-primary-300"
                      title="Lihat detail roll"
                    >
                      {r.display_number}
                    </button>
                    {r.cycle > 1 && <span className="ml-1 text-[11px] text-gray-400">putaran {r.cycle}</span>}
                  </td>
                  <td className="px-3 py-2">{tanggal(r.produced_at)}</td>
                  <td className="px-3 py-2">{[r.product_code, r.product_name].filter(Boolean).join(' - ')}</td>
                  <td className="px-3 py-2">{r.work_order_number || '-'}</td>
                  <td className="px-3 py-2">{r.shift || '-'}</td>
                  <td className="px-3 py-2 text-right tabular-nums">{kg(r.gross_weight_kg)}</td>
                  <td className="px-3 py-2 text-right tabular-nums font-medium">{kg(r.net_weight_kg)}</td>
                  <td className="px-3 py-2 text-right tabular-nums">
                    {r.batch_number ? (
                      <>
                        {kg(r.stock_remaining_kg)}
                        <span className="block text-[11px] text-gray-400">batch {r.batch_number}</span>
                      </>
                    ) : (
                      <span className="text-[11px] text-amber-700 dark:text-amber-300">belum masuk stok</span>
                    )}
                  </td>
                  <td className="px-3 py-2">
                    <span className={`rounded-full px-2 py-0.5 text-xs font-medium ${GRADE_CLASS[r.grade] || ''}`}>{r.grade}</span>
                  </td>
                  <td className="px-3 py-2">{STATUS_LABEL[r.status] || r.status}</td>
                  <td className="px-3 py-2">
                    <div className="flex flex-wrap justify-end gap-2">
                      {r.status === 'available' && (
                        <>
                          {r.roll_type === 'main' && (
                            <button type="button" onClick={() => setPotong(r)} className="text-xs font-medium text-primary-700 hover:underline dark:text-primary-300">Potong</button>
                          )}
                          <button type="button" onClick={() => setForm(r)} className="text-xs font-medium text-primary-700 hover:underline dark:text-primary-300">Ubah</button>
                          <button type="button" onClick={() => batalkan(r)} className="text-xs font-medium text-red-600 hover:underline dark:text-red-400">Batalkan</button>
                        </>
                      )}
                    </div>
                  </td>
                </tr>
              ))}
              {tools.rows.length === 0 && (
                <tr><td colSpan={9} className="px-3 py-10 text-center text-gray-500 dark:text-gray-400">Belum ada roll pada periode ini.</td></tr>
              )}
            </tbody>
          </table>
        </div>
      </div>

      {detail !== null && (
        <RollDetail
          id={detail}
          onClose={() => setDetail(null)}
          onBuka={(id) => setDetail(id)}
          onUbah={(r) => { setDetail(null); setForm(r) }}
          onPotong={(r) => { setDetail(null); setPotong(r) }}
        />
      )}

      {potong && (
        <SlitForm
          roll={potong}
          onClose={() => setPotong(null)}
          onSaved={() => { setPotong(null); load() }}
        />
      )}

      {pemakaian && (
        <PemakaianForm onClose={() => setPemakaian(false)} onSaved={load} />
      )}

      {form && (
        <RollForm
          roll={form === 'new' ? null : form}
          onClose={() => setForm(null)}
          onSaved={() => { setForm(null); load() }}
        />
      )}
    </div>
  )
}

const Kartu = ({ label, nilai }: { label: string; nilai: string }) => (
  <div className="card p-4">
    <p className="text-xs uppercase tracking-wide text-gray-500 dark:text-gray-400">{label}</p>
    <p className="mt-1 text-lg font-semibold text-gray-900 dark:text-white">{nilai}</p>
  </div>
)

// ---- Detail roll ----------------------------------------------------------
// Satu roll menyimpan lebih banyak daripada yang muat di baris tabel: setelan
// mesin, SPK dan shift yang membuatnya, potongan jumbo rollnya, dan ke mana
// kainnya pergi. Riwayat stok dibaca per nomor batch, jadi Surat Jalan dan
// permintaan bahan yang memotong stok roll ini tetap terlihat di sini.

const MUTASI_LABEL: Record<string, string> = {
  production_roll: 'Roll masuk stok',
  production_roll_cancel: 'Roll dibatalkan',
  roll_slitting: 'Dipotong jadi jumbo roll',
  roll_slitting_waste: 'Waste sliting',
  sales_order: 'Surat Jalan / penjualan',
  shipping: 'Pengiriman',
  shipping_order: 'Pengiriman',
  packing_list: 'Packing List',
  material_issue: 'Permintaan bahan',
  work_order: 'Dipakai SPK',
  transfer_order: 'Pemindahan gudang',
  stock_opname: 'Stok opname',
  manual: 'Mutasi manual',
}
const mutasiLabel = (m: Mutasi) =>
  MUTASI_LABEL[m.reference_type || ''] || MUTASI_LABEL[m.transaction_type] ||
  (m.direction === 'in' ? 'Masuk stok' : 'Keluar stok')

const waktu = (s: string | null) =>
  s ? new Date(s).toLocaleString('id-ID', { day: '2-digit', month: 'short', year: 'numeric', hour: '2-digit', minute: '2-digit' }) : '-'

interface Mutasi {
  id: number
  transaction_date: string | null
  transaction_type: string
  direction: 'in' | 'out'
  quantity: number
  uom: string
  reference_type: string | null
  reference_number: string | null
  location: string | null
  notes: string | null
  created_by_name: string | null
}

interface RollDetailData extends Roll {
  repeat_number: number | null
  parent_roll_id: number | null
  parent_number: string | null
  created_at?: string | null
  updated_at?: string | null
  children: (Roll & { stock_remaining_kg?: number })[]
  movements: Mutasi[]
  waste_slitting_kg: number
}

function RollDetail({ id, onClose, onBuka, onUbah, onPotong }: {
  id: number
  onClose: () => void
  onBuka: (id: number) => void
  onUbah: (r: Roll) => void
  onPotong: (r: Roll) => void
}) {
  const [d, setD] = useState<RollDetailData | null>(null)
  const [gagal, setGagal] = useState(false)

  useEffect(() => {
    let batal = false
    setD(null)
    setGagal(false)
    axiosInstance.get(`${API}/${id}`)
      .then((r) => { if (!batal) setD(r.data) })
      .catch(() => { if (!batal) setGagal(true) })
    return () => { batal = true }
  }, [id])

  const judul = d ? `Roll ${d.display_number}${d.roll_type === 'jumbo' ? ' (jumbo roll)' : ''}` : 'Detail roll'

  return (
    <AccessibleModal isOpen onClose={onClose} title={judul} size="full">
      {gagal && <p className="py-6 text-center text-sm text-red-600 dark:text-red-400">Gagal memuat detail roll.</p>}
      {!d && !gagal && <div className="py-10"><LoadingSpinner /></div>}

      {d && (
        <div className="space-y-5 text-sm">
          <div className="flex flex-wrap items-center gap-2">
            <span className={`rounded-full px-2 py-0.5 text-xs font-medium ${GRADE_CLASS[d.grade] || ''}`}>Grade {d.grade}</span>
            <span className="rounded-full bg-gray-100 px-2 py-0.5 text-xs font-medium text-gray-700 dark:bg-gray-800 dark:text-gray-200">
              {STATUS_LABEL[d.status] || d.status}
            </span>
            {d.is_trial && (
              <span className="rounded-full bg-amber-100 px-2 py-0.5 text-xs font-medium text-amber-800 dark:bg-amber-900/30 dark:text-amber-200">
                Uji jalan mesin
              </span>
            )}
            {d.cycle > 1 && <span className="text-xs text-gray-500 dark:text-gray-400">putaran deret ke-{d.cycle}</span>}
          </div>

          <Bagian judul="Identitas">
            <Baris label="Jenis kain" nilai={[d.product_code, d.product_name].filter(Boolean).join(' - ') || '-'} />
            <Baris label="Jenis roll" nilai={d.roll_type === 'jumbo' ? 'Jumbo roll (hasil sliting)' : 'Main roll (dari mesin)'} />
            {d.parent_number && (
              <Baris label="Dipotong dari" nilai={
                <button type="button" className="text-primary-700 hover:underline dark:text-primary-300"
                  onClick={() => d.parent_roll_id && onBuka(d.parent_roll_id)}>
                  main roll {d.parent_number}
                </button>
              } />
            )}
            <Baris label="SPK" nilai={d.work_order_number || (d.is_trial ? 'tanpa SPK (uji jalan mesin)' : '-')} />
            <Baris label="Mesin" nilai={d.machine_name || '-'} />
            <Baris label="Tanggal produksi" nilai={tanggal(d.produced_at)} />
            <Baris label="Shift" nilai={d.shift || '-'} />
          </Bagian>

          <Bagian judul="Timbangan & setelan mesin">
            <Baris label="Berat kotor" nilai={kg(d.gross_weight_kg)} />
            <Baris label="Berat bersih" nilai={kg(d.net_weight_kg)} />
            <Baris label="Berat cone" nilai={kg(Math.max(Number(d.gross_weight_kg || 0) - Number(d.net_weight_kg || 0), 0))} />
            <Baris label="Biaya per kg" nilai={
              d.unit_cost != null && d.unit_cost > 0
                ? `Rp ${angka(d.unit_cost)}`
                : <span className="text-amber-700 dark:text-amber-300">
                    belum diisi — kain ini masuk stok tanpa nilai
                  </span>
            } />
            <Baris label="Nilai kain" nilai={
              d.unit_cost != null && d.unit_cost > 0
                ? `Rp ${angka(Number(d.unit_cost) * Number(d.net_weight_kg || 0))}`
                : '-'
            } />
            <Baris label="Panjang" nilai={d.length_m != null ? `${angka(d.length_m)} m` : '-'} />
            <Baris label="Lebar" nilai={d.width_cm != null ? `${angka(d.width_cm)} cm` : '-'} />
            <Baris label="Gramasi" nilai={d.gramasi_gsm != null ? `${angka(d.gramasi_gsm)} g/m2` : '-'} />
            <Baris label="Ketebalan" nilai={d.thickness_micron != null ? `${angka(d.thickness_micron)} mikron` : '-'} />
            <Baris label="Kecepatan" nilai={d.speed_m_per_min != null ? `${angka(d.speed_m_per_min)} m/menit` : '-'} />
            <Baris label="Lama satu roll" nilai={d.minutes_per_roll != null ? `${angka(d.minutes_per_roll)} menit` : '-'} />
          </Bagian>

          <Bagian judul="Stok">
            <Baris label="No. batch" nilai={d.batch_number || 'belum masuk stok'} />
            <Baris label="Sisa di stok" nilai={d.batch_number ? kg(d.stock_remaining_kg) : '-'} />
            {d.waste_slitting_kg > 0 && <Baris label="Waste sliting" nilai={kg(d.waste_slitting_kg)} />}
            <Baris label="Dicatat oleh" nilai={d.created_by_name || '-'} />
            <Baris label="Dicatat pada" nilai={waktu(d.created_at || null)} />
          </Bagian>

          {d.notes && (
            <div>
              <div className="fn-label mb-1.5">CATATAN</div>
              <p className="whitespace-pre-wrap rounded-lg bg-gray-50 p-3 text-gray-700 dark:bg-gray-900 dark:text-gray-300">{d.notes}</p>
            </div>
          )}

          {d.children.length > 0 && (
            <div>
              <div className="fn-label mb-1.5">POTONGAN JUMBO ROLL ({d.children.length})</div>
              <div className="overflow-x-auto">
                <table className="min-w-full text-sm">
                  <thead className="bg-gray-50 text-xs uppercase text-gray-500 dark:bg-gray-900 dark:text-gray-400">
                    <tr>
                      <th className="px-3 py-2 text-left">No. Roll</th>
                      <th className="px-3 py-2 text-left">Tanggal</th>
                      <th className="px-3 py-2 text-right">Bersih</th>
                      <th className="px-3 py-2 text-right">Sisa di Stok</th>
                      <th className="px-3 py-2 text-left">Grade</th>
                      <th className="px-3 py-2 text-left">Status</th>
                    </tr>
                  </thead>
                  <tbody className="divide-y divide-gray-200 dark:divide-gray-700">
                    {d.children.map((c) => (
                      <tr key={c.id}>
                        <td className="px-3 py-2 font-medium">
                          <button type="button" className="text-primary-700 hover:underline dark:text-primary-300"
                            onClick={() => onBuka(c.id)}>{c.display_number}</button>
                        </td>
                        <td className="px-3 py-2">{tanggal(c.produced_at)}</td>
                        <td className="px-3 py-2 text-right tabular-nums">{kg(c.net_weight_kg)}</td>
                        <td className="px-3 py-2 text-right tabular-nums">{c.batch_number ? kg(c.stock_remaining_kg) : '-'}</td>
                        <td className="px-3 py-2">{c.grade}</td>
                        <td className="px-3 py-2">{STATUS_LABEL[c.status] || c.status}</td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>
            </div>
          )}

          <div>
            <div className="fn-label mb-1.5">RIWAYAT STOK</div>
            {d.movements.length === 0 ? (
              <p className="rounded-lg bg-gray-50 p-3 text-gray-600 dark:bg-gray-900 dark:text-gray-300">
                Belum ada mutasi stok untuk roll ini.
              </p>
            ) : (
              <div className="overflow-x-auto">
                <table className="min-w-full text-sm">
                  <thead className="bg-gray-50 text-xs uppercase text-gray-500 dark:bg-gray-900 dark:text-gray-400">
                    <tr>
                      <th className="px-3 py-2 text-left">Waktu</th>
                      <th className="px-3 py-2 text-left">Kegiatan</th>
                      <th className="px-3 py-2 text-left">Dokumen</th>
                      <th className="px-3 py-2 text-left">Gudang</th>
                      <th className="px-3 py-2 text-right">Masuk</th>
                      <th className="px-3 py-2 text-right">Keluar</th>
                    </tr>
                  </thead>
                  <tbody className="divide-y divide-gray-200 dark:divide-gray-700">
                    {d.movements.map((m) => (
                      <tr key={m.id}>
                        <td className="px-3 py-2 whitespace-nowrap">{waktu(m.transaction_date)}</td>
                        <td className="px-3 py-2">
                          {mutasiLabel(m)}
                          {m.notes && <span className="block text-[11px] text-gray-400">{m.notes}</span>}
                        </td>
                        <td className="px-3 py-2">{m.reference_number || '-'}</td>
                        <td className="px-3 py-2">{m.location || '-'}</td>
                        <td className="px-3 py-2 text-right tabular-nums">{m.direction === 'in' ? angka(m.quantity) : ''}</td>
                        <td className="px-3 py-2 text-right tabular-nums">{m.direction === 'out' ? angka(m.quantity) : ''}</td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>
            )}
          </div>

          {d.status === 'available' && (
            <div className="flex flex-wrap justify-end gap-2 border-t border-gray-200 pt-4 dark:border-gray-700">
              {d.roll_type === 'main' && (
                <button type="button" className="btn-secondary" onClick={() => onPotong(d)}>Potong</button>
              )}
              <button type="button" className="btn-secondary" onClick={() => onUbah(d)}>Ubah</button>
            </div>
          )}
        </div>
      )}
    </AccessibleModal>
  )
}

const Bagian = ({ judul, children }: { judul: string; children: React.ReactNode }) => (
  <div>
    <div className="fn-label mb-1.5">{judul.toUpperCase()}</div>
    <dl className="grid grid-cols-1 gap-x-6 gap-y-1.5 sm:grid-cols-2 lg:grid-cols-3">{children}</dl>
  </div>
)

const Baris = ({ label, nilai }: { label: string; nilai: React.ReactNode }) => (
  <div className="flex justify-between gap-3 border-b border-gray-100 py-1 dark:border-gray-800">
    <dt className="text-gray-500 dark:text-gray-400">{label}</dt>
    <dd className="text-right font-medium text-gray-900 dark:text-white">{nilai}</dd>
  </div>
)

function RollForm({ roll, onClose, onSaved }: { roll: Roll | null; onClose: () => void; onSaved: () => void }) {
  const [produk, setProduk] = useState<any[]>([])
  const [meta, setMeta] = useState<any>({ grades: [], machines: [], work_orders: [] })
  const [busy, setBusy] = useState(false)
  const [peringatan, setPeringatan] = useState<string | null>(null)
  const [f, setF] = useState({
    roll_number: roll ? String(roll.roll_number) : '',
    product_id: roll?.product_id ?? (null as number | string | null),
    work_order_id: roll?.work_order_id ? String(roll.work_order_id) : '',
    is_trial: !!roll?.is_trial,
    produced_at: roll?.produced_at || ymd(new Date()),
    shift: roll?.shift || '',
    machine_id: '' as string,
    gross_weight_kg: roll ? String(roll.gross_weight_kg) : '',
    net_weight_kg: roll ? String(roll.net_weight_kg) : '',
    length_m: roll?.length_m ? String(roll.length_m) : '',
    width_cm: roll?.width_cm ? String(roll.width_cm) : '',
    gramasi_gsm: roll?.gramasi_gsm ? String(roll.gramasi_gsm) : '',
    thickness_micron: roll?.thickness_micron ? String(roll.thickness_micron) : '',
    speed_m_per_min: roll?.speed_m_per_min ? String(roll.speed_m_per_min) : '',
    minutes_per_roll: roll?.minutes_per_roll ? String(roll.minutes_per_roll) : '',
    grade: roll?.grade || 'A',
    notes: roll?.notes || '',
  })
  const set = (k: keyof typeof f, v: any) => { setPeringatan(null); setF((p) => ({ ...p, [k]: v })) }

  useEffect(() => {
    axiosInstance.get('/api/products?status=active&per_page=2000')
      .then((r) => setProduk(r.data?.products || r.data?.items || []))
      .catch(() => toast.error('Gagal memuat daftar kain'))
    axiosInstance.get(`${API}/meta`).then((r) => {
      setMeta(r.data || {})
      if (!roll && (r.data?.machines || []).length === 1) setF((p) => ({ ...p, machine_id: String(r.data.machines[0].id) }))
      if (!roll && (r.data?.work_orders || []).length === 1) setF((p) => ({ ...p, work_order_id: String(r.data.work_orders[0].id) }))
    }).catch(() => undefined)
  }, [roll])

  useItemsChanged(() => reloadList('/api/products?status=active&per_page=2000', (d) => setProduk(d.products || d.items || [])))

  const cone = useMemo(() => produk.find((p: any) => p.id === Number(f.product_id))?.cone_weight_kg, [produk, f.product_id])
  const usulBerat = useMemo(() => beratDariGramasi(f.gramasi_gsm, f.width_cm, f.length_m), [f.gramasi_gsm, f.width_cm, f.length_m])
  const usulMenit = useMemo(() => menitDariSpeed(f.length_m, f.speed_m_per_min), [f.length_m, f.speed_m_per_min])

  const simpan = async (confirmDuplicate = false) => {
    const body = {
      roll_number: Number(f.roll_number),
      product_id: Number(f.product_id),
      work_order_id: f.work_order_id ? Number(f.work_order_id) : undefined,
      is_trial: f.is_trial,
      produced_at: f.produced_at,
      shift: f.shift || undefined,
      machine_id: f.machine_id ? Number(f.machine_id) : undefined,
      gross_weight_kg: Number(f.gross_weight_kg),
      net_weight_kg: Number(f.net_weight_kg),
      length_m: f.length_m ? Number(f.length_m) : undefined,
      width_cm: f.width_cm ? Number(f.width_cm) : undefined,
      gramasi_gsm: f.gramasi_gsm ? Number(f.gramasi_gsm) : undefined,
      thickness_micron: f.thickness_micron ? Number(f.thickness_micron) : undefined,
      speed_m_per_min: f.speed_m_per_min ? Number(f.speed_m_per_min) : undefined,
      minutes_per_roll: f.minutes_per_roll ? Number(f.minutes_per_roll) : undefined,
      grade: f.grade,
      notes: f.notes || undefined,
      confirm_duplicate: confirmDuplicate || undefined,
    }
    setBusy(true)
    try {
      if (roll) await axiosInstance.put(`${API}/${roll.id}`, body)
      else await axiosInstance.post(API, body)
      toast.success(roll ? 'Roll diperbarui' : 'Roll tercatat')
      onSaved()
    } catch (e: any) {
      const data = e?.response?.data
      if (data?.needs_confirmation) setPeringatan(data.error)
      else toast.error(data?.error || 'Gagal menyimpan roll')
    } finally {
      setBusy(false)
    }
  }

  return (
    <AccessibleModal isOpen onClose={onClose} title={roll ? `Ubah roll ${roll.display_number}` : 'Catat Roll Spunlace'} size="lg">
      <div className="grid grid-cols-1 gap-4 md:grid-cols-2">
        <div>
          <label className="mb-1 block text-sm font-medium">Nomor roll *</label>
          <input className="input-field" inputMode="numeric" value={f.roll_number}
                 onChange={(e) => set('roll_number', e.target.value.replace(/\D/g, ''))} placeholder="1 - 10000" />
          <p className="mt-1 text-xs text-gray-500 dark:text-gray-400">Ditulis sesuai nomor di roll. Deretnya kembali ke 1 setelah 10000.</p>
        </div>
        <div>
          <label className="mb-1 block text-sm font-medium">Jenis kain *</label>
          <SearchableSelect
            options={produk.map((p: any) => ({ id: p.id, code: p.code, name: p.name }))}
            value={f.product_id}
            onChange={(v) => set('product_id', v)}
            placeholder="Pilih kain"
            required
          />
        </div>
        <div>
          <label className="mb-1 block text-sm font-medium">SPK / NJO {!f.is_trial && '*'}</label>
          <select className="input-field" value={f.work_order_id} disabled={f.is_trial}
            onChange={(e) => set('work_order_id', e.target.value)}>
            <option value="">{f.is_trial ? '- Tanpa SPK -' : '- Pilih SPK -'}</option>
            {roll?.work_order_id && !(meta.work_orders || []).some((w: any) => w.id === roll.work_order_id) && (
              <option value={roll.work_order_id}>{roll.work_order_number}</option>
            )}
            {(meta.work_orders || []).map((w: any) => (
              <option key={w.id} value={w.id}>{w.wo_number}{w.product_name ? ` - ${w.product_name}` : ''}</option>
            ))}
          </select>
          {/* Uji jalan mesin memang belum punya job order, tapi kainnya tetap jadi
              dan tetap bisa dijual - jadi rollnya harus bisa dicatat tanpa SPK. */}
          <label className="mt-2 flex cursor-pointer items-center gap-2 text-sm text-gray-700 dark:text-gray-200">
            <input type="checkbox" checked={f.is_trial}
              onChange={(e) => { set('is_trial', e.target.checked); if (e.target.checked) set('work_order_id', '') }} />
            Roll dari uji jalan mesin (tanpa SPK)
          </label>
          <p className="mt-1 text-xs text-gray-500 dark:text-gray-400">
            {f.is_trial
              ? 'Tidak menambah realisasi SPK mana pun, tapi stok kainnya tetap masuk dan bisa dijual.'
              : 'Setiap roll harus menunjuk job order produksinya.'}
          </p>
        </div>
        <div>
          <label className="mb-1 block text-sm font-medium">Tanggal produksi *</label>
          <input type="date" className="input-field" value={f.produced_at} onChange={(e) => set('produced_at', e.target.value)} />
        </div>
        <div>
          <label className="mb-1 block text-sm font-medium">Shift</label>
          <select className="input-field" value={f.shift} onChange={(e) => set('shift', e.target.value)}>
            <option value="">- Pilih shift -</option>
            <option value="Pagi">Pagi (07-15)</option>
            <option value="Siang">Siang (15-23)</option>
            <option value="Malam">Malam (23-07)</option>
          </select>
        </div>
        <div>
          <label className="mb-1 block text-sm font-medium">Berat kotor (kg) *</label>
          <NumberInput className="input-field text-right" value={f.gross_weight_kg} onChange={(e: any) => set('gross_weight_kg', e.target.value)} />
          {cone ? <p className="mt-1 text-xs text-gray-500 dark:text-gray-400">Berat cone di spesifikasi kain ini {kg(cone)} - sebagai acuan saja.</p> : null}
        </div>
        <div>
          <label className="mb-1 block text-sm font-medium">Berat bersih (kg) *</label>
          <NumberInput className="input-field text-right" value={f.net_weight_kg} onChange={(e: any) => set('net_weight_kg', e.target.value)} />
          {!f.net_weight_kg && usulBerat > 0 && (
            <p className="mt-1 text-xs text-gray-500 dark:text-gray-400">
              Gramasi x lebar x panjang = {angka(usulBerat)} kg{' '}
              <button type="button" className="font-medium text-primary-700 hover:underline dark:text-primary-300"
                      onClick={() => set('net_weight_kg', String(usulBerat))}>pakai</button>
            </p>
          )}
        </div>
        <div>
          <label className="mb-1 block text-sm font-medium">Panjang (m)</label>
          <NumberInput className="input-field text-right" value={f.length_m} onChange={(e: any) => set('length_m', e.target.value)} />
        </div>
        <div>
          <label className="mb-1 block text-sm font-medium">Lebar (cm)</label>
          <NumberInput className="input-field text-right" value={f.width_cm} onChange={(e: any) => set('width_cm', e.target.value)} />
        </div>
        <div>
          <label className="mb-1 block text-sm font-medium">Gramasi (g/m&sup2;)</label>
          <NumberInput className="input-field text-right" value={f.gramasi_gsm} onChange={(e: any) => set('gramasi_gsm', e.target.value)} />
        </div>
        <div>
          <label className="mb-1 block text-sm font-medium">Thickness (milimicron)</label>
          <NumberInput className="input-field text-right" value={f.thickness_micron} onChange={(e: any) => set('thickness_micron', e.target.value)} />
        </div>
        <div>
          <label className="mb-1 block text-sm font-medium">Speed (meter/menit)</label>
          <NumberInput className="input-field text-right" value={f.speed_m_per_min} onChange={(e: any) => set('speed_m_per_min', e.target.value)} />
        </div>
        <div>
          <label className="mb-1 block text-sm font-medium">Waktu per roll (menit)</label>
          <NumberInput className="input-field text-right" value={f.minutes_per_roll} onChange={(e: any) => set('minutes_per_roll', e.target.value)} />
          {!f.minutes_per_roll && usulMenit > 0 && (
            <p className="mt-1 text-xs text-gray-500 dark:text-gray-400">
              Panjang : speed = {angka(usulMenit)} menit{' '}
              <button type="button" className="font-medium text-primary-700 hover:underline dark:text-primary-300"
                      onClick={() => set('minutes_per_roll', String(usulMenit))}>pakai</button>
            </p>
          )}
        </div>
        <div>
          <label className="mb-1 block text-sm font-medium">Grade *</label>
          <select className="input-field" value={f.grade} onChange={(e) => set('grade', e.target.value)}>
            {(meta.grades || []).map((g: any) => <option key={g.value} value={g.value}>{g.label}</option>)}
          </select>
        </div>
        {(meta.machines || []).length > 1 && (
          <div>
            <label className="mb-1 block text-sm font-medium">Mesin</label>
            <select className="input-field" value={f.machine_id} onChange={(e) => set('machine_id', e.target.value)}>
              <option value="">- Pilih mesin -</option>
              {meta.machines.map((m: any) => <option key={m.id} value={m.id}>{m.name}</option>)}
            </select>
          </div>
        )}
        <div className="md:col-span-2">
          <label className="mb-1 block text-sm font-medium">Catatan</label>
          <textarea className="input-field" rows={2} value={f.notes} onChange={(e) => set('notes', e.target.value)}
                    placeholder="Misalnya kendala mesin saat roll ini jalan" />
        </div>
      </div>

      {peringatan && (
        <div className="mt-4 rounded-lg border border-amber-200 bg-amber-50 p-4 dark:border-amber-800 dark:bg-amber-900/20">
          <p className="font-semibold text-amber-800 dark:text-amber-200">Nomor roll bentrok</p>
          <p className="mt-1 text-sm text-amber-800/90 dark:text-amber-200/90">{peringatan}</p>
          <button type="button" onClick={() => simpan(true)} disabled={busy}
                  className="btn-primary mt-3 disabled:opacity-50">Ya, simpan sebagai roll baru</button>
        </div>
      )}

      <div className="mt-6 flex flex-wrap justify-end gap-2">
        <button type="button" className="btn-secondary" onClick={onClose}>Batal</button>
        <button type="button" className="btn-primary disabled:opacity-50" disabled={busy} onClick={() => simpan(false)}>
          {busy ? 'Menyimpan...' : 'Simpan'}
        </button>
      </div>
    </AccessibleModal>
  )
}


interface Potongan { net: string; gross: string; grade: string; length_m: string; width_cm: string }

const potonganBaru = (grade: string): Potongan => ({ net: '', gross: '', grade, length_m: '', width_cm: '' })

function SlitForm({ roll, onClose, onSaved }: { roll: Roll; onClose: () => void; onSaved: () => void }) {
  const [baris, setBaris] = useState<Potongan[]>([potonganBaru(roll.grade)])
  const [waste, setWaste] = useState('')
  const [wasteMaterial, setWasteMaterial] = useState<number | string | null>(null)
  const [material, setMaterial] = useState<any[]>([])
  const [tanggal, setTanggal] = useState(ymd(new Date()))
  const [busy, setBusy] = useState(false)

  useEffect(() => {
    axiosInstance.get('/api/materials/?per_page=1000')
      .then((r) => setMaterial(r.data?.materials || r.data?.items || []))
      .catch(() => setMaterial([]))
  }, [])

  useItemsChanged(() => reloadList('/api/materials/?per_page=1000', (d) => setMaterial(d.materials || d.items || [])))

  const sisaAwal = roll.stock_remaining_kg ?? roll.net_weight_kg
  const totalPotongan = baris.reduce((s, b) => s + (Number(b.net) || 0), 0) + (Number(waste) || 0)
  const sisaSesudah = sisaAwal - totalPotongan
  const lebih = sisaSesudah < -0.001

  const set = (i: number, patch: Partial<Potongan>) => setBaris((p) => p.map((b, idx) => (idx === i ? { ...b, ...patch } : b)))

  const simpan = async () => {
    if (baris.every((b) => !(Number(b.net) > 0))) { toast.error('Isi berat bersih tiap potongan'); return }
    if (lebih) { toast.error('Jumlah potongan melebihi sisa main roll'); return }
    setBusy(true)
    try {
      const res = await axiosInstance.post(`${API}/${roll.id}/slit`, {
        slit_date: tanggal,
        waste_kg: Number(waste) || undefined,
        waste_material_id: Number(waste) > 0 && wasteMaterial ? Number(wasteMaterial) : undefined,
        rolls: baris.filter((b) => Number(b.net) > 0).map((b) => ({
          net_weight_kg: Number(b.net),
          gross_weight_kg: Number(b.gross) || undefined,
          grade: b.grade,
          length_m: Number(b.length_m) || undefined,
          width_cm: Number(b.width_cm) || undefined,
        })),
      })
      const anak = (res.data?.children || []).map((c: any) => c.display_number).join(', ')
      toast.success(`Main roll ${roll.display_number} dipotong jadi ${anak}`)
      onSaved()
    } catch (e: any) {
      toast.error(e?.response?.data?.error || 'Gagal menyimpan sliting')
    } finally {
      setBusy(false)
    }
  }

  return (
    <AccessibleModal isOpen onClose={onClose} title={`Potong main roll ${roll.display_number}`} size="lg">
      <div className="space-y-4 text-sm">
        <div className="rounded-lg bg-gray-50 p-3 dark:bg-gray-900/50">
          <p className="text-gray-700 dark:text-gray-200">
            {[roll.product_code, roll.product_name].filter(Boolean).join(' - ')} - sisa di stok <strong>{kg(sisaAwal)}</strong>.
          </p>
          <p className="mt-0.5 text-xs text-gray-500 dark:text-gray-400">
            Jumbo roll hasil potongan memakai nomor {roll.display_number} ditambah nomor urut potongan, dan tetap tertaut ke main roll ini.
          </p>
        </div>

        <div>
          <label className="mb-1 block text-sm font-medium">Tanggal sliting</label>
          <input type="date" className="input-field w-48" value={tanggal} onChange={(e) => setTanggal(e.target.value)} />
        </div>

        <div className="overflow-x-auto">
          <table className="min-w-full text-sm">
            <thead className="text-xs uppercase text-gray-500 dark:text-gray-400">
              <tr>
                <th className="px-2 py-1 text-left">No.</th>
                <th className="px-2 py-1 text-right">Berat Bersih (kg)</th>
                <th className="px-2 py-1 text-right">Berat Kotor (kg)</th>
                <th className="px-2 py-1 text-left">Grade</th>
                <th className="px-2 py-1 text-right">Panjang (m)</th>
                <th className="px-2 py-1 text-right">Lebar (cm)</th>
                <th />
              </tr>
            </thead>
            <tbody>
              {baris.map((b, i) => (
                <tr key={i}>
                  <td className="px-2 py-1 whitespace-nowrap text-gray-500 dark:text-gray-400">{roll.display_number}-{i + 1}</td>
                  <td className="px-2 py-1"><NumberInput className="input-field text-right" value={b.net} onChange={(e: any) => set(i, { net: e.target.value })} /></td>
                  <td className="px-2 py-1"><NumberInput className="input-field text-right" value={b.gross} onChange={(e: any) => set(i, { gross: e.target.value })} /></td>
                  <td className="px-2 py-1">
                    <select className="input-field" value={b.grade} onChange={(e) => set(i, { grade: e.target.value })}>
                      {['A', 'B', 'C'].map((g) => <option key={g} value={g}>{g}</option>)}
                    </select>
                  </td>
                  <td className="px-2 py-1"><NumberInput className="input-field text-right" value={b.length_m} onChange={(e: any) => set(i, { length_m: e.target.value })} /></td>
                  <td className="px-2 py-1"><NumberInput className="input-field text-right" value={b.width_cm} onChange={(e: any) => set(i, { width_cm: e.target.value })} /></td>
                  <td className="px-2 py-1">
                    {baris.length > 1 && (
                      <button type="button" onClick={() => setBaris((p) => p.filter((_, idx) => idx !== i))} className="text-xs text-red-600 hover:underline dark:text-red-400">Hapus</button>
                    )}
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
        <button type="button" onClick={() => setBaris((p) => [...p, potonganBaru(roll.grade)])} className="text-xs font-medium text-primary-700 hover:underline dark:text-primary-300">
          + Tambah potongan
        </button>

        <div className="grid grid-cols-1 gap-3 sm:grid-cols-2">
          <div>
            <label className="mb-1 block text-sm font-medium">Waste sliting (kg)</label>
            <NumberInput className="input-field text-right" value={waste} onChange={(e: any) => setWaste(e.target.value)} placeholder="0" />
          </div>
          <div>
            <label className="mb-1 block text-sm font-medium">Masuk sebagai material</label>
            <SearchableSelect
              options={material.map((m: any) => ({ id: m.id, code: m.code, name: m.name }))}
              value={wasteMaterial}
              onChange={(v) => setWasteMaterial(v)}
              placeholder="Opsional - mis. waste untuk campuran bantal"
            />
          </div>
        </div>

        <p className={`text-sm ${lebih ? 'text-red-600 dark:text-red-400' : 'text-gray-600 dark:text-gray-300'}`}>
          Total dipotong {kg(totalPotongan)} dari {kg(sisaAwal)} - sisa main roll {kg(Math.max(sisaSesudah, 0))}
          {sisaSesudah <= 0.001 && !lebih ? ' (main roll habis)' : ''}
          {lebih ? ' - melebihi sisa' : ''}
        </p>

        <div className="flex flex-wrap justify-end gap-2">
          <button type="button" className="btn-secondary" onClick={onClose}>Batal</button>
          <button type="button" className="btn-primary disabled:opacity-50" disabled={busy || lebih} onClick={simpan}>
            {busy ? 'Menyimpan...' : 'Simpan Sliting'}
          </button>
        </div>
      </div>
    </AccessibleModal>
  )
}

/**
 * Pemakaian bahan baku spunlace.
 *
 * Dari produksi 2026-11-24: bahan tidak selalu menjadi roll - ada yang dipakai
 * untuk uji jalan mesin, dan jumlahnya tidak sedikit. Bahan yang dipakai juga
 * tidak lenyap: sebagiannya jadi waste yang dikembalikan ke gudang dan dipakai
 * lagi (campuran bantal). Keduanya dicatat di sini, dalam satu dokumen.
 *
 * Yang dibuat di belakang layar tetap BON Permintaan Bahan, jadi stok berkurang
 * FIFO dan jurnalnya sama dengan BON biasa - ini pintu masuk, bukan jalur kedua.
 */
/** Baris bahan/waste di modal Pemakaian Bahan.
 *
 * Harus di luar komponen induknya. Waktu ditulis sebagai fungsi di dalam
 * PemakaianForm, React melihat JENIS komponen yang baru setiap kali induknya
 * render - jadi tiap ketikan membongkar dan memasang ulang isiannya, kursornya
 * lepas, dan ketikan berikutnya jatuh ke elemen yang sudah dibuang.
 */
function BarisBahan({ daftar, nilai, set, label }: any) {
  const ubah = (i: number, isi: any) =>
    set((p: any) => p.map((x: any, k: number) => (k === i ? { ...x, ...isi } : x)))
  return (
    <div className="space-y-2">
      {nilai.map((b: any, i: number) => (
        <div key={i} className="flex flex-wrap items-end gap-2">
          <div className="min-w-[14rem] flex-1">
            <select className="input w-full" value={b.material_id}
              onChange={(e) => ubah(i, { material_id: e.target.value })}>
              <option value="">Pilih {label}</option>
              {(daftar || []).map((m: any) => <option key={m.id} value={m.id}>{m.name}</option>)}
            </select>
          </div>
          <div className="w-32">
            {/* NumberInput mengirim event seperti input biasa (e.target.value),
                bukan nilainya langsung. Dipakai sebagai nilai, isiannya terisi
                "[object Object]" dan jumlahnya tidak pernah sampai ke server. */}
            {/* Tanpa kelas lebar, <input> memakai lebar bawaannya (~239px) dan
                menembus tepi modal - w-32 di pembungkusnya tidak menahannya. */}
            <NumberInput className="input w-full text-right" value={b.quantity} placeholder="kg"
              onChange={(e: any) => ubah(i, { quantity: e.target.value })} />
          </div>
          <button type="button" className="pb-2 text-xs text-red-600 hover:underline dark:text-red-400"
            onClick={() => set((p: any) => p.filter((_: any, k: number) => k !== i))}>Hapus</button>
        </div>
      ))}
      <button type="button" className="text-xs font-medium text-primary-700 hover:underline dark:text-primary-300"
        onClick={() => set((p: any) => [...p, { material_id: '', quantity: '' }])}>+ Tambah {label}</button>
    </div>
  )
}

/** Satu roll hasil uji jalan mesin, diisi di modal Pemakaian Bahan. */
interface RollUji {
  roll_number: string
  product_id: number | string | null
  grade: string
  length_m: string
  width_cm: string
  gramasi_gsm: string
  thickness_micron: string
  speed_m_per_min: string
  minutes_per_roll: string
  net_weight_kg: string
}

const rollUjiBaru = (): RollUji => ({
  roll_number: '', product_id: null, grade: 'A', length_m: '', width_cm: '',
  gramasi_gsm: '', thickness_micron: '', speed_m_per_min: '', minutes_per_roll: '', net_weight_kg: '',
})

export function PemakaianForm({ onClose, onSaved }: { onClose: () => void; onSaved: () => void }) {
  const [meta, setMeta] = useState<any>({ materials: [], waste_materials: [], work_orders: [] })
  const [busy, setBusy] = useState(false)
  const [keperluan, setKeperluan] = useState<'produksi' | 'uji'>('produksi')
  const [tanggal, setTanggal] = useState(ymd(new Date()))
  const [spk, setSpk] = useState('')
  const [catatan, setCatatan] = useState('')
  const [bahan, setBahan] = useState<{ material_id: string; quantity: string }[]>([{ material_id: '', quantity: '' }])
  const [waste, setWaste] = useState<{ material_id: string; quantity: string }[]>([])
  const [rolls, setRolls] = useState<RollUji[]>([])
  const [produk, setProduk] = useState<any[]>([])
  const [peringatan, setPeringatan] = useState<string | null>(null)
  // Bahannya diambil dari Area Produksi, bukan dari gudang penyimpanan - jadi
  // areanya harus disebut kalau ada lebih dari satu.
  const [area, setArea] = useState<string>('')

  useEffect(() => {
    axiosInstance.get(`${API}/meta`).then((r) => {
      setMeta(r.data || {})
      const daftar = r.data?.production_areas || []
      if (daftar.length === 1) setArea(String(daftar[0].id))
    }).catch(() => {})
  }, [])
  useEffect(() => {
    if (!rolls.length || produk.length) return
    axiosInstance.get('/api/products?status=active&per_page=2000')
      .then((r) => setProduk(r.data?.products || r.data?.items || []))
      .catch(() => toast.error('Gagal memuat daftar kain'))
  }, [rolls.length, produk.length])

  useItemsChanged(() => { reloadList(`${API}/meta`, (d) => setMeta(d || {})); if (produk.length) reloadList('/api/products?status=active&per_page=2000', (d) => setProduk(d.products || d.items || [])) })

  const totalBahan = bahan.reduce((a, b) => a + (Number(b.quantity) || 0), 0)
  const totalWaste = waste.reduce((a, b) => a + (Number(b.quantity) || 0), 0)
  const komposisi = useMemo(() => {
    if (!totalBahan) return []
    const nama = (id: string) => (meta.materials || []).find((m: any) => String(m.id) === String(id))?.name || ''
    return bahan
      .filter((b) => b.material_id && Number(b.quantity) > 0)
      .map((b) => ({ nama: nama(b.material_id), pct: Math.round((Number(b.quantity) / totalBahan) * 1000) / 10 }))
  }, [bahan, totalBahan, meta.materials])
  // Baris roll yang benar-benar diisi. Baris kosong tidak dikirim supaya operator
  // bisa menambah baris lebih dulu tanpa dipaksa mengisinya.
  const rollSiap = rolls.filter((x) => x.roll_number && x.product_id)
  const rollKurang = rolls.some((x) => (x.roll_number || x.product_id) && !(x.roll_number && x.product_id))
  const perluArea = (meta.production_areas || []).length > 1
  const siap = bahan.some((b) => b.material_id && Number(b.quantity) > 0)
    && (keperluan === 'uji' || !!spk) && !rollKurang && (!perluArea || !!area)

  const simpan = async (confirmDuplicate = false) => {
    setBusy(true)
    try {
      const r = await axiosInstance.post(`${API}/material-usage`, {
        keperluan,
        zone_id: area ? Number(area) : undefined,
        used_at: tanggal,
        work_order_id: spk || null,
        notes: catatan || null,
        items: bahan.filter((b) => b.material_id && Number(b.quantity) > 0)
          .map((b) => ({ material_id: Number(b.material_id), quantity: Number(b.quantity) })),
        waste: waste.filter((b) => b.material_id && Number(b.quantity) > 0)
          .map((b) => ({ material_id: Number(b.material_id), quantity: Number(b.quantity) })),
        rolls: rollSiap.map((x) => ({
          roll_number: Number(x.roll_number),
          product_id: Number(x.product_id),
          grade: x.grade,
          length_m: x.length_m || undefined,
          width_cm: x.width_cm || undefined,
          gramasi_gsm: x.gramasi_gsm || undefined,
          thickness_micron: x.thickness_micron || undefined,
          speed_m_per_min: x.speed_m_per_min || undefined,
          minutes_per_roll: x.minutes_per_roll || undefined,
          net_weight_kg: x.net_weight_kg || undefined,
          confirm_duplicate: confirmDuplicate || undefined,
        })),
      })
      const jadi = (r.data?.rolls || []).length
      toast.success(jadi ? `Pemakaian tercatat, ${jadi} roll uji masuk stok` : 'Pemakaian bahan tercatat, stok sudah berkurang')
      onSaved()
      onClose()
    } catch (e: any) {
      const data = e?.response?.data
      if (data?.needs_confirmation) setPeringatan(data.error)
      else toast.error(data?.error || 'Gagal mencatat pemakaian bahan')
    } finally {
      setBusy(false)
    }
  }

  return (
    <AccessibleModal isOpen onClose={onClose} title="Pemakaian Bahan Spunlace" size="full">
      <div className="space-y-5">
        <div className="grid grid-cols-1 gap-4 sm:grid-cols-3">
          <div>
            <label className="fn-label mb-1 block">Tanggal</label>
            <input type="date" className="input w-full" value={tanggal} onChange={(e) => setTanggal(e.target.value)} />
          </div>
          <div>
            <label className="fn-label mb-1 block">Keperluan</label>
            <select className="input w-full" value={keperluan}
              onChange={(e) => { setKeperluan(e.target.value as 'produksi' | 'uji'); if (e.target.value !== 'uji') setRolls([]) }}>
              <option value="produksi">Produksi (jadi roll)</option>
              <option value="uji">Uji jalan mesin (boleh jadi roll)</option>
            </select>
          </div>
          <div>
            <label className="fn-label mb-1 block">SPK / NJO {keperluan === 'produksi' && <span className="text-red-500">*</span>}</label>
            <select className="input w-full" value={spk} onChange={(e) => setSpk(e.target.value)}>
              <option value="">{keperluan === 'uji' ? 'Tanpa SPK' : 'Pilih SPK'}</option>
              {(meta.work_orders || []).map((w: any) => (
                <option key={w.id} value={w.id}>{w.wo_number} — {w.product_name}</option>
              ))}
            </select>
          </div>
          {(meta.production_areas || []).length > 1 && (
            <div>
              <label className="fn-label mb-1 block">Area produksi <span className="text-red-500">*</span></label>
              <select className="input w-full" value={area} onChange={(e) => setArea(e.target.value)}>
                <option value="">Pilih area</option>
                {meta.production_areas.map((a: any) => (
                  <option key={a.id} value={a.id}>
                    {a.name}{a.item_count > 0 ? ` — ${a.item_count} barang` : ' — kosong'}
                  </option>
                ))}
              </select>
            </div>
          )}
        </div>

        <div>
          <p className="fn-label mb-2">Bahan dipakai dari area produksi</p>
          <BarisBahan daftar={meta.materials} nilai={bahan} set={setBahan} label="bahan" />
        </div>

        <div>
          <p className="fn-label mb-2">Hasil waste (kembali ke area produksi)</p>
          <p className="mb-2 text-xs text-gray-500 dark:text-gray-400">
            Waste yang dikembalikan ke gudang bahan baku dan masih dipakai lagi. Yang kembali tidak dihitung sebagai susut.
          </p>
          {waste.length === 0 ? (
            <button type="button" className="text-xs font-medium text-primary-700 hover:underline dark:text-primary-300"
              onClick={() => setWaste([{ material_id: '', quantity: '' }])}>+ Tambah waste</button>
          ) : <BarisBahan daftar={meta.waste_materials} nilai={waste} set={setWaste} label="waste" />}
        </div>

        {/* Uji jalan mesin sering tetap menghasilkan kain yang bisa dijual. Rollnya
            diisi di sini juga - lembar harian spunlace memang satu kertas, bukan
            dua halaman terpisah. Roll produksi tetap lewat tombol Catat Roll
            karena harus menunjuk SPK. */}
        {keperluan === 'uji' && (
          <div>
            <p className="fn-label mb-2">Roll hasil uji jalan mesin</p>
            <p className="mb-2 text-xs text-gray-500 dark:text-gray-400">
              Kalau ujinya menghasilkan roll, catat di sini. Rollnya masuk stok Gudang Kain dan bisa dijual
              seperti roll lain, tanpa menambah realisasi SPK mana pun.
            </p>
            {rolls.length === 0 ? (
              <button type="button" className="text-xs font-medium text-primary-700 hover:underline dark:text-primary-300"
                onClick={() => setRolls([rollUjiBaru()])}>+ Tambah roll</button>
            ) : (
              <div className="space-y-3">
                {rolls.map((x, i) => {
                  const usulBerat = beratDariGramasi(x.gramasi_gsm, x.width_cm, x.length_m)
                  const usulMenit = menitDariSpeed(x.length_m, x.speed_m_per_min)
                  const ubah = (k: keyof RollUji, v: any) => {
                    setPeringatan(null)
                    setRolls((p) => p.map((y, n) => (n === i ? { ...y, [k]: v } : y)))
                  }
                  return (
                    <div key={i} className="rounded-lg border border-gray-200 p-3 dark:border-gray-700">
                      <div className="grid grid-cols-2 gap-3 md:grid-cols-4 xl:grid-cols-5">
                        <div>
                          <label className="mb-1 block text-xs font-medium">No. roll *</label>
                          <input className="input w-full" inputMode="numeric" value={x.roll_number}
                            onChange={(e) => ubah('roll_number', e.target.value.replace(/\D/g, ''))} placeholder="1 - 10000" />
                        </div>
                        <div className="col-span-2">
                          <label className="mb-1 block text-xs font-medium">Jenis kain *</label>
                          <SearchableSelect
                            options={produk.map((p: any) => ({ id: p.id, code: p.code, name: p.name }))}
                            value={x.product_id} onChange={(v) => ubah('product_id', v)} placeholder="Pilih kain" />
                        </div>
                        <div>
                          <label className="mb-1 block text-xs font-medium">Status</label>
                          <select className="input w-full" value={x.grade} onChange={(e) => ubah('grade', e.target.value)}>
                            {(meta.grades || [{ value: 'A', label: 'A' }, { value: 'B', label: 'B' }]).map((g: any) => (
                              <option key={g.value} value={g.value}>{g.label}</option>
                            ))}
                          </select>
                        </div>
                        <div>
                          <label className="mb-1 block text-xs font-medium">Panjang (m)</label>
                          <NumberInput className="input w-full text-right" value={x.length_m} onChange={(e: any) => ubah('length_m', e.target.value)} />
                        </div>
                        <div>
                          <label className="mb-1 block text-xs font-medium">Lebar (cm)</label>
                          <NumberInput className="input w-full text-right" value={x.width_cm} onChange={(e: any) => ubah('width_cm', e.target.value)} />
                        </div>
                        <div>
                          <label className="mb-1 block text-xs font-medium">Gramasi (g/m&sup2;)</label>
                          <NumberInput className="input w-full text-right" value={x.gramasi_gsm} onChange={(e: any) => ubah('gramasi_gsm', e.target.value)} />
                        </div>
                        <div>
                          <label className="mb-1 block text-xs font-medium">Thickness (milimicron)</label>
                          <NumberInput className="input w-full text-right" value={x.thickness_micron} onChange={(e: any) => ubah('thickness_micron', e.target.value)} />
                        </div>
                        <div>
                          <label className="mb-1 block text-xs font-medium">Speed (m/menit)</label>
                          <NumberInput className="input w-full text-right" value={x.speed_m_per_min} onChange={(e: any) => ubah('speed_m_per_min', e.target.value)} />
                        </div>
                        <div>
                          <label className="mb-1 block text-xs font-medium">Waktu/roll (menit)</label>
                          <NumberInput className="input w-full text-right" value={x.minutes_per_roll} onChange={(e: any) => ubah('minutes_per_roll', e.target.value)}
                            placeholder={usulMenit ? angka(usulMenit) : ''} />
                        </div>
                        <div>
                          <label className="mb-1 block text-xs font-medium">Berat bersih (kg)</label>
                          <NumberInput className="input w-full text-right" value={x.net_weight_kg} onChange={(e: any) => ubah('net_weight_kg', e.target.value)}
                            placeholder={usulBerat ? angka(usulBerat) : ''} />
                        </div>
                      </div>
                      <div className="mt-2 flex flex-wrap items-center justify-between gap-2">
                        <p className="text-xs text-gray-500 dark:text-gray-400">
                          {x.net_weight_kg
                            ? `Masuk stok ${angka(Number(x.net_weight_kg))} kg`
                            : usulBerat
                              ? `Berat belum diisi - dihitung dari gramasi x lebar x panjang: ${angka(usulBerat)} kg`
                              : 'Isi beratnya, atau lengkapi gramasi, lebar dan panjangnya supaya beratnya bisa dihitung'}
                          {usulMenit > 0 && !x.minutes_per_roll && ` - waktu dari panjang : speed ${angka(usulMenit)} menit`}
                        </p>
                        <button type="button" className="text-xs text-red-600 hover:underline dark:text-red-400"
                          onClick={() => setRolls((p) => p.filter((_, n) => n !== i))}>Hapus roll</button>
                      </div>
                    </div>
                  )
                })}
                <button type="button" className="text-xs font-medium text-primary-700 hover:underline dark:text-primary-300"
                  onClick={() => setRolls((p) => [...p, rollUjiBaru()])}>+ Tambah roll</button>
              </div>
            )}
          </div>
        )}

        <div>
          <label className="fn-label mb-1 block">Catatan</label>
          <input className="input w-full" value={catatan} onChange={(e) => setCatatan(e.target.value)}
            placeholder={keperluan === 'uji' ? 'mis. uji mesin setelah ganti conveyor' : 'opsional'} />
        </div>

        <div className="rounded-lg bg-gray-50 px-3 py-2 text-sm text-gray-700 dark:bg-gray-900 dark:text-gray-200">
          <p>
            Keluar <span className="font-semibold">{kg(totalBahan)}</span>
            {totalWaste > 0 && <> · waste kembali <span className="font-semibold">{kg(totalWaste)}</span> · selisih <span className="font-semibold">{kg(totalBahan - totalWaste)}</span></>}
          </p>
          {/* Komposisi campurannya, terbaca sambil mengetik - rayon berapa persen,
              polyester berapa persen dari total pemakaian. */}
          {komposisi.length > 1 && (
            <p className="mt-1 text-xs text-gray-600 dark:text-gray-300">
              Komposisi: {komposisi.map((k) => `${k.nama} ${k.pct}%`).join(' · ')}
            </p>
          )}
        </div>

        {peringatan && (
          <div className="rounded-lg border border-amber-200 bg-amber-50 p-4 dark:border-amber-800 dark:bg-amber-900/20">
            <p className="font-semibold text-amber-800 dark:text-amber-200">Nomor roll bentrok</p>
            <p className="mt-1 text-sm text-amber-800/90 dark:text-amber-200/90">{peringatan}</p>
            <button type="button" onClick={() => simpan(true)} disabled={busy}
              className="btn-primary mt-3 disabled:opacity-50">Ya, simpan sebagai roll baru</button>
          </div>
        )}

        <div className="flex flex-wrap items-center justify-end gap-2">
          {rollKurang && (
            <p className="mr-auto text-xs text-amber-700 dark:text-amber-300">
              Ada baris roll yang nomor atau jenis kainnya belum diisi.
            </p>
          )}
          <button type="button" className="btn-secondary" onClick={onClose}>Batal</button>
          <button type="button" className="btn-primary disabled:opacity-50" disabled={busy || !siap} onClick={() => simpan(false)}>
            {busy ? 'Menyimpan...' : 'Simpan Pemakaian'}
          </button>
        </div>
      </div>
    </AccessibleModal>
  )
}
