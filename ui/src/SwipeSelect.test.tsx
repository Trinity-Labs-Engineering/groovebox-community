import { fireEvent, render, screen } from '@testing-library/react';
import { useState } from 'react';
import { describe, expect, it } from 'vitest';
import { SwipeSelect } from './components/SwipeSelect';

function Example() {
  const [value, setValue] = useState('4');
  return <SwipeSelect label="Beat unit" value={value} options={['2', '4', '8'].map((item) => ({ value: item, label: item }))} onChange={setValue} />;
}

function pointer(type: string, x: number, y: number) {
  const event = new Event(type, { bubbles: true });
  Object.defineProperties(event, { pointerId: { value: 1 }, isPrimary: { value: true }, clientX: { value: x }, clientY: { value: y } });
  return event;
}

describe('SwipeSelect', () => {
  it('changes one option on horizontal swipes and supports arrows', () => {
    render(<Example />);
    const control = screen.getByRole('group', { name: 'Beat unit' });
    fireEvent(control, pointer('pointerdown', 150, 20));
    fireEvent(control, pointer('pointerup', 80, 22));
    expect(control.textContent).toBe('8');
    fireEvent(control, pointer('pointerdown', 80, 20));
    fireEvent(control, pointer('pointerup', 150, 22));
    expect(control.textContent).toBe('4');
    fireEvent.click(screen.getByRole('button', { name: 'Previous Beat unit' }));
    expect(control.textContent).toBe('2');
    fireEvent(control, pointer('pointerdown', 80, 20));
    fireEvent(control, pointer('pointerup', 90, 100));
    expect(control.textContent).toBe('2');
  });
});
