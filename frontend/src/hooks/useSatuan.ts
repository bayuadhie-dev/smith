import { useEffect, useState } from 'react'
import axiosInstance from '../utils/axiosConfig'

export interface Satuan { code: string; name: string }

/** Active units of the unit master. */
export function useSatuan(): Satuan[] {
  const [units, setUnits] = useState<Satuan[]>([])
  useEffect(() => {
    axiosInstance.get('/api/uom/units').then((r) => setUnits(r.data?.units || [])).catch(() => {})
  }, [])
  return units
}

/** "CTN (Carton)", or only the code when the name adds nothing. */
export const labelSatuan = (code: string, units: Satuan[]) => {
  const name = units.find((u) => u.code === code)?.name
  return name && name.toUpperCase() !== code.toUpperCase() ? `${code} (${name})` : code
}
