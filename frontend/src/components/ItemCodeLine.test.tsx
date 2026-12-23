import { fireEvent, render, screen, waitFor } from '@testing-library/react';
import { describe, expect, it, vi } from 'vitest';
import ItemCodeLine from './ItemCodeLine';

describe('ItemCodeLine', () => {
  it('shows the full name and links the code to Master Data in a new tab', () => {
    render(<ItemCodeLine code="3030700004" name="Spunlace Polymorph Biru 45 gsm lebar 30 cm" />);
    expect(screen.getByText('Spunlace Polymorph Biru 45 gsm lebar 30 cm')).toBeTruthy();
    const link = screen.getByText('3030700004').closest('a')!;
    expect(link.getAttribute('href')).toBe('/app/master-data?cari=3030700004');
    expect(link.getAttribute('target')).toBe('_blank');
  });

  it('copies only the code, also without the clipboard API (plain http)', async () => {
    const exec = vi.fn(() => true);
    (document as any).execCommand = exec;
    render(<ItemCodeLine code="3030700004" name="Kain" />);
    fireEvent.click(screen.getByLabelText('Salin kode 3030700004'));
    await waitFor(() => expect(exec).toHaveBeenCalledWith('copy'));
  });

  it('renders nothing when no item is chosen', () => {
    const { container } = render(<ItemCodeLine />);
    expect(container.innerHTML).toBe('');
  });
});
