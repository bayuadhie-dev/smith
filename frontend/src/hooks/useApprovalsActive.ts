import { useEffect, useState } from 'react'
import axiosInstance from '../utils/axiosConfig'

/** Document approval switch: true/false, or null while loading. Unreadable counts as on, same as the server. */
export function useApprovalsActive(): boolean | null {
  const [active, setActive] = useState<boolean | null>(null)
  useEffect(() => {
    let mounted = true
    axiosInstance.get('/api/approval/saklar')
      .then((r) => { if (mounted) setActive(r.data?.aktif !== false) })
      .catch(() => { if (mounted) setActive(true) })
    return () => { mounted = false }
  }, [])
  return active
}
