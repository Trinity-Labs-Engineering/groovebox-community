import { SwipeSelect } from './SwipeSelect';
import { Gauge, MousePointerClick, Music2 } from 'lucide-react';
import type { TimeSignature } from '../types';

interface TimingControlsProps {
  bpm: number;
  signature: TimeSignature;
  click: boolean;
  onTempo: (value: number) => void;
  onSignature: (numerator: number, denominator: number) => void;
  onClick: () => void;
  recorder?: boolean;
}

export function TimingControls({ bpm, signature, click, onTempo, onSignature, onClick, recorder = false }: TimingControlsProps) {
  return <div className="timing-matrix">
    <label className="timing-pill"><Gauge aria-hidden="true" /><span>Tempo</span><input aria-label="Tempo" type="text" inputMode="none" data-osk-mode="numpad" value={bpm} onChange={(event) => onTempo(Number(event.target.value))} /><small>BPM</small></label>
    <div className="timing-pill timing-meter"><Music2 aria-hidden="true" /><span>Meter</span><input aria-label={recorder ? 'Meter top' : 'Beats per bar'} type="text" inputMode="none" data-osk-mode="numpad" value={signature.numerator} onChange={(event) => onSignature(Number(event.target.value), signature.denominator)} /><span aria-hidden="true">/</span><SwipeSelect label={recorder ? "Meter bottom" : "Beat unit"} value={String(signature.denominator)} options={[2, 4, 8, 16, 32, 64, 128].map((value) => ({ value: String(value), label: String(value) }))} onChange={(value) => onSignature(signature.numerator, Number(value))} /></div>
    <button type="button" className={`timing-click${click ? ' active' : ''}`} aria-pressed={click} onClick={onClick}><MousePointerClick aria-hidden="true" /><span>Click</span><small>{click ? 'On' : 'Off'}</small></button>
  </div>;
}
