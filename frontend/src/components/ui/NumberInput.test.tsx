import { describe, it, expect } from 'vitest'
import { useState } from 'react'
import { render, screen, fireEvent } from '@testing-library/react'
import NumberInput from './NumberInput'

function Harness({ currency = false, start = '' as string | number }: { currency?: boolean; start?: string | number }) {
  const [v, setV] = useState<string | number>(start)
  return (
    <div>
      <NumberInput data-testid="n" name="qty" value={v} currency={currency} onChange={(e) => setV(e.target.value)} />
      <span data-testid="raw">{String(v)}</span>
    </div>
  )
}

describe('NumberInput', () => {
  it('shows grouped text but keeps the raw number for the parent', () => {
    render(<Harness />)
    const input = screen.getByTestId('n') as HTMLInputElement
    fireEvent.change(input, { target: { value: '1234567' } })
    expect(input.value).toBe('1.234.567')
    expect(screen.getByTestId('raw').textContent).toBe('1234567')
  })
  it('supports decimals typed with a comma', () => {
    render(<Harness />)
    const input = screen.getByTestId('n') as HTMLInputElement
    fireEvent.change(input, { target: { value: '12,' } })
    expect(input.value).toBe('12,')
    fireEvent.change(input, { target: { value: '12,5' } })
    expect(input.value).toBe('12,5')
    expect(screen.getByTestId('raw').textContent).toBe('12.5')
  })
  it('prefixes Rp for currency and shows the initial value formatted', () => {
    render(<Harness currency start={2500000} />)
    expect((screen.getByTestId('n') as HTMLInputElement).value).toBe('Rp 2.500.000')
  })
  it('clears to an empty string', () => {
    render(<Harness start={5} />)
    const input = screen.getByTestId('n') as HTMLInputElement
    fireEvent.change(input, { target: { value: '' } })
    expect(screen.getByTestId('raw').textContent).toBe('')
  })
})

import { useForm } from 'react-hook-form'

function RhfHarness({ onSubmit }: { onSubmit: (v: any) => void }) {
  const { register, handleSubmit, watch } = useForm({ defaultValues: { price: 2500000 as any, qty: '' as any } })
  return (
    <form onSubmit={handleSubmit(onSubmit)}>
      <NumberInput data-testid="price" currency {...register('price', { required: true, min: 1 })} />
      <NumberInput data-testid="qty" {...register('qty')} />
      <span data-testid="w">{String(watch('qty'))}</span>
      <button type="submit">go</button>
    </form>
  )
}

describe('NumberInput with react-hook-form register', () => {
  it('shows formatted defaults, formats typing and submits raw numbers', async () => {
    let submitted: any = null
    render(<RhfHarness onSubmit={(v) => { submitted = v }} />)
    const price = screen.getByTestId('price') as HTMLInputElement
    const qty = screen.getByTestId('qty') as HTMLInputElement
    expect(price.value).toBe('2500000')           // property reads raw
    expect(price.getAttribute('value') ?? '').not.toBe('2.500.000')
    fireEvent.input(qty, { target: { value: '1234,5' } })
    fireEvent.change(qty, { target: { value: '1234,5' } })
    expect(qty.value).toBe('1234.5')
    expect(screen.getByTestId('w').textContent).toBe('1234.5')
    fireEvent.click(screen.getByText('go'))
    await new Promise((r) => setTimeout(r, 20))
    expect(String(submitted.price)).toBe('2500000')
    expect(String(submitted.qty)).toBe('1234.5')
  })
  it('types a negative currency amount character by character without losing the minus', async () => {
    const { default: userEvent } = await import('@testing-library/user-event')
    render(<Harness currency />)
    const input = screen.getByTestId('n') as HTMLInputElement
    await userEvent.click(input)
    await userEvent.keyboard('-50000')
    expect(input.value).toBe('Rp -50.000')
    expect(screen.getByTestId('raw').textContent).toBe('-50000')
  })

  it('keeps typed decimals when the parent converts the text to a number on every keystroke', () => {
    function NumericParent() {
      const [v, setV] = useState<number>(0)
      return (
        <div>
          <NumberInput data-testid="n" value={v || ''} onChange={(e) => setV(parseFloat(e.target.value) || 0)} />
          <span data-testid="val">{v}</span>
        </div>
      )
    }
    render(<NumericParent />)
    const input = screen.getByTestId('n') as HTMLInputElement
    fireEvent.change(input, { target: { value: '0,' } })
    expect(input.value).toBe('0,')
    fireEvent.change(input, { target: { value: '0,5' } })
    expect(input.value).toBe('0,5')
    expect(screen.getByTestId('val').textContent).toBe('0.5')
    fireEvent.change(input, { target: { value: '12,' } })
    expect(input.value).toBe('12,')
    fireEvent.change(input, { target: { value: '12,50' } })
    expect(input.value).toBe('12,50')
    expect(screen.getByTestId('val').textContent).toBe('12.5')
    fireEvent.change(input, { target: { value: '' } })
    expect(input.value).toBe('')
  })
  it('still follows a different value set by the parent (reset)', () => {
    function Resettable() {
      const [v, setV] = useState<number>(0)
      return (
        <div>
          <NumberInput data-testid="n" value={v || ''} onChange={(e) => setV(parseFloat(e.target.value) || 0)} />
          <button onClick={() => setV(0)}>reset</button>
        </div>
      )
    }
    render(<Resettable />)
    const input = screen.getByTestId('n') as HTMLInputElement
    fireEvent.change(input, { target: { value: '7,5' } })
    expect(input.value).toBe('7,5')
    fireEvent.click(screen.getByText('reset'))
    expect(input.value).toBe('')
  })
})

