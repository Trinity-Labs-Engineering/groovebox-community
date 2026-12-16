import { ChevronLeft, ChevronRight } from 'lucide-react';
import { useRef, type KeyboardEvent, type PointerEvent } from 'react';

interface Option { value: string; label: string }
interface SwipeSelectProps {
  label: string;
  value: string;
  options: Option[];
  onChange: (value: string) => void;
  disabled?: boolean;
}

export function SwipeSelect({ label, value, options, onChange, disabled = false }: SwipeSelectProps) {
  const start = useRef<{ id: number; x: number; y: number } | null>(null);
  const index = options.findIndex((option) => option.value === value);
  const move = (delta: number) => {
    if (disabled || !options.length) return;
    const next = Math.max(0, Math.min(options.length - 1, (index < 0 ? (delta > 0 ? -1 : options.length) : index) + delta));
    if (next !== index) onChange(options[next].value);
  };
  const pointerDown = (event: PointerEvent<HTMLDivElement>) => {
    if (!event.isPrimary || disabled || (event.target as HTMLElement).closest('button')) return;
    start.current = { id: event.pointerId, x: event.clientX, y: event.clientY };
    event.currentTarget.setPointerCapture?.(event.pointerId);
  };
  const pointerUp = (event: PointerEvent<HTMLDivElement>) => {
    const origin = start.current; start.current = null;
    if (!origin || origin.id !== event.pointerId) return;
    const dx = event.clientX - origin.x, dy = event.clientY - origin.y;
    if (Math.abs(dx) >= 44 && Math.abs(dx) > Math.abs(dy)) move(dx < 0 ? 1 : -1);
  };
  const keyDown = (event: KeyboardEvent<HTMLDivElement>) => {
    if (event.key === 'ArrowRight' || event.key === 'ArrowUp') { event.preventDefault(); move(1); }
    if (event.key === 'ArrowLeft' || event.key === 'ArrowDown') { event.preventDefault(); move(-1); }
  };
  return <div className="swipe-select" role="group" aria-label={label} onPointerDown={pointerDown} onPointerUp={pointerUp} onPointerCancel={() => { start.current = null; }} onKeyDown={keyDown}>
    <button type="button" aria-label={`Previous ${label}`} disabled={disabled || index === 0 || !options.length} onClick={() => move(-1)}><ChevronLeft /></button>
    <span aria-live="polite">{options[index]?.label ?? 'Choose'}</span>
    <button type="button" aria-label={`Next ${label}`} disabled={disabled || index === options.length - 1 || !options.length} onClick={() => move(1)}><ChevronRight /></button>
  </div>;
}
