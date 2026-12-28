// The item master (products and materials) changed. Workspace tabs stay mounted while hidden, so every
// screen that loaded its own item list must load it again, or a new item cannot be picked there.
import { useEffect, useRef } from 'react';
import { getBaseURL } from './apiConfig';

export const ITEMS_CHANGED_EVENT = 'items-changed';

const ITEM_URL = /(^|\/api)\/(materials|products|products-new|products-excel|master-data\/import-items)(\/[^/?]+)?\/?(\?|$)/;

/** Called by both HTTP clients after a successful request. */
export function announceItemChange(method?: string, url?: string) {
  if ((method || 'get').toLowerCase() !== 'get' && ITEM_URL.test(url || '')) {
    window.dispatchEvent(new CustomEvent(ITEMS_CHANGED_EVENT));
  }
}

/** Runs `reload` whenever items change. It should only replace the item list, never what the user typed. */
export function useItemsChanged(reload: () => unknown) {
  const latest = useRef(reload);
  latest.current = reload;
  useEffect(() => {
    const onChange = () => { latest.current(); };
    window.addEventListener(ITEMS_CHANGED_EVENT, onChange);
    return () => window.removeEventListener(ITEMS_CHANGED_EVENT, onChange);
  }, []);
}

/** Loads one item list again in the background; on failure the screen keeps the list it has. */
export async function reloadList(path: string, apply: (data: any) => void) {
  try {
    const res = await fetch(`${getBaseURL()}${path}`, { headers: { Authorization: `Bearer ${localStorage.getItem('token')}` } });
    if (res.ok) apply(await res.json());
  } catch { /* offline: keep the current list */ }
}

/** Row of /api/products-new in the shape the pickers use. */
export const toPickerProduct = (p: any) => ({
  id: p.id,
  code: p.kode_produk || p.code,
  name: p.nama_produk || p.name,
  primary_uom: p.satuan || p.primary_uom || 'pcs',
});

/** Notices items saved on another computer or browser tab: asks for a short version value once a minute
 *  while the page is visible, and right away when the user comes back to it. */
export function useItemsWatch(everyMs = 60000) {
  useEffect(() => {
    let known: string | null = null;
    let last = 0;
    const check = async (own = false) => {
      if (document.hidden || !localStorage.getItem('token')) return;
      last = Date.now();
      await reloadList('/api/master-data/items-version', ({ version }) => {
        const changed = known !== null && known !== version;
        known = version;
        if (changed && !own) window.dispatchEvent(new CustomEvent(ITEMS_CHANGED_EVENT, { detail: 'watch' }));
      });
    };
    // A change saved here was already announced; only remember its version.
    const onOwnChange = (e: Event) => { if ((e as CustomEvent).detail !== 'watch') void check(true); };
    const onReturn = () => { if (Date.now() - last > 3000) void check(); };
    void check();
    const timer = setInterval(() => void check(), everyMs);
    window.addEventListener(ITEMS_CHANGED_EVENT, onOwnChange);
    window.addEventListener('focus', onReturn);
    document.addEventListener('visibilitychange', onReturn);
    return () => {
      clearInterval(timer);
      window.removeEventListener(ITEMS_CHANGED_EVENT, onOwnChange);
      window.removeEventListener('focus', onReturn);
      document.removeEventListener('visibilitychange', onReturn);
    };
  }, [everyMs]);
}
