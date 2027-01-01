/**
 * Kerangka layar data dipakai Pengguna dan Akses Grup: daftar, lalu tiap data
 * terbuka sebagai tab sendiri supaya beberapa bisa dikerjakan bergantian.
 */
import { useEffect, useRef, useState, type ReactNode } from 'react'
import { ChevronDownIcon, MagnifyingGlassIcon, PlusIcon, TrashIcon, XMarkIcon } from '@heroicons/react/24/outline'
import { Save } from 'lucide-react'
import { confirmDialog } from '../ui'
import { PageHeader, Segmented } from '../ui/PageKit'

export interface TabBuka { kunci: string; id: number | null; judul: string; berubah: boolean }

export const kotak = 'input-field'
export const centang = 'h-4 w-4 rounded border-gray-300 text-primary-600 focus:ring-primary-500 dark:border-gray-500 dark:bg-gray-700'
export const kepalaTabel = 'bg-gray-50 text-left text-xs font-medium text-gray-500 dark:bg-gray-900 dark:text-gray-400'
export const barisTabel = 'text-gray-800 hover:bg-gray-50 dark:text-gray-200 dark:hover:bg-gray-700/40'
export const isiTabel = 'divide-y divide-gray-100 dark:divide-gray-700'
const mati = 'disabled:cursor-not-allowed disabled:opacity-50'
const daftarPilihan = 'absolute z-20 mt-1 overflow-y-auto rounded-xl border border-gray-200 bg-white py-1 text-sm shadow-lg dark:border-gray-600 dark:bg-gray-800'
export const kelasPilihan = 'block w-full px-3 py-2 text-left text-gray-800 hover:bg-gray-50 dark:text-gray-100 dark:hover:bg-gray-700'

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

/** Judul halaman, tombol tambah, dan pil data yang sedang terbuka. */
export function KepalaBuku({ judul, ket, namaBaru, onBaru, buku }: {
  judul: string; ket: string; namaBaru: string; onBaru: () => void; buku: ReturnType<typeof useTabBuka>
}) {
  const pil = (nyala: boolean) => `flex shrink-0 items-center rounded-full text-sm font-medium transition-colors ${nyala
    ? 'bg-white text-gray-900 shadow-sm dark:bg-gray-700 dark:text-white' : 'text-gray-500 hover:text-gray-900 dark:text-gray-400 dark:hover:text-white'}`
  return (
    <>
      <PageHeader eyebrow="SISTEM · PENGATURAN" title={judul} subtitle={ket} actions={
        <button type="button" onClick={onBaru} className="btn-primary"><PlusIcon className="h-4 w-4" strokeWidth={2.5} />{namaBaru}</button>} />
      {buku.tabs.length > 0 && (
        <div className="flex max-w-full items-center gap-1 overflow-x-auto rounded-full bg-gray-100 p-1 dark:bg-gray-800 sm:w-fit">
          <button type="button" onClick={() => buku.setAktif('daftar')} aria-current={buku.aktif === 'daftar'} className={`${pil(buku.aktif === 'daftar')} px-3 py-1.5`}>Daftar</button>
          {buku.tabs.map((t) => (
            <div key={t.kunci} className={pil(buku.aktif === t.kunci)}>
              <button type="button" onClick={() => buku.setAktif(t.kunci)} aria-current={buku.aktif === t.kunci} className="py-1.5 pl-3 pr-1">{t.berubah && '*'}{t.judul}</button>
              <button type="button" onClick={() => buku.tutup(t.kunci)} aria-label={`Tutup ${t.judul}`} className="mr-1.5 rounded-full p-1 hover:text-red-600"><XMarkIcon className="h-3.5 w-3.5" strokeWidth={2.5} /></button>
            </div>
          ))}
        </div>
      )}
    </>
  )
}

/** Bagian di dalam satu data, mis. Umum | Hak Akses. */
export function TabDalam<T extends string>({ pilihan, nilai, onPilih }: { pilihan: [T, string][]; nilai: T; onPilih: (t: T) => void }) {
  return <Segmented value={nilai} onChange={onPilih} options={pilihan.map(([value, label]) => ({ value, label }))} />
}

export function KotakCari({ nilai, onUbah, label, className = '' }: { nilai: string; onUbah: (s: string) => void; label: string; className?: string }) {
  return (
    <div className={`relative ${className}`}>
      <MagnifyingGlassIcon className="pointer-events-none absolute left-3 top-1/2 h-4 w-4 -translate-y-1/2 text-gray-400" />
      <input className={`${kotak} pl-9`} value={nilai} onChange={(e) => onUbah(e.target.value)} placeholder={label} aria-label={label} />
    </div>
  )
}

