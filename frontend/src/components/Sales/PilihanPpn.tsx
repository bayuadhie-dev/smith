import type { ModePpn } from '../../utils/ppn'

const PILIHAN: { nilai: ModePpn; label: string; ket: string }[] = [
  { nilai: 'exclude', label: 'PPN ditambahkan', ket: 'PPN dihitung di atas harga yang diketik.' },
  { nilai: 'include', label: 'Harga termasuk PPN', ket: 'Total sama dengan jumlah × harga. DPP dan PPN dihitung dari dalamnya.' },
  { nilai: 'none', label: 'Tanpa PPN', ket: 'PPN tidak dihitung dan tidak tercetak.' },
]

/** PPN choice for one whole sales document. */
export default function PilihanPpn({ value, onChange }: { value: ModePpn; onChange: (v: ModePpn) => void }) {
  return (
    <fieldset className="pb-2">
      <legend className="mb-1.5 text-sm font-medium text-gray-700 dark:text-gray-200">Pilihan PPN</legend>
      <div className="flex flex-wrap gap-2">
        {PILIHAN.map((p) => (
          <label key={p.nilai} className={`cursor-pointer rounded border px-3 py-1.5 text-sm focus-within:ring-2 focus-within:ring-primary-500 ${value === p.nilai
            ? 'border-primary-600 bg-primary-50 font-medium text-primary-800 dark:border-primary-400 dark:bg-primary-900/30 dark:text-primary-200'
            : 'border-gray-300 text-gray-700 dark:border-gray-600 dark:text-gray-200'}`}>
            <input type="radio" className="sr-only" checked={value === p.nilai} onChange={() => onChange(p.nilai)} />
            {p.label}
          </label>
        ))}
      </div>
      <p className="mt-1.5 text-xs text-gray-500 dark:text-gray-400">{PILIHAN.find((p) => p.nilai === value)?.ket}</p>
    </fieldset>
  )
}
