import { useCallback, useEffect, useState } from 'react'

/**
 * A tab opened before a release keeps running the old code until the browser
 * reloads: closing a tab inside the ERP is not enough. On 2026-12-24 two people
 * reported features as missing that had been live for a while. This only tells
 * them; it never reloads by itself, because unsaved input would be lost.
 *
 * The entry file name holds a content hash, so it changes only when the screens
 * change. The dev server has no such file and the notice stays off there.
 */
const ENTRY = /\/assets\/index-[\w-]+\.js/
const CHECK_EVERY = 5 * 60_000
const SNOOZE = 30 * 60_000

const runningEntry = () =>
  Array.from(document.scripts).map((s) => ENTRY.exec(s.getAttribute('src') || '')?.[0]).find(Boolean) || null

export default function UpdateNotice() {
  const [entry] = useState(runningEntry)
  const [outdated, setOutdated] = useState(false)
  const [snoozed, setSnoozed] = useState(false)

  const check = useCallback(async () => {
    if (!entry || document.visibilityState === 'hidden') return
    try {
      const r = await fetch('/index.html', { cache: 'no-store' })
      const latest = r.ok ? ENTRY.exec(await r.text())?.[0] : null
      if (latest) setOutdated(latest !== entry)
    } catch { /* offline: try again next time */ }
  }, [entry])

  useEffect(() => {
    if (!entry) return
    check()
    const timer = setInterval(check, CHECK_EVERY)
    document.addEventListener('visibilitychange', check)
    return () => { clearInterval(timer); document.removeEventListener('visibilitychange', check) }
  }, [entry, check])

  useEffect(() => {
    if (!snoozed) return
    const timer = setTimeout(() => setSnoozed(false), SNOOZE)
    return () => clearTimeout(timer)
  }, [snoozed])

  if (!outdated || snoozed) return null
  return (
    <div role="status" className="fixed inset-x-4 bottom-4 z-40 mx-auto flex max-w-xl flex-wrap items-center gap-3 rounded-lg border border-gray-300 bg-white p-4 shadow-lg print:hidden dark:border-gray-600 dark:bg-gray-800">
      <p className="min-w-[14rem] flex-1 text-sm text-gray-700 dark:text-gray-200">
        <strong className="block text-gray-900 dark:text-white">Versi baru ERP tersedia</strong>
        Simpan dulu isian yang belum selesai, lalu muat ulang.
      </p>
      <div className="flex gap-2">
        <button type="button" className="btn-secondary" onClick={() => setSnoozed(true)}>Nanti</button>
        <button type="button" className="btn-primary" onClick={() => window.location.reload()}>Muat ulang</button>
      </div>
    </div>
  )
}
