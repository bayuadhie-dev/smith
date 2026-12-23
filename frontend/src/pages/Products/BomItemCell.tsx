import React, { useEffect, useLayoutEffect, useRef, useState } from 'react';
import { createPortal } from 'react-dom';
import { BomLine, Catalog, CatalogItem, hasItem } from './bomGrid';

interface Props {
  line: BomLine;
  catalog: Catalog;
  onPick: (item: CatalogItem | undefined, typed: string) => void;
  onNextRow: () => void;
  inputProps: React.InputHTMLAttributes<HTMLInputElement> & Record<`data-${string}`, unknown>;
}

/** Item number: type a code or part of a name, pick from the list. Afterwards only the number is shown. */
export default function BomItemCell({ line, catalog, onPick, onNextRow, inputProps }: Props) {
  const [text, setText] = useState(line.item_code);
  const [open, setOpen] = useState(false);
  const [active, setActive] = useState(0);
  const [pos, setPos] = useState<React.CSSProperties | null>(null);
  const input = useRef<HTMLInputElement>(null);
  const list = useRef<HTMLDivElement>(null);
  // Moving focus after a choice fires blur before React re-renders, so blur must not rely on `open`.
  const typing = useRef(false);
  const hits = open ? catalog.search(text) : [];
  const notFound = Boolean(line.item_code) && !hasItem(line);

  useEffect(() => { setText(line.item_code); }, [line.item_code]);

  useLayoutEffect(() => {
    if (!open) return undefined;
    const place = () => {
      const r = input.current?.getBoundingClientRect();
      if (!r) return;
      const width = Math.min(460, window.innerWidth - 16);
      const left = Math.max(8, Math.min(r.left, window.innerWidth - width - 8));
      setPos(r.bottom + 300 > window.innerHeight && r.top > 300
        ? { left, width, bottom: window.innerHeight - r.top + 4 } : { left, width, top: r.bottom + 4 });
    };
    place();
    window.addEventListener('resize', place);
    window.addEventListener('scroll', place, true);
    return () => { window.removeEventListener('resize', place); window.removeEventListener('scroll', place, true); };
  }, [open]);

  useEffect(() => { list.current?.querySelector('[data-active="true"]')?.scrollIntoView?.({ block: 'nearest' }); }, [active]);

  const choose = (item: CatalogItem | undefined, typed: string) => {
    typing.current = false;
    setOpen(false);
    setText(item ? item.code : typed.trim());
    if ((item?.code ?? typed.trim()) !== line.item_code) onPick(item, typed);
  };

  const onKeyDown = (e: React.KeyboardEvent<HTMLInputElement>) => {
    if (e.key === 'ArrowDown' && open) { e.preventDefault(); e.stopPropagation(); setActive((a) => Math.min(a + 1, hits.length - 1)); }
    else if (e.key === 'ArrowUp' && open) { e.preventDefault(); e.stopPropagation(); setActive((a) => Math.max(a - 1, 0)); }
    else if (e.key === 'Escape') { typing.current = false; setOpen(false); setText(line.item_code); }
    else if (e.key === 'Enter') {
      e.preventDefault();
      e.stopPropagation();
      if (open && text.trim()) choose(catalog.find(text) || hits[active], text);
      else if (open) choose(undefined, '');
      onNextRow();
    }
  };

  return (
    <>
      <input
        {...inputProps}
        ref={input}
        type="text"
        autoComplete="off"
        value={text}
        placeholder="Kode atau nama"
        aria-invalid={notFound}
        onFocus={(e) => e.target.select()}
        onChange={(e) => { setText(e.target.value); setActive(0); setOpen(true); typing.current = true; }}
        onKeyDown={onKeyDown}
        onBlur={() => { if (typing.current) choose(catalog.find(text), text); }}
        className={`${inputProps.className || ''} ${notFound ? 'border-red-500 text-red-700 dark:text-red-300' : ''}`}
      />
      {notFound && !open && <p className="mt-1 text-xs text-red-600 dark:text-red-400">Tidak ditemukan</p>}
      {open && text.trim() && pos && createPortal(
        <div ref={list} style={{ position: 'fixed', zIndex: 10000, ...pos }} className="max-h-72 overflow-y-auto rounded-lg border border-gray-300 bg-white shadow-lg dark:border-gray-600 dark:bg-gray-800">
          {hits.length === 0 && <p className="px-3 py-4 text-sm text-gray-500 dark:text-gray-400">Tidak ada item yang cocok</p>}
          {hits.map((i, n) => (
            <div
              key={`${i.type}-${i.id}`}
              data-active={n === active}
              onMouseDown={(e) => { e.preventDefault(); choose(i, i.code); }}
              onMouseEnter={() => setActive(n)}
              className={`cursor-pointer px-3 py-2 text-sm ${n === active ? 'bg-blue-100 dark:bg-blue-900/40' : ''}`}
            >
              <span className="font-medium text-gray-900 dark:text-white">{i.code}</span>
              <span className="ml-2 text-xs text-gray-500 dark:text-gray-400">{i.type === 'product' ? 'Produk' : 'Material'} · {i.uom}</span>
              <div className="text-gray-600 dark:text-gray-300">{i.name}</div>
            </div>
          ))}
        </div>, document.body)}
    </>
  );
}
