/**
 * Kerangka layar data bergaya Accurate Online, dipakai Pengguna dan Akses Grup:
 * daftar memenuhi halaman, tiap data terbuka sebagai tab di atasnya, dan tombol
 * simpan, lainnya, serta hapus berdiri di sisi kanan.
 */
import { useEffect, useRef, useState, type ComponentType, type ReactNode, type SVGProps } from 'react'
import { ArrowPathIcon, EllipsisHorizontalCircleIcon, ListBulletIcon, MagnifyingGlassIcon, PlusIcon, TrashIcon, XMarkIcon } from '@heroicons/react/24/outline'
import { Save, type LucideIcon } from 'lucide-react'
import { confirmDialog } from '../ui'

type Ikon = ComponentType<SVGProps<SVGSVGElement>> | LucideIcon
export interface TabBuka { kunci: string; id: number | null; judul: string; berubah: boolean }

export const kotak = 'w-full rounded border border-gray-300 bg-white px-2.5 py-1.5 text-sm text-gray-900 dark:border-gray-600 dark:bg-gray-800 dark:text-white'
export const centang = 'h-[18px] w-[18px] rounded border-gray-300 text-primary-600'
export const kepalaTabel = 'bg-slate-600 text-white dark:bg-slate-700'

/** Tab data yang sedang terbuka. `kunci` tetap walau data baru sudah punya id, supaya isian tidak hilang. */
export function useTabBuka() {
  const [tabs, setTabs] = useState<TabBuka[]>([])
  const [aktif, setAktif] = useState('daftar')
  const urut = useRef(0)
  return {
    tabs, aktif, setAktif,
    buka: (id: number | null, judul: string) => {
      const ada = tabs.find((t) => (id === null ? t.id === null : t.id === id))
      if (ada) { setAktif(ada.kunci); return }
      const kunci = `t${++urut.current}`
      setTabs((s) => [...s, { kunci, id, judul, berubah: false }]); setAktif(kunci)
    },
    ubah: (kunci: string, x: Partial<TabBuka>) => setTabs((s) => {
      const lama = s.find((t) => t.kunci === kunci)
      if (!lama || (Object.keys(x) as (keyof TabBuka)[]).every((k) => lama[k] === x[k])) return s
      return s.map((t) => (t.kunci === kunci ? { ...t, ...x } : t))
    }),
    tutup: async (kunci: string, tanpaTanya = false) => {
      const t = tabs.find((x) => x.kunci === kunci)
      if (!t || (t.berubah && !tanpaTanya && !(await confirmDialog(`Perubahan pada "${t.judul}" belum disimpan. Tutup saja?`)))) return
      setTabs((s) => s.filter((x) => x.kunci !== kunci)); setAktif((a) => (a === kunci ? 'daftar' : a))
    },
  }
}

export function StripTab({ tabs, aktif, setAktif, tutup }: Pick<ReturnType<typeof useTabBuka>, 'tabs' | 'aktif' | 'setAktif' | 'tutup'>) {
  return (
    <div className="flex items-end gap-1 overflow-x-auto overflow-y-hidden border-b border-gray-300 px-2 pt-2 dark:border-gray-600">
      <button type="button" onClick={() => setAktif('daftar')} aria-label="Daftar" title="Daftar" aria-current={aktif === 'daftar'}
              className={`rounded-t px-3.5 py-2 ${aktif === 'daftar' ? '-mb-px border border-b-0 border-gray-300 bg-white text-gray-800 dark:border-gray-600 dark:bg-gray-800 dark:text-white' : 'bg-[#5cb82c] text-white hover:bg-[#4ea023]'}`}>
        <ListBulletIcon className="h-5 w-5" />
      </button>
      {tabs.map((t) => (
        <div key={t.kunci} className={`flex shrink-0 items-center rounded-t border border-b-0 text-sm ${aktif === t.kunci
          ? '-mb-px border-gray-300 border-t-2 border-t-primary-600 bg-white text-gray-900 dark:border-gray-600 dark:border-t-primary-400 dark:bg-gray-800 dark:text-white'
          : 'border-gray-300 bg-gray-200 text-gray-600 dark:border-gray-600 dark:bg-gray-700 dark:text-gray-300'}`}>
          <button type="button" onClick={() => setAktif(t.kunci)} className="py-2 pl-3 pr-1">{t.berubah && '*'}{t.judul}</button>
          <button type="button" onClick={() => tutup(t.kunci)} aria-label={`Tutup ${t.judul}`} className="p-1.5 hover:text-red-600"><XMarkIcon className="h-3.5 w-3.5" strokeWidth={2.5} /></button>
        </div>
      ))}
    </div>
  )
}

