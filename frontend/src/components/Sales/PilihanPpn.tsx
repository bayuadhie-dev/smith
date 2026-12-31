import { useId } from 'react'
import type { ModePpn } from '../../utils/ppn'

const PILIHAN: { nilai: ModePpn; label: string; ket: string }[] = [
  { nilai: 'exclude', label: 'PPN ditambahkan', ket: 'PPN dihitung di atas harga yang diketik.' },
  { nilai: 'include', label: 'Harga termasuk PPN', ket: 'Total sama dengan jumlah × harga. DPP dan PPN dihitung dari dalamnya.' },
  { nilai: 'none', label: 'Tanpa PPN', ket: 'PPN tidak dihitung dan tidak tercetak.' },
]

/** PPN choice for one whole sales document. `ket` replaces the explanation where the figure is not qty x price. */
export default function PilihanPpn({ value, onChange, tanpa = [], ket }: {
  value: ModePpn; onChange: (v: ModePpn) => void; tanpa?: ModePpn[]; ket?: Partial<Record<ModePpn, string>>
}) {
  const id = useId()
  return (
    <div>
      <label htmlFor={id} className="mb-2 block text-sm font-medium text-gray-700 dark:text-gray-200">Pilihan PPN</label>
      <select id={id} className="input-field" value={value} onChange={(e) => onChange(e.target.value as ModePpn)}>
        {PILIHAN.filter((p) => !tanpa.includes(p.nilai)).map((p) => <option key={p.nilai} value={p.nilai}>{p.label}</option>)}
      </select>
      <p className="mt-1 text-xs text-gray-500 dark:text-gray-400">{ket?.[value] || PILIHAN.find((p) => p.nilai === value)?.ket}</p>
    </div>
  )
}