describe('decimal separator from the numeric keypad', () => {
  it.each([['1234.56', '1.234,56', '1234.56'], ['1234567.5', '1.234.567,5', '1234567.5'], ['0.02', '0,02', '0.02'], ['1234,56', '1.234,56', '1234.56'], ['12.3.4', '12,34', '12.34']])(
    'typing %s shows %s', async (keys, shown, raw) => {
      const { default: userEvent } = await import('@testing-library/user-event')
      render(<Harness />)
      const input = screen.getByTestId('n') as HTMLInputElement
      await userEvent.click(input)
      await userEvent.keyboard(keys)
      expect(input.value).toBe(shown)
      expect(screen.getByTestId('raw').textContent).toBe(raw)
    })
  it('accepts a dot in the middle of a grouped number and in currency fields', async () => {
    const { default: userEvent } = await import('@testing-library/user-event')
    render(<Harness currency start={123456} />)
    const input = screen.getByTestId('n') as HTMLInputElement
    await userEvent.type(input, '.', { initialSelectionStart: 9, initialSelectionEnd: 9 })
    expect(input.value).toBe('Rp 12.345,6')
  })
  it('works in react-hook-form fields', () => {
    // user-event keeps its own copy of the value and does not see the one this field redefines, so type by hand.
    render(<RhfHarness onSubmit={() => {}} />)
    const qty = screen.getByTestId('qty') as HTMLInputElement
    const dom = Object.getOwnPropertyDescriptor(HTMLInputElement.prototype, 'value')!
    const type = (ch: string) => {
      const text = dom.get!.call(qty) + ch
      dom.set!.call(qty, text)
      qty.setSelectionRange(text.length, text.length)
      fireEvent(qty, new InputEvent('input', { bubbles: true, inputType: 'insertText', data: ch }))
    }
    Array.from('1234.5').forEach(type)
    expect(dom.get!.call(qty)).toBe('1.234,5')
    expect(screen.getByTestId('w').textContent).toBe('1234.5')
  })
  it('keeps the caret right of the comma when the separator is typed first', () => {
    render(<Harness />)
    const input = screen.getByTestId('n') as HTMLInputElement
    input.focus()
    fireEvent.change(input, { target: { value: ',' } })
    expect([input.value, input.selectionStart]).toEqual(['0,', 2])
    input.setRangeText('3', 2, 2, 'end')
    fireEvent.input(input)
    expect(screen.getByTestId('raw').textContent).toBe('0.3')
  })
  it('still removes digits from a grouped number without turning the dot into a decimal', async () => {
    const { default: userEvent } = await import('@testing-library/user-event')
    render(<Harness start={1234} />)
    const input = screen.getByTestId('n') as HTMLInputElement
    await userEvent.click(input)
    await userEvent.keyboard('{Backspace}')
    expect(screen.getByTestId('raw').textContent).toBe('123')
  })
})
