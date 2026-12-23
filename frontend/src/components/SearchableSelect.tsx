import React, { useState, useRef, useEffect, useLayoutEffect, useCallback } from 'react';
import { createPortal } from 'react-dom';
import { ChevronDownIcon, MagnifyingGlassIcon, XMarkIcon } from '@heroicons/react/24/outline';

interface Option {
  id: number | string;
  code?: string;
  name: string;
  label?: string;
}

interface SearchableSelectProps {
  options: Option[];
  value: number | string | null;
  onChange: (value: number | string | null) => void;
  placeholder?: string;
  className?: string;
  disabled?: boolean;
  required?: boolean;
  name?: string;
}

const SearchableSelect: React.FC<SearchableSelectProps> = ({
  options,
  value,
  onChange,
  placeholder = 'Pilih...',
  className = '',
  disabled = false,
  required = false,
  name
}) => {
  const [isOpen, setIsOpen] = useState(false);
  const [searchTerm, setSearchTerm] = useState('');
  const [highlightedIndex, setHighlightedIndex] = useState(-1);
  const [typeaheadBuffer, setTypeaheadBuffer] = useState('');
  const [typeaheadTimeout, setTypeaheadTimeout] = useState<NodeJS.Timeout | null>(null);
  const dropdownRef = useRef<HTMLDivElement>(null);
  const listRef = useRef<HTMLDivElement>(null);
  const inputRef = useRef<HTMLInputElement>(null);
  const panelRef = useRef<HTMLDivElement>(null);
  const [pos, setPos] = useState<{ top?: number; bottom?: number; left: number; width: number } | null>(null);

  const selectedOption = options.find(opt => opt.id === value);

  // Get display text for option
  const getOptionDisplay = (option: Option) => {
    if (!option) return '';
    if (option.code) {
      return `${option.code} - ${option.name || ''}`;
    }
    return option.label || option.name || '';
  };

  // Filter options based on search term
  const filteredOptions = options.filter(option => {
    if (!option) return false;
    const searchLower = searchTerm.toLowerCase();
    const nameMatch = option.name?.toLowerCase().includes(searchLower) || false;
    const codeMatch = option.code?.toLowerCase().includes(searchLower) || false;
    const labelMatch = option.label?.toLowerCase().includes(searchLower) || false;
    return nameMatch || codeMatch || labelMatch;
  });

  // Daftar panjang dipotong saat digambar. Master barang Fengsheng 1.400-an
  // baris; menggambar semuanya setiap kali pilihan dibuka membuat tiap klik di
  // tabel Permintaan Barang tersendat. Yang dipotong hanya TAMPILANNYA -
  // pencariannya tetap menyusur seluruh daftar, jadi barang ke-1.300 tetap
  // ketemu dengan mengetik kodenya.
  const MAX_TAMPIL = 200;
  const shownOptions = filteredOptions.length > MAX_TAMPIL
    ? filteredOptions.slice(0, MAX_TAMPIL)
    : filteredOptions;

  // Close dropdown when clicking outside
  useEffect(() => {
    const handleClickOutside = (event: MouseEvent) => {
      const t = event.target as Node;
      if (dropdownRef.current && !dropdownRef.current.contains(t) && !(panelRef.current && panelRef.current.contains(t))) {
        setIsOpen(false);
        setSearchTerm('');
        setHighlightedIndex(-1);
      }
    };

    document.addEventListener('mousedown', handleClickOutside);
    return () => document.removeEventListener('mousedown', handleClickOutside);
  }, []);

  // Panel dirender di body (fixed) supaya tidak terpotong tabel/kartu yang overflow
  const place = useCallback(() => {
    const el = dropdownRef.current;
    if (!el) return;
    const r = el.getBoundingClientRect();
    const width = Math.max(r.width, window.innerWidth >= 1024 ? 400 : 300);
    const left = Math.max(8, Math.min(r.left, window.innerWidth - width - 8));
    const flip = r.bottom + 410 > window.innerHeight && r.top > 410;
    setPos(flip ? { bottom: window.innerHeight - r.top + 4, left, width } : { top: r.bottom + 4, left, width });
  }, []);

  useLayoutEffect(() => {
    if (!isOpen) { setPos(null); return; }
    place();
    window.addEventListener('resize', place);
    window.addEventListener('scroll', place, true);
    return () => {
      window.removeEventListener('resize', place);
      window.removeEventListener('scroll', place, true);
    };
  }, [isOpen, place]);

  // Scroll highlighted item into view
  useEffect(() => {
    if (highlightedIndex >= 0 && listRef.current) {
      const items = listRef.current.querySelectorAll('[data-option]');
      if (items[highlightedIndex]) {
        items[highlightedIndex].scrollIntoView({ block: 'nearest' });
      }
    }
  }, [highlightedIndex]);

  // Typeahead: ketik huruf langsung jump ke option yang dimulai dengan huruf tersebut
  const handleTypeahead = useCallback((char: string) => {
    if (typeaheadTimeout) {
      clearTimeout(typeaheadTimeout);
    }

    const newBuffer = typeaheadBuffer + char.toLowerCase();
    setTypeaheadBuffer(newBuffer);

    // Find matching option
    const matchIndex = filteredOptions.findIndex(option => {
      const displayText = (option.code || option.name).toLowerCase();
      return displayText.startsWith(newBuffer);
    });

    if (matchIndex >= 0) {
      setHighlightedIndex(matchIndex);
      if (!isOpen) {
        // If closed, directly select
        onChange(filteredOptions[matchIndex].id);
      }
    }

    // Clear buffer after 1 second of no typing
    const timeout = setTimeout(() => {
      setTypeaheadBuffer('');
    }, 1000);
    setTypeaheadTimeout(timeout);
  }, [typeaheadBuffer, typeaheadTimeout, filteredOptions, isOpen, onChange]);

  // Keyboard navigation
  const handleKeyDown = useCallback((e: React.KeyboardEvent) => {
    if (disabled) return;

    switch (e.key) {
      case 'ArrowDown':
        e.preventDefault();
        if (!isOpen) {
          setIsOpen(true);
          setHighlightedIndex(0);
        } else {
          setHighlightedIndex(prev => 
            prev < shownOptions.length - 1 ? prev + 1 : prev
          );
        }
        break;
      case 'ArrowUp':
        e.preventDefault();
        if (isOpen) {
          setHighlightedIndex(prev => prev > 0 ? prev - 1 : 0);
        }
        break;
      case 'Enter':
        e.preventDefault();
        if (isOpen && highlightedIndex >= 0 && shownOptions[highlightedIndex]) {
          handleSelect(shownOptions[highlightedIndex].id);
        } else if (!isOpen) {
          setIsOpen(true);
        }
        break;
      case 'Escape':
        setIsOpen(false);
        setSearchTerm('');
        setHighlightedIndex(-1);
        break;
      case 'Tab':
        if (isOpen) {
          setIsOpen(false);
          setSearchTerm('');
        }
        break;
      default:
        // Typeahead: single character typing
        if (e.key.length === 1 && !e.ctrlKey && !e.metaKey && !e.altKey) {
          if (!isOpen) {
            // When closed, typeahead directly selects
            handleTypeahead(e.key);
          }
        }
        break;
    }
  }, [disabled, isOpen, highlightedIndex, filteredOptions, handleTypeahead]);

  const handleSelect = (optionId: number | string) => {
    console.log('SearchableSelect - Selected option id:', optionId, 'type:', typeof optionId);
    onChange(optionId);
    setIsOpen(false);
    setSearchTerm('');
    setHighlightedIndex(-1);
  };

  const handleClear = (e: React.MouseEvent) => {
    e.stopPropagation();
    onChange(null);
    setSearchTerm('');
  };

  return (
    <div 
      ref={dropdownRef} 
      className={`relative ${className}`}
      onKeyDown={handleKeyDown}
      tabIndex={disabled ? -1 : 0}
    >
      {/* Hidden input for form compatibility */}
      {name && (
        <input type="hidden" name={name} value={value ?? ''} />
      )}
      
      {/* Selected Value Display */}
      <div
        onClick={() => !disabled && setIsOpen(!isOpen)}
        title={selectedOption ? getOptionDisplay(selectedOption) : undefined}
        className={`w-full px-3 py-2 border rounded-lg flex items-center justify-between transition-colors ${
          disabled 
            ? 'bg-gray-100 cursor-not-allowed border-gray-200 dark:bg-gray-700 dark:border-gray-700' 
            : 'bg-white cursor-pointer border-gray-300 hover:border-blue-400 focus-within:ring-2 focus-within:ring-blue-500 focus-within:border-blue-500 shadow-sm dark:bg-gray-800 dark:border-gray-600'
        } ${className.includes('text-xs') ? 'text-xs py-1.5 px-2' : 'text-sm py-2.5 px-3'}`}
      >
        <span className={selectedOption ? 'text-gray-900 truncate dark:text-white' : 'text-gray-400'}>
          {selectedOption ? getOptionDisplay(selectedOption) : placeholder}
        </span>
        <div className="flex items-center gap-1 flex-shrink-0">
          {selectedOption && !disabled && (
            <button
              type="button"
              onClick={handleClear}
              className="p-0.5 hover:bg-gray-200 dark:bg-gray-700 rounded dark:hover:bg-gray-600"
            >
              <XMarkIcon className="h-4 w-4 text-gray-400 hover:text-gray-600 dark:text-gray-300 dark:hover:text-white" />
            </button>
          )}
          <ChevronDownIcon className={`h-4 w-4 text-gray-400 transition-transform ${isOpen ? 'rotate-180' : ''}`} />
        </div>
      </div>

      {/* Dropdown */}
      {isOpen && !disabled && pos && createPortal(
        <div ref={panelRef} style={{ position: 'fixed', top: pos.top, bottom: pos.bottom, left: pos.left, width: pos.width, zIndex: 10000 }} className="ui-pop bg-white dark:bg-gray-800 border border-gray-300 dark:border-gray-600 rounded-lg shadow-lg overflow-hidden">
          {/* Search Input */}
          <div className="p-2 border-b border-gray-200 dark:border-gray-700 sticky top-0 bg-white dark:bg-gray-800">
            <div className="relative">
              <MagnifyingGlassIcon className="absolute left-2.5 top-1/2 transform -translate-y-1/2 h-4 w-4 text-gray-400" />
              <input
                ref={inputRef}
                type="text"
                value={searchTerm}
                onChange={(e) => {
                  setSearchTerm(e.target.value);
                  setHighlightedIndex(0);
                }}
                onKeyDown={(e) => {
                  if (e.key === 'ArrowDown' || e.key === 'ArrowUp' || e.key === 'Enter' || e.key === 'Escape') {
                    handleKeyDown(e);
                  }
                }}
                placeholder="Ketik untuk mencari..."
                className="w-full pl-10 pr-3 py-2.5 text-sm border border-gray-300 dark:border-gray-600 rounded-md focus:ring-2 focus:ring-blue-500 focus:border-blue-500"
                autoFocus
                onClick={(e) => e.stopPropagation()}
              />
            </div>
          </div>

          {/* Options List */}
          <div ref={listRef} className="max-h-80 overflow-y-auto">
            {filteredOptions.length > 0 ? (
              shownOptions.map((option, index) => (
                <div
                  key={option.id}
                  data-option
                  onClick={() => handleSelect(option.id)}
                  onMouseEnter={() => setHighlightedIndex(index)}
                  className={`px-4 py-2.5 cursor-pointer transition-colors border-b border-gray-50 last:border-0 ${
                    index === highlightedIndex 
                      ? 'bg-blue-100 text-blue-900 dark:bg-blue-900/30 dark:text-blue-200' 
                      : option.id === value 
                        ? 'bg-blue-50 text-blue-800 dark:bg-blue-900/20 dark:text-blue-300' 
                        : 'text-gray-900 hover:bg-gray-50 dark:hover:bg-gray-700 dark:text-white'
                  }`}
                >
                  {option.code ? (
                    <div className="flex flex-col">
                      <div className="font-semibold text-sm text-blue-700 dark:text-blue-300">{option.code}</div>
                      <div className="text-sm text-gray-600 dark:text-gray-300 font-medium">{option.name}</div>
                    </div>
                  ) : (
                    <div className="text-sm font-medium">{option.label || option.name}</div>
                  )}
                </div>
              ))
            ) : (
              <div className="px-3 py-6 text-sm text-gray-500 dark:text-gray-400 text-center">
                Tidak ada hasil ditemukan
              </div>
            )}
            {filteredOptions.length > shownOptions.length && (
              <div className="border-t border-gray-100 px-4 py-2 text-xs text-gray-500 dark:border-gray-700 dark:text-gray-400">
                {shownOptions.length} dari {filteredOptions.length} ditampilkan — ketik untuk mempersempit
              </div>
            )}
          </div>
          
          {/* Footer hint */}
          <div className="px-3 py-2 bg-gray-50 dark:bg-gray-900 border-t text-xs text-gray-400">
            ↑↓ navigasi • Enter pilih • Esc tutup
          </div>
        </div>,
        document.body
      )}
    </div>
  );
};

export default SearchableSelect;