/** Tab kecil di dalam satu data, mis. Umum | Hak Akses. */
export function TabDalam<T extends string>({ pilihan, nilai, onPilih }: { pilihan: [T, string][]; nilai: T; onPilih: (t: T) => void }) {
  return (
    <div role="tablist" className="flex gap-1">
      {pilihan.map(([k, t]) => (
        <button key={k} type="button" role="tab" aria-selected={nilai === k} onClick={() => onPilih(k)}
                className={`rounded-t border border-b-0 px-4 py-1.5 text-sm ${nilai === k
                  ? 'relative z-10 -mb-px border-gray-300 bg-white font-semibold text-gray-900 dark:border-gray-600 dark:bg-gray-800 dark:text-white'
                  : 'border-transparent bg-gray-200 text-gray-600 dark:bg-gray-700 dark:text-gray-300'}`}>{t}</button>
      ))}
    </div>
  )
}

export function AlatDaftar({ onBaru, onMuat, cari, setCari, jumlah, namaBaru, children }: {
  onBaru: () => void; onMuat: () => void; cari: string; setCari: (s: string) => void; jumlah: number; namaBaru: string; children?: ReactNode
}) {
  return (
    <div className="flex flex-wrap items-center gap-2 p-3">
      <button type="button" onClick={onBaru} aria-label={namaBaru} title={namaBaru} className="rounded bg-primary-700 px-4 py-1.5 text-white hover:bg-primary-800"><PlusIcon className="h-5 w-5" strokeWidth={3} /></button>
      <button type="button" onClick={onMuat} aria-label="Muat ulang" title="Muat ulang" className="rounded border border-primary-600 bg-white px-2.5 py-1.5 text-primary-700 dark:bg-gray-800 dark:text-primary-300"><ArrowPathIcon className="h-5 w-5" /></button>
      {children}
      <div className="relative ml-auto w-60">
        <input className={`${kotak} pr-8`} value={cari} onChange={(e) => setCari(e.target.value)} placeholder="Cari..." aria-label="Cari" />
        <MagnifyingGlassIcon className="pointer-events-none absolute right-2 top-2 h-4 w-4 text-gray-500" />
      </div>
      <span className="min-w-[3.5rem] rounded border border-gray-300 bg-gray-50 px-2.5 py-1.5 text-right text-sm tabular-nums text-gray-600 dark:border-gray-600 dark:bg-gray-800 dark:text-gray-300" title="Jumlah baris">{jumlah}</span>
    </div>
  )
}

export function BarisIsian({ label, wajib, children }: { label: string; wajib?: boolean; children: ReactNode }) {
  return (
    <div className="grid gap-1 sm:grid-cols-[11rem_minmax(0,1fr)] sm:items-start sm:gap-4">
      <span className="text-sm text-gray-800 dark:text-gray-200 sm:pt-1.5">{label}{wajib && <span className="text-red-600"> *</span>}</span>
      <div className="max-w-xl">{children}</div>
    </div>
  )
}

/** Klik di luar menutup daftar pilihan. */
export function useTutupLuar(tutup: () => void) {
  const ref = useRef<HTMLDivElement>(null)
  const fn = useRef(tutup)
  fn.current = tutup
  useEffect(() => {
    const h = (e: MouseEvent) => { if (!ref.current?.contains(e.target as Node)) fn.current() }
    document.addEventListener('mousedown', h)
    return () => document.removeEventListener('mousedown', h)
  }, [])
  return ref
}

export function Pemilih({ label, pilihan, nilai, onUbah }: {
  label: string; pilihan: { id: number; nama: string; ket?: string }[]; nilai: number[]; onUbah: (n: number[]) => void
}) {
  const [cari, setCari] = useState('')
  const [buka, setBuka] = useState(false)
  const ref = useTutupLuar(() => setBuka(false))
  const q = cari.trim().toLowerCase()
  const sisa = pilihan.filter((p) => !nilai.includes(p.id) && (!q || `${p.nama} ${p.ket || ''}`.toLowerCase().includes(q)))
  const ambil = (id: number) => { onUbah([...nilai, id]); setCari('') }
  return (
    <div ref={ref} className="relative">
      <div className="relative">
        <input className={`${kotak} pr-8`} value={cari} aria-label={label} placeholder="Cari/Pilih..." onFocus={() => setBuka(true)}
               onChange={(e) => { setCari(e.target.value); setBuka(true) }}
               onKeyDown={(e) => { if (e.key === 'Enter') { e.preventDefault(); if (sisa[0]) ambil(sisa[0].id) } else if (e.key === 'Escape') setBuka(false) }} />
        <MagnifyingGlassIcon className="pointer-events-none absolute right-2 top-2 h-4 w-4 text-gray-600" />
      </div>
      {buka && (
        <ul className="absolute z-20 mt-1 max-h-56 w-full overflow-y-auto rounded border border-gray-300 bg-white py-1 text-sm shadow-lg dark:border-gray-600 dark:bg-gray-800">
          {sisa.map((p) => (
            <li key={p.id}><button type="button" onClick={() => ambil(p.id)} className="block w-full px-3 py-1.5 text-left text-gray-800 hover:bg-primary-50 dark:text-gray-100 dark:hover:bg-gray-700">
              {p.nama}{p.ket && <span className="ml-2 text-xs text-gray-500">{p.ket}</span>}</button></li>
          ))}
          {!sisa.length && <li className="px-3 py-1.5 text-gray-500">Tidak ada pilihan.</li>}
        </ul>
      )}
      {nilai.length > 0 && (
        <div className="mt-2 flex flex-wrap gap-1.5">
          {nilai.map((id) => {
            const p = pilihan.find((x) => x.id === id)
            return p && (
              <span key={id} className="flex items-center gap-1 rounded bg-slate-200 py-1 pl-2 pr-1 text-sm text-slate-800 dark:bg-slate-700 dark:text-slate-100">
                {p.nama}<button type="button" onClick={() => onUbah(nilai.filter((x) => x !== id))} aria-label={`Lepas ${p.nama}`} className="rounded p-0.5 hover:bg-slate-300 dark:hover:bg-slate-600"><XMarkIcon className="h-3.5 w-3.5" /></button>
              </span>
            )
          })}
        </div>
      )}
    </div>
  )
}

