import React, { useState } from 'react';
import Check from 'lucide-react/dist/esm/icons/check';
import Copy from 'lucide-react/dist/esm/icons/copy';
import toast from 'react-hot-toast';

/** Clipboard API needs https; the office server is opened over plain http, hence the textarea fallback. */
async function copyText(text: string): Promise<boolean> {
  try {
    if (navigator.clipboard && window.isSecureContext) {
      await navigator.clipboard.writeText(text);
      return true;
    }
  } catch { /* fall through to the textarea */ }
  const area = document.createElement('textarea');
  area.value = text;
  area.style.position = 'fixed';
  area.style.opacity = '0';
  document.body.appendChild(area);
  area.select();
  try {
    return document.execCommand('copy');
  } catch {
    return false;
  } finally {
    area.remove();
  }
}

/** Full code and name of a chosen item: selectable text, one-click copy, code opens Master Data in a new tab. */
const ItemCodeLine: React.FC<{ code?: string; name?: string }> = ({ code, name }) => {
  const [copied, setCopied] = useState(false);
  if (!code && !name) return null;

  const copy = async () => {
    if (await copyText(code || '')) {
      setCopied(true);
      setTimeout(() => setCopied(false), 1500);
    } else {
      toast.error('Kode tidak bisa disalin otomatis. Blok kodenya lalu tekan Ctrl+C.');
    }
  };

  return (
    <div className="mt-1 select-text text-xs">
      {code && (
        <div className="flex items-center gap-1">
          <a
            href={`/app/master-data?cari=${encodeURIComponent(code)}`}
            target="_blank"
            rel="noopener noreferrer"
            title="Buka di Master Data (tab baru)"
            className="font-medium text-blue-700 hover:underline dark:text-blue-300"
          >
            {code}
          </a>
          <button
            type="button"
            onClick={copy}
            title="Salin kode"
            aria-label={`Salin kode ${code}`}
            className="rounded p-1 text-gray-500 hover:bg-gray-200 dark:text-gray-300 dark:hover:bg-gray-600"
          >
            {copied ? <Check className="h-3.5 w-3.5 text-green-600" /> : <Copy className="h-3.5 w-3.5" />}
          </button>
        </div>
      )}
      <div className="whitespace-normal break-words text-gray-600 dark:text-gray-300">{name}</div>
    </div>
  );
};

export default ItemCodeLine;
