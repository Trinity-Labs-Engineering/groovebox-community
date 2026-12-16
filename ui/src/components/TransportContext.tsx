import { createContext, useCallback, useContext, useEffect, useMemo, useRef, useState, type ReactNode } from 'react';
import type { Page, TransportAction, TransportState } from '../types';
import type { PerformanceState } from '../types';
import * as api from '../lib/api';

type TransportPage = Exclude<Page, 'manager' | 'pads' | 'arranger'>;
type Handler = (action: TransportAction) => void;

interface TransportContextValue {
  states: Partial<Record<TransportPage, TransportState>>;
  register: (page: TransportPage, state: TransportState, handler: Handler) => () => void;
  trigger: (page: Page, action: TransportAction) => void;
  performance: PerformanceState;
  hydrated: boolean;
  setTempo: (bpm: number) => void;
  toggleBypass: (page: TransportPage) => void;
}

const TransportContext = createContext<TransportContextValue | null>(null);

export function TransportProvider({ children }: { children: ReactNode }) {
  const handlers = useRef<Partial<Record<TransportPage, Handler>>>({});
  const [hydrated, setHydrated] = useState(false);
  const [states, setStates] = useState<Partial<Record<TransportPage, TransportState>>>({});
  const [performance, setPerformance] = useState<PerformanceState>({ bpm: 120, playing: false, looping: true, position: 0, generation: 0, sceneRevision: 0, bypassed: { sequencer: false, recorder: false, synth: false }, synth: { one: { midiChannel: 1, transpose: 0, noteLow: 0, noteHigh: 127 }, two: { midiChannel: 2, transpose: 0, noteLow: 0, noteHigh: 127 } }, components: {} });

  useEffect(() => {
    let mounted = true;
    const refresh = () => void api.performanceState().then((value) => { if (mounted) { setPerformance(value); setHydrated(true); } }).catch(() => undefined);
    refresh(); const timer = window.setInterval(refresh, 750);
    return () => { mounted = false; window.clearInterval(timer); };
  }, []);

  const register = useCallback((page: TransportPage, state: TransportState, handler: Handler) => {
    handlers.current[page] = handler;
    setStates((current) => ({ ...current, [page]: state }));
    return () => { delete handlers.current[page]; };
  }, []);

  const trigger = useCallback((page: Page, action: TransportAction) => {
    if (page === 'pads' || page === 'arranger') return;
    if (action === 'record') { if (page !== 'manager') handlers.current[page]?.(action); return; }
    (Object.keys(handlers.current) as TransportPage[]).forEach((target) => {
      if (!performance.bypassed[target]) handlers.current[target]?.(action);
    });
    const transportAction = action === 'play' || action === 'rewind' || action === 'loop' ? action : null;
    const nextValue = action === 'play' ? !performance.playing : action === 'loop' ? !performance.looping : undefined;
    if (action === 'play') setPerformance((current) => ({ ...current, playing: Boolean(nextValue) }));
    if (action === 'loop') setPerformance((current) => ({ ...current, looping: Boolean(nextValue) }));
    if (transportAction) void api.performanceTransport(transportAction, nextValue).then(setPerformance).catch(() => undefined);
  }, [performance]);

  const setTempo = useCallback((bpm: number) => { void api.setPerformanceTempo(bpm).then(setPerformance).catch(() => undefined); }, []);
  const toggleBypass = useCallback((page: TransportPage) => { void api.togglePerformanceBypass(page).then(setPerformance).catch(() => undefined); }, []);

  const value = useMemo(() => ({ states, register, trigger, performance, hydrated, setTempo, toggleBypass }), [states, register, trigger, performance, hydrated, setTempo, toggleBypass]);
  return <TransportContext.Provider value={value}>{children}</TransportContext.Provider>;
}

export function useTransport() {
  const value = useContext(TransportContext);
  if (!value) throw new Error('TransportProvider is missing');
  return value;
}

export function usePageTransport(page: TransportPage, state: TransportState, handler: Handler) {
  const { register } = useTransport();
  const handlerRef = useRef(handler);
  handlerRef.current = handler;
  useEffect(() => register(page, state, (action) => handlerRef.current(action)), [register, page, state.playing, state.recording, state.looping]);
}