/** Isi satu data dengan deretan tombol di sisi kanan (di layar kecil: di bawah). */
export function LembarData({ tab, children, tombol }: { tab?: ReactNode; children: ReactNode; tombol: ReactNode }) {
  return (
    <div className="flex flex-col gap-3 p-3 lg:flex-row">
      <div className="min-w-0 flex-1">{tab}
        <div className="min-h-[26rem] rounded-b rounded-tr border border-gray-300 bg-white dark:border-gray-600 dark:bg-gray-800">{children}</div>
      </div>
      <div className="flex shrink-0 gap-3 lg:w-20 lg:flex-col lg:pt-8">{tombol}</div>
    </div>
  )
}

export function TombolSisi({ ikon: I, label, warna, onClick, disabled, alasan }: {
  ikon: Ikon; label: string; warna: 'simpan' | 'hapus'; onClick: () => void; disabled?: boolean; alasan?: string
}) {
  return (
    <button type="button" onClick={onClick} disabled={disabled} aria-label={label} title={disabled && alasan ? alasan : label}
            className={`flex h-14 w-20 items-center justify-center rounded ${disabled
              ? 'cursor-not-allowed bg-gray-300 text-gray-500 dark:bg-gray-700' : warna === 'simpan' ? 'bg-primary-700 text-white shadow hover:bg-primary-800' : 'bg-red-600 text-white shadow hover:bg-red-700'}`}>
      <I className="h-7 w-7" />
    </button>
  )
}

export const TombolSimpan = (p: { onClick: () => void; disabled?: boolean; alasan?: string }) =>
  <TombolSisi ikon={Save} label="Simpan" warna="simpan" onClick={p.onClick} disabled={p.disabled} alasan={p.alasan} />

export const TombolHapus = (p: { onClick: () => void; disabled?: boolean; alasan?: string; label?: string }) =>
  <TombolSisi ikon={TrashIcon} label={p.label || 'Hapus'} warna="hapus" onClick={p.onClick} disabled={p.disabled} alasan={p.alasan} />

export function MenuSisi({ pilihan }: { pilihan: { label: string; ket?: string; onClick: () => void }[] }) {
  const [buka, setBuka] = useState(false)
  const ref = useTutupLuar(() => setBuka(false))
  if (!pilihan.length) return null
  return (
    <div ref={ref} className="relative">
      <button type="button" onClick={() => setBuka(!buka)} aria-label="Lainnya" title="Lainnya" aria-expanded={buka}
              className="flex h-14 w-20 items-center justify-center rounded border border-[#5fc46c] bg-[#9be3a3] text-[#14532d] shadow hover:bg-[#84d98e]"><EllipsisHorizontalCircleIcon className="h-7 w-7" /></button>
      {buka && (
        <ul className="absolute right-0 z-20 mt-1 w-72 rounded border border-gray-300 bg-white py-1 text-sm shadow-lg dark:border-gray-600 dark:bg-gray-800">
          {pilihan.map((p) => (
            <li key={p.label}><button type="button" onClick={() => { setBuka(false); p.onClick() }} className="block w-full px-3 py-2 text-left text-gray-800 hover:bg-gray-100 dark:text-gray-100 dark:hover:bg-gray-700">
              {p.label}{p.ket && <span className="block text-xs text-gray-500 dark:text-gray-400">{p.ket}</span>}</button></li>
          ))}
        </ul>
      )}
    </div>
  )
}
