import React, { useEffect, useId, useMemo, useRef, useState } from 'react';
import toast from 'react-hot-toast';
import { ArrowTopRightOnSquareIcon, TrashIcon } from '@heroicons/react/24/outline';
import NumberInput from '../../components/ui/NumberInput';
import { formatRupiah } from '../../utils/currencyUtils';
import BomItemCell from './BomItemCell';
import { BomLine, Catalog, CellRange, clipboardCells, copyCells, costOf, needsFactor, pasteCells, priceOf, renumber, setItem } from './bomGrid';

const NO_UNITS: string[] = [];

interface Props {
  /** Unit codes of the unit master. */
  satuan?: string[];
  lines: BomLine[];
  catalog: Catalog;
  showCost: boolean;
  onChange: (update: (lines: BomLine[]) => BomLine[]) => void;
}

type Cell = { row: number; col: number };
const FIELD = 'w-full rounded border border-gray-300 px-2 py-1.5 text-sm focus:ring-1 focus:ring-blue-500 dark:border-gray-600';
const preview = (v: string[]) => v.slice(0, 5).join(', ') + (v.length > 5 ? `, dan ${v.length - 5} lagi` : '');

/** BOM components as a table that copies and pastes like Excel (item number, description, qty, UoM). */
export default function BomItemsGrid({ lines, catalog, satuan = NO_UNITS, showCost, onChange }: Props) {
  const box = useRef<HTMLDivElement>(null);
  const uomList = useId();
  const [from, setFrom] = useState<Cell | null>(null);
  const [to, setTo] = useState<Cell | null>(null);
  const dragging = useRef(false);

  const range: CellRange | null = from && to ? {
    row1: Math.min(from.row, to.row), row2: Math.max(from.row, to.row), col1: Math.min(from.col, to.col), col2: Math.max(from.col, to.col),
  } : null;
  const block = range && (range.row1 !== range.row2 || range.col1 !== range.col2) ? range : null;

  const uoms = useMemo(() => [...new Set([...satuan, ...catalog.items.map((i) => i.uom.toUpperCase())])].filter(Boolean).sort(), [catalog, satuan]);
  const total = lines.reduce((sum, l) => sum + costOf(l, catalog), 0);

  useEffect(() => {
    const up = () => { dragging.current = false; };
    const outside = (e: MouseEvent) => { if (!box.current?.contains(e.target as Node)) { setFrom(null); setTo(null); } };
    document.addEventListener('mouseup', up);
    document.addEventListener('mousedown', outside);
    return () => { document.removeEventListener('mouseup', up); document.removeEventListener('mousedown', outside); };
  }, []);

  // On the document: with a block selected the browser may have no focused field to send the copy event to.
  useEffect(() => {
    if (!block) return undefined;
    const copy = (e: ClipboardEvent) => {
      e.clipboardData?.setData('text/plain', copyCells(lines, catalog, block));
      e.preventDefault();
    };
    document.addEventListener('copy', copy);
    return () => document.removeEventListener('copy', copy);
  }, [block, lines, catalog]);

  const update = (row: number, change: (l: BomLine) => BomLine) => onChange((all) => all.map((l, i) => (i === row ? change(l) : l)));

  const focusCell = (row: number, col: number) => {
    const el = box.current?.querySelector<HTMLInputElement>(`input[data-row="${row}"][data-col="${col}"]`);
    el?.focus();
    el?.select();
  };

  const paste = (row: number, col: number) => (e: React.ClipboardEvent) => {
    const cells = clipboardCells(e.clipboardData.getData('text'));
    if (cells.length === 1 && cells[0].length === 1 && col !== 2) return; // one value: the field handles it
    e.preventDefault();
    const r = pasteCells(lines, catalog, row, col, cells);
    onChange(() => r.lines);
    if (r.unknownCodes.length) toast.error(`Nomor item tidak ditemukan: ${preview(r.unknownCodes)}`);
    if (r.badNumbers.length) toast.error(`Bukan angka, qty tidak diubah: ${preview(r.badNumbers)}`);
    if (r.doubtfulNumbers.length) toast(`Periksa lagi: ${preview(r.doubtfulNumbers)} dibaca sebagai desimal, bukan ribuan.`, { duration: 8000 });
  };

  const cell = (row: number, col: number) => {
    const chosen = block && row >= block.row1 && row <= block.row2 && col >= block.col1 && col <= block.col2;
    return {
      className: `px-1.5 py-2 align-top ${chosen ? 'bg-blue-100 dark:bg-blue-900/40' : ''}`,
      onMouseDown: (e: React.MouseEvent) => {
        if (e.shiftKey && from) { e.preventDefault(); setTo({ row, col }); return; }
        dragging.current = true;
        setFrom({ row, col });
        setTo({ row, col });
      },
      onMouseEnter: () => {
        if (!dragging.current) return;
        window.getSelection()?.removeAllRanges();
        setTo({ row, col });
      },
    };
  };

  const field = (row: number, col: number) => ({ 'data-row': row, 'data-col': col, onPaste: paste(row, col), className: FIELD });

  // Enter and the arrow keys walk through the table; saving is only done with its button.
  const onKeyDown = (e: React.KeyboardEvent) => {
    const el = e.target as HTMLElement;
    const row = Number(el.dataset?.row);
    const col = Number(el.dataset?.col);
    if (!el.dataset?.row || el.tagName !== 'INPUT') return;
    if (e.key === 'Enter') { e.preventDefault(); focusCell(row + (e.shiftKey ? -1 : 1), col); }
    // The UoM field keeps its arrows for the suggestion list.
    else if (col !== 3 && e.key === 'ArrowDown') { e.preventDefault(); focusCell(row + 1, col); }
    else if (col !== 3 && e.key === 'ArrowUp') { e.preventDefault(); focusCell(row - 1, col); }
  };

  const head = ['No', 'Nomor Item', 'Deskripsi', 'Qty', 'UoM', 'Faktor Konversi', '% Biaya', ...(showCost ? ['Harga Satuan', 'Total Biaya'] : []), 'Scrap %', 'Kritis', ''];
  const hints: Record<string, string> = {
    'Faktor Konversi': '1 satuan BOM sama dengan berapa satuan stok. Biarkan 1 kalau satuannya sama.',
    '% Biaya': 'Porsi biaya baris ini terhadap total biaya BOM. Dihitung otomatis.',
    'Harga Satuan': 'Harga per satuan stok dari Master Data.',
    'Total Biaya': '(Qty + scrap) x faktor konversi x harga satuan',
  };

  return (
    <div ref={box} className="overflow-x-auto" onKeyDown={onKeyDown}>
      <datalist id={uomList}>{uoms.map((u) => <option key={u} value={u} />)}</datalist>
      <table className={`min-w-full divide-y divide-gray-200 dark:divide-gray-700 ${block ? 'select-none' : ''}`}>
        <thead className="bg-gray-50 dark:bg-gray-900">
          <tr>
            {head.map((h, i) => (
              <th key={h || i} title={hints[h]} className="whitespace-nowrap px-1.5 py-3 text-left text-xs font-medium text-gray-500 dark:text-gray-400">{h}</th>
            ))}
          </tr>
        </thead>
        <tbody className="divide-y divide-gray-200 bg-white dark:divide-gray-700 dark:bg-gray-800">
          {lines.map((line, row) => {
            const item = catalog.of(line);
            const stockUom = needsFactor(line, catalog);
            const share = showCost ? (total > 0 ? (costOf(line, catalog) / total) * 100 : 0) : line.percentage;
            return (
              <tr key={row} className="text-sm text-gray-900 dark:text-white">
                <td className="px-1.5 py-3.5 align-top">{line.line_number}</td>
                <td {...cell(row, 0)}>
                  <div className="w-36">
                    <BomItemCell
                      line={line}
                      catalog={catalog}
                      onPick={(picked, typed) => update(row, (l) => setItem(l, picked, typed))}
                      onNextRow={() => focusCell(row + 1, 0)}
                      inputProps={{ ...field(row, 0), 'aria-label': `Nomor item baris ${line.line_number}` }}
                    />
                  </div>
                </td>
                <td {...cell(row, 1)}>
                  <div className="flex min-w-[16rem] items-start gap-1.5 py-1.5">
                    <span className="break-words">{item?.name || <span className="text-gray-400">-</span>}</span>
                    {item && (
                      <a
                        href={`/app/master-data?cari=${encodeURIComponent(item.code)}`}
                        target="_blank"
                        rel="noopener noreferrer"
                        tabIndex={-1}
                        title="Buka di Master Data (tab baru)"
                        aria-label={`Buka ${item.code} di Master Data`}
                        className="mt-0.5 shrink-0 text-gray-400 hover:text-blue-600"
                      >
                        <ArrowTopRightOnSquareIcon className="h-4 w-4" />
                      </a>
                    )}
                  </div>
                </td>
                <td {...cell(row, 2)}>
                  <div className="w-32">
                    <NumberInput
                      {...field(row, 2)}
                      aria-label={`Qty baris ${line.line_number}`}
                      value={line.quantity || ''}
                      min="0"
                      decimals={10}
                      onChange={(e) => { const v = Number(e.target.value); update(row, (l) => ({ ...l, quantity: v || 0 })); }}
                    />
                  </div>
                </td>
                <td {...cell(row, 3)}>
                  <div className="w-24">
                    <input
                      {...field(row, 3)}
                      type="text"
                      list={uomList}
                      aria-label={`Satuan baris ${line.line_number}`}
                      value={line.uom}
                      maxLength={20}
                      onChange={(e) => { const v = e.target.value; update(row, (l) => ({ ...l, uom: v })); }}
                    />
                  </div>
                </td>
                <td className="px-1.5 py-2 align-top">
                  <div className="w-28">
                    <NumberInput
                      data-row={row}
                      data-col={4}
                      className={FIELD}
                      aria-label={`Faktor konversi baris ${line.line_number}`}
                      value={line.conversion_factor || ''}
                      min="0"
                      decimals={8}
                      onChange={(e) => { const v = Number(e.target.value); update(row, (l) => ({ ...l, conversion_factor: v || 0 })); }}
                    />
                    {stockUom && <p className="mt-1 text-xs text-amber-700 dark:text-amber-400">Stok dalam {stockUom}. 1 {line.uom} = berapa {stockUom}?</p>}
                  </div>
                </td>
                <td className="px-1.5 py-3.5 align-top tabular-nums">{share.toLocaleString('id-ID', { maximumFractionDigits: 1 })}%</td>
                {showCost && <td className="whitespace-nowrap px-1.5 py-3.5 align-top tabular-nums">{formatRupiah(priceOf(line, catalog))}</td>}
                {showCost && <td className="whitespace-nowrap px-1.5 py-3.5 align-top tabular-nums">{formatRupiah(costOf(line, catalog))}</td>}
                <td className="px-1.5 py-2 align-top">
                  <div className="w-16">
                    <NumberInput
                      data-row={row}
                      data-col={5}
                      className={FIELD}
                      aria-label={`Scrap baris ${line.line_number}`}
                      value={line.scrap_percent}
                      min="0"
                      decimals={2}
                      onChange={(e) => { const v = Number(e.target.value); update(row, (l) => ({ ...l, scrap_percent: Math.min(v || 0, 100) })); }}
                    />
                  </div>
                </td>
                <td className="px-1.5 py-3.5 align-top">
                  <input
                    type="checkbox"
                    aria-label={`Kritis baris ${line.line_number}`}
                    checked={line.is_critical}
                    onChange={(e) => { const v = e.target.checked; update(row, (l) => ({ ...l, is_critical: v })); }}
                    className="h-4 w-4 rounded border-gray-300 dark:border-gray-600"
                  />
                </td>
                <td className="px-1.5 py-3 align-top">
                  <button
                    type="button"
                    title="Hapus baris"
                    aria-label={`Hapus baris ${line.line_number}`}
                    onClick={() => { setFrom(null); setTo(null); onChange((all) => renumber(all.filter((_, i) => i !== row))); }}
                    className="text-red-600 hover:text-red-800 dark:text-red-400"
                  >
                    <TrashIcon className="h-4 w-4" />
                  </button>
                </td>
              </tr>
            );
          })}
        </tbody>
      </table>
    </div>
  );
}
