import { Minus, Plus } from 'lucide-react';

interface TouchStepperProps {
  label: string;
  value: number;
  onChange: (value: number) => void;
  decrement?: (value: number) => number;
  increment?: (value: number) => number;
  suffix?: string;
}

export function TouchStepper({ label, value, onChange, decrement = (current) => current - 1, increment = (current) => current + 1, suffix = '' }: TouchStepperProps) {
  return (
    <div className="touch-stepper">
      <button aria-label={`Decrease ${label}`} onClick={() => onChange(decrement(value))}><Minus size={18} /></button>
      <label><span>{label}</span><input aria-label={label} type="text" inputMode="none" data-osk-mode="numpad" value={value} onChange={(event) => onChange(Number(event.target.value))} /><small>{suffix}</small></label>
      <button aria-label={`Increase ${label}`} onClick={() => onChange(increment(value))}><Plus size={18} /></button>
    </div>
  );
}