/** Kartu daftar: pencarian, saringan, jumlah, lalu tabelnya. */
export function KartuDaftar({ cari, setCari, labelCari, jumlah, saringan, children }: {
  cari: string; setCari: (s: string) => void; labelCari: string; jumlah: string; saringan?: ReactNode; children: ReactNode
}) {
  return (
    <section className="fn-card overflow-hidden">
      <div className="flex flex-wrap items-center gap-3 border-b border-gray-200/70 px-4 py-3 dark:border-gray-700/70">
        <KotakCari nilai={cari} onUbah={setCari} label={labelCari} className="w-full sm:w-72" />
        {saringan}
        <span className="ml-auto text-sm tabular-nums text-gray-500 dark:text-gray-400">{jumlah}</span>
      </div>
      <div className="overflow-x-auto">{children}</div>
    </section>
  )
}

export function BarisIsian({ label, wajib, children }: { label: string; wajib?: boolean; children: ReactNode }) {
  return (
    <div className="grid gap-1 sm:grid-cols-[11rem_minmax(0,1fr)] sm:items-start sm:gap-4">
      <span className="text-sm font-medium text-gray-700 dark:text-gray-300 sm:pt-2">{label}{wajib && <span className="text-red-600"> *</span>}</span>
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
        <input className={`${kotak} pr-9`} value={cari} aria-label={label} placeholder="Cari lalu pilih" onFocus={() => setBuka(true)}
               onChange={(e) => { setCari(e.target.value); setBuka(true) }}
               onKeyDown={(e) => { if (e.key === 'Enter') { e.preventDefault(); if (sisa[0]) ambil(sisa[0].id) } else if (e.key === 'Escape') setBuka(false) }} />
        <MagnifyingGlassIcon className="pointer-events-none absolute right-3 top-1/2 h-4 w-4 -translate-y-1/2 text-gray-400" />
      </div>
      {buka && (
        <ul className={`${daftarPilihan} max-h-56 w-full`}>
          {sisa.map((p) => (
            <li key={p.id}><button type="button" onClick={() => ambil(p.id)} className={kelasPilihan}>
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
              <span key={id} className="flex items-center gap-1 rounded-full bg-gray-100 py-1 pl-3 pr-1.5 text-sm text-gray-800 dark:bg-gray-700 dark:text-gray-100">
                {p.nama}<button type="button" onClick={() => onUbah(nilai.filter((x) => x !== id))} aria-label={`Lepas ${p.nama}`} className="rounded-full p-0.5 text-gray-500 hover:bg-gray-200 hover:text-gray-900 dark:hover:bg-gray-600 dark:hover:text-white"><XMarkIcon className="h-3.5 w-3.5" /></button>
              </span>
            )
          })}
        </div>
      )}
    </div>
  )
}

/** Kartu satu data: nama dan statusnya di kiri atas, tombolnya di kanan atas. */
export function LembarData({ judul, status, tab, children, tombol }: { judul: string; status?: ReactNode; tab?: ReactNode; children: ReactNode; tombol: ReactNode }) {
  return (
    <section className="fn-card">
      <div className="flex flex-wrap items-center justify-between gap-3 border-b border-gray-200/70 px-5 py-4 dark:border-gray-700/70">
        <div className="flex min-w-0 flex-wrap items-center gap-3"><h2 className="truncate text-lg font-semibold text-gray-900 dark:text-white">{judul}</h2>{status}</div>
        <div className="flex flex-wrap items-center gap-2">{tombol}</div>
      </div>
      {tab && <div className="overflow-x-auto px-5 pt-4">{tab}</div>}
      <div className="min-h-[20rem]">{children}</div>
    </section>
  )
}

interface Tombol { onClick: () => void; disabled?: boolean; alasan?: string }
export const TombolSimpan = ({ onClick, disabled, alasan }: Tombol) => (
  <button type="button" onClick={onClick} disabled={disabled} title={disabled ? alasan : undefined} className={`btn-primary ${mati}`}><Save className="h-4 w-4" />Simpan</button>
)
export const TombolHapus = ({ onClick, disabled, alasan }: Tombol) => (
  <button type="button" onClick={onClick} disabled={disabled} title={disabled ? alasan : undefined}
          className={`btn-secondary ${mati} ${disabled ? '' : '!text-red-600 dark:!text-red-400'}`}><TrashIcon className="h-4 w-4" />Hapus</button>
)

/** Tombol yang membuka daftar pilihan di bawahnya. */
export function TombolPilihan({ label, pilihan }: { label: string; pilihan: { label: string; ket?: string; onClick: () => void }[] }) {
  const [buka, setBuka] = useState(false)
  const ref = useTutupLuar(() => setBuka(false))
  if (!pilihan.length) return null
  return (
    <div ref={ref} className="relative">
      <button type="button" onClick={() => setBuka(!buka)} aria-expanded={buka} className="btn-secondary">{label}<ChevronDownIcon className="h-4 w-4" /></button>
      {buka && (
        <ul className={`${daftarPilihan} right-0 max-h-80 w-72`}>
          {pilihan.map((p, i) => (
            <li key={`${p.label}${i}`}><button type="button" onClick={() => { setBuka(false); p.onClick() }} className={kelasPilihan}>
              {p.label}{p.ket && <span className="block text-xs text-gray-500 dark:text-gray-400">{p.ket}</span>}</button></li>
          ))}
        </ul>
      )}
    </div>
  )
}
