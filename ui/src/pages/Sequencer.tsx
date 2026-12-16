import { ChangeEvent, PointerEvent, useEffect, useMemo, useRef, useState } from 'react';
import { Check, FolderOpen, Gauge, Minus, MousePointerClick, Music2, PackageOpen, Plus, Save, X } from 'lucide-react';
import { PageActions } from '../components/PageActions';
import { BottomBar } from '../components/BottomBar';
import { ControlButton } from '../components/ControlButton';
import { SwipeSelect } from '../components/SwipeSelect';
import { TimingControls } from '../components/TimingControls';
import { usePageTransport, useTransport } from '../components/TransportContext';
import * as api from '../lib/api';
import type { Kit, PatternStep, TimeSignature } from '../types';

const laneNames = ['Kick', 'Snare', 'Closed hat', 'Open hat', 'Low tom', 'High tom', 'Clap', 'Percussion'];
const laneColours = ['cyan', 'violet', 'amber', 'green', 'blue', 'pink', 'orange', 'lime'];

interface LaneState {
  label: string;
  sample: string;
  path: string;
  note: number;
  muted: boolean;
}

type SequencerDialog = 'tempo' | 'meter' | 'kit' | 'lane' | 'pattern' | null;
type SelectedStep = { lane: number; step: number } | null;

function closestDenominator(value: number) {
  return [2, 4, 8, 16, 32, 64, 128].reduce((closest, option) => Math.abs(option - value) < Math.abs(closest - value) ? option : closest, 4);
}

function stepsPerBar(signature: TimeSignature) {
  return signature.numerator * Math.max(1, 16 / signature.denominator);
}

interface DialogStepperProps {
  label: string;
  value: number;
  onChange: (value: number) => void;
  decrement?: () => void;
  increment?: () => void;
  min?: number;
  max?: number;
  suffix?: string;
}

function DialogStepper({ label, value, onChange, decrement, increment, min, max, suffix }: DialogStepperProps) {
  return (
    <div className="dialog-stepper">
      <span>{label}</span>
      <button aria-label={`Decrease ${label}`} onClick={decrement ?? (() => onChange(Math.max(min ?? -Infinity, value - 1)))}><Minus size={22} /></button>
      <label>
        <input aria-label={label} type="text" inputMode="none" data-osk-mode="numpad" min={min} max={max} value={value} onChange={(event) => onChange(Number(event.target.value))} />
        {suffix ? <small>{suffix}</small> : null}
      </label>
      <button aria-label={`Increase ${label}`} onClick={increment ?? (() => onChange(Math.min(max ?? Infinity, value + 1)))}><Plus size={22} /></button>
    </div>
  );
}

function usedLanes(steps: PatternStep[]) {
  return [...new Set(steps.map((step) => step.lane))]
    .filter((lane) => Number.isInteger(lane) && lane >= 0 && lane < laneNames.length).sort((a, b) => a - b);
}

function stepKey(lane: number, step: number) {
  return `${lane}:${step}`;
}

export function Sequencer({ active = false }: { active?: boolean }) {
  const { performance: shared, hydrated, setTempo } = useTransport();
  const bpm = shared.bpm;
  const [bars, setBars] = useState(1);
  const [bar, setBar] = useState(0);
  const [patternName, setPatternName] = useState('New Beat');
  const [steps, setSteps] = useState<Record<string, number>>({
    '0:0': 127, '0:4': 118, '0:8': 127, '0:12': 118,
    '1:4': 116, '1:12': 120,
    '2:0': 82, '2:2': 72, '2:4': 86, '2:6': 72, '2:8': 84, '2:10': 72, '2:12': 88, '2:14': 72,
  });
  const [lanes, setLanes] = useState<LaneState[]>(laneNames.map((_, lane) => ({
    label: laneNames[lane], sample: '', path: '', note: 36 + lane, muted: false,
  })));
  const [visibleLanes, setVisibleLanes] = useState<number[]>([0, 1, 2]);
  const [playing, setPlaying] = useState(false);
  const [recording, setRecording] = useState(false);
  const [looping, setLooping] = useState(true);
  const [metronome, setMetronome] = useState(false);
  const [timeSignature, setTimeSignature] = useState<TimeSignature>({ numerator: 4, denominator: 4 });
  const [playhead, setPlayhead] = useState(0);
  const [kits, setKits] = useState<Kit[]>([]);
  const [kitId, setKitId] = useState('');
  const [kitName, setKitName] = useState('New Kit');
  const [kitDirty, setKitDirty] = useState(false);
  const [status, setStatus] = useState('Pattern ready');
  const [editingLane, setEditingLane] = useState(0);
  const [dialog, setDialog] = useState<SequencerDialog>(null);
  const [tempoDraft, setTempoDraft] = useState(bpm);
  const [meterDraft, setMeterDraft] = useState<TimeSignature>(timeSignature);
  const [selectedStep, setSelectedStep] = useState<SelectedStep>(null);
  const midiInput = useRef<HTMLInputElement>(null);
  const channelSwipe = useRef<{ id: number; visited: Set<number>; lane: number; x: number; y: number; moved: boolean } | null>(null);
  const lastChannelTap = useRef<{ lane: number; time: number } | null>(null);
  const playStarted = useRef(0);
  const sceneGeneration = useRef<number | null>(null);
  const visibleSteps = stepsPerBar(timeSignature);
  const stepsPerBeat = Math.max(1, 16 / timeSignature.denominator);

  useEffect(() => { void api.listObjects('kit').then(setKits).catch(() => undefined); }, []);
  useEffect(() => {
    const sync = (event: Event) => {
      const detail = (event as CustomEvent<{ lanes: LaneState[]; kitId: string }>).detail;
      setLanes(detail.lanes); setKitId(detail.kitId); setKitDirty(true);
    };
    window.addEventListener('groovebox-pad-lanes', sync);
    return () => window.removeEventListener('groovebox-pad-lanes', sync);
  }, []);
  useEffect(() => { setPlaying(shared.playing && !shared.bypassed.sequencer); }, [shared.playing, shared.bypassed.sequencer]);
  useEffect(() => {
    if (!hydrated || sceneGeneration.current === shared.sceneRevision) return;
    sceneGeneration.current = shared.sceneRevision;
    const value = shared.components.sequencer;
    if (!value || !Array.isArray(value.steps)) return;
    setPatternName(String(value.patternName ?? 'Scene Pattern')); setBars(Number(value.bars ?? 1));
    setSteps(Object.fromEntries((value.steps as PatternStep[]).map((step) => [stepKey(step.lane, step.step), step.velocity])));
    if (value.timeSignature) setTimeSignature(value.timeSignature as TimeSignature);
    if (Array.isArray(value.lanes)) setLanes(laneNames.map((label, lane) => ({
      label, sample: '', path: '', note: 36 + lane, muted: false,
      ...(value.lanes as Partial<LaneState>[])[lane],
    })));
    const restored = Array.isArray(value.visibleLanes) ? value.visibleLanes as number[] : [];
    setVisibleLanes(usedLanes([
      ...(value.steps as PatternStep[]),
      ...restored.map((lane) => ({ lane, step: 0, velocity: 0 })),
    ]));
    setSelectedStep(null);
    setKitId(String(value.kitId ?? '')); setBar(0);
  }, [hydrated, shared.sceneRevision, shared.components]);
  useEffect(() => {
    if (!playing) return;
    const duration = bars * timeSignature.numerator * (60 / bpm) * (4 / timeSignature.denominator);
    playStarted.current = performance.now() - playhead * duration * 1000;
    let frame = 0;
    const animate = (now: number) => {
      const next = (now - playStarted.current) / (duration * 1000);
      if (next >= 1) {
        if (looping) { playStarted.current = now; setPlayhead(0); }
        else { setPlayhead(1); setPlaying(false); return; }
      } else setPlayhead(next);
      frame = requestAnimationFrame(animate);
    };
    frame = requestAnimationFrame(animate);
    return () => cancelAnimationFrame(frame);
  }, [playing, bpm, bars, timeSignature.numerator, timeSignature.denominator, looping]);

  const patternSteps = useMemo<PatternStep[]>(() => Object.entries(steps).map(([key, velocity]) => {
    const [lane, step] = key.split(':').map(Number);
    return { lane, step, velocity };
  }), [steps]);
  useEffect(() => {
    if (!hydrated) return;
    const timer = window.setTimeout(() => void api.updatePerformanceComponent('sequencer', { patternName, bars, steps: patternSteps, timeSignature, lanes, visibleLanes, kitId }).catch((error) => {
      setStatus(error instanceof Error ? error.message : 'Could not update audio');
    }), 350);
    return () => window.clearTimeout(timer);
  }, [patternName, bars, patternSteps, timeSignature, lanes, visibleLanes, kitId, hydrated]);

  const reportError = (error: unknown) => setStatus(error instanceof Error ? error.message : 'Audio service unavailable');

  const commitPattern = async () => {
    const result = await api.savePattern(patternName, bpm, bars, patternSteps, timeSignature);
    setStatus(`${result.id} · ${result.stepCount} notes · ${bpm} BPM`);
  };

  const toggleStep = (lane: number, visibleStep: number) => {
    const absoluteStep = bar * visibleSteps + visibleStep;
    const key = stepKey(lane, absoluteStep);
    if (!Object.prototype.hasOwnProperty.call(steps, key)) {
      setSteps((current) => ({ ...current, [key]: 108 }));
      setSelectedStep(null);
    } else if (selectedStep?.lane === lane && selectedStep.step === absoluteStep) {
      setSteps((current) => {
        const next = { ...current }; delete next[key]; return next;
      });
      setSelectedStep(null);
    } else {
      setSelectedStep({ lane, step: absoluteStep });
    }
  };

  const changeBars = (value: number) => {
    const nextBars = Math.max(1, Math.min(8, value));
    setBars(nextBars);
    setBar((current) => Math.min(current, nextBars - 1));
    setSelectedStep(null);
    setSteps((current) => Object.fromEntries(Object.entries(current).filter(([key]) => Number(key.split(':')[1]) < nextBars * visibleSteps)));
  };

  const updateLane = (lane: number, patch: Partial<LaneState>) => {
    setLanes((current) => current.map((item, index) => index === lane ? { ...item, ...patch } : item));
    setKitDirty(true);
  };

  const handleSample = async (lane: number, event: ChangeEvent<HTMLInputElement>) => {
    const file = event.target.files?.[0];
    if (!file) return;
    setStatus(`Loading ${file.name}…`);
    try {
      const uploaded = await api.uploadSample(lane, file);
      updateLane(lane, { sample: file.name, path: uploaded.id });
      setStatus(`${laneNames[lane]} loaded · ${file.name}`);
    } catch (error) {
      reportError(error);
    }
  };

  const loadKit = async (id: string) => {
    if (!id) return;
    try {
      const kit = await api.objectAction('kit', 'load', id) as Kit;
      setKitId(kit.id); setKitName(kit.name);
      setLanes(laneNames.map((label, index) => {
        const sample = kit.samples[index];
        return sample ? { label: sample.label, sample: sample.path.split('/').pop() ?? '', path: sample.path, note: sample.note, muted: false }
          : { label, sample: '', path: '', note: 36 + index, muted: false };
      }));
      setKitDirty(false); setStatus(`Kit ${kit.name} loaded · CC 0 ${kit.midiIndex}`);
    } catch (error) { reportError(error); }
  };

  const saveCurrentKit = async () => {
    try {
      const kit = await api.saveKit(kitName, lanes.map((lane) => ({ label: lane.label, path: lane.path, note: lane.note })));
      setKits((current) => [...current, kit]); setKitId(kit.id); setKitDirty(false);
      setStatus(`${kit.name} saved as Kit ${kit.midiIndex} · CC 0 ${kit.midiIndex}`);
    } catch (error) { reportError(error); }
  };

  const start = async () => {
    try {
      if (playhead >= 1) setPlayhead(0);
      await commitPattern();
      if (recording) await api.rpc('sequencer', 'record', [1]);
      await api.rpc('sequencer', 'play', [1]);
      setPlaying(true);
      setStatus(`Playing ${patternName} at ${bpm} BPM`);
    } catch (error) {
      reportError(error);
    }
  };

  const pause = () => {
    setPlaying(false);
    void api.rpc('sequencer', 'play', [0]).catch(reportError);
    if (recording) void api.rpc('sequencer', 'record', [0]).catch(reportError);
    setStatus(`Stopped at ${(playhead * 100).toFixed(1)}%${recording ? ' · record remains armed' : ''}`);
  };

  const importMidi = async (event: ChangeEvent<HTMLInputElement>) => {
    const file = event.target.files?.[0];
    if (!file) return;
    try {
      const loaded = await api.uploadMidi(file);
      setPatternName(file.name.replace(/\.(mid|midi)$/i, ''));
      if (loaded.pattern) {
        setVisibleLanes(usedLanes(loaded.pattern.steps)); setSelectedStep(null); setBar(0);
        setTempo(loaded.pattern.bpm); setBars(loaded.pattern.bars); setTimeSignature(loaded.pattern.timeSignature);
        setSteps(Object.fromEntries(loaded.pattern.steps.map((step) => [stepKey(step.lane, step.step), step.velocity])));
      }
      setStatus(`${file.name} loaded into sequencer8`);
    } catch (error) {
      reportError(error);
    }
  };

  const changeTempo = (value: number) => {
    const next = Number.isFinite(value) ? Math.max(1, value) : 1;
    setTempo(next);
  };
  const changeSignature = (numerator: number, denominator: number) => {
    const next = { numerator: Math.max(1, Math.min(255, Math.round(numerator))), denominator: closestDenominator(denominator) };
    const oldStepsPerBar = stepsPerBar(timeSignature);
    const nextStepsPerBar = stepsPerBar(next);
    setSteps((current) => {
      const remapped: Record<string, number> = {};
      Object.entries(current).forEach(([key, velocity]) => {
        const [lane, absoluteStep] = key.split(':').map(Number);
        const sourceBar = Math.floor(absoluteStep / oldStepsPerBar);
        const stepInBar = absoluteStep % oldStepsPerBar;
        if (sourceBar < bars && stepInBar < nextStepsPerBar) remapped[stepKey(lane, sourceBar * nextStepsPerBar + stepInBar)] = velocity;
      });
      return remapped;
    });
    setSelectedStep(null);
    setTimeSignature(next);
    void api.rpc('sequencer', 'time_signature', [next.numerator, next.denominator]).catch(reportError);
  };
  usePageTransport('sequencer', { playing, recording, looping }, (action) => {
    if (action === 'rewind') { setPlayhead(0); void api.rpc('sequencer', 'seek', [0]).catch(reportError); }
    else if (action === 'play') { if (playing) pause(); else void start(); }
    else if (action === 'record') {
      setRecording((value) => !value); setStatus(recording ? 'MIDI record disarmed' : 'MIDI record armed; press Play to begin');
    }
    else { const next = !looping; setLooping(next); void api.rpc('sequencer', 'loop', [next ? 1 : 0]).catch(reportError); }
  });

  const editChannel = (lane: number) => { setEditingLane(lane); setDialog('lane'); };
  const toggleChannelMute = (lane: number) => {
    const muted = !lanes[lane].muted;
    updateLane(lane, { muted });
    void api.rpc('sequencer', 'sample_mute', [lane, muted ? 1 : 0]).catch(reportError);
  };
  const beginChannelSwipe = (event: PointerEvent<HTMLDivElement>) => {
    const button = (event.target as HTMLElement).closest<HTMLElement>('[data-channel]');
    if (!button || event.button !== 0 || channelSwipe.current) return;
    const lane = Number(button.dataset.channel);
    event.preventDefault();
    event.currentTarget.setPointerCapture?.(event.pointerId);
    channelSwipe.current = { id: event.pointerId, visited: new Set([lane]), lane, x: event.clientX, y: event.clientY, moved: false };
    toggleChannelMute(lane);
  };
  const moveChannelSwipe = (event: PointerEvent<HTMLDivElement>) => {
    const swipe = channelSwipe.current;
    if (!swipe || swipe.id !== event.pointerId) return;
    if (Math.hypot(event.clientX - swipe.x, event.clientY - swipe.y) > 8) swipe.moved = true;
    if (!swipe.moved) return;
    event.currentTarget.querySelectorAll<HTMLElement>('[data-channel]').forEach((button) => {
      const rect = button.getBoundingClientRect();
      const lane = Number(button.dataset.channel);
      // Test the whole segment so fast swipes also catch channels between pointer events.
      const dy = event.clientY - swipe.y;
      const t = dy === 0 ? 0 : Math.max(0, Math.min(1, ((rect.top + rect.bottom) / 2 - swipe.y) / dy));
      const x = swipe.x + (event.clientX - swipe.x) * t;
      const y = swipe.y + dy * t;
      if (x >= rect.left && x <= rect.right && y >= rect.top && y <= rect.bottom && !swipe.visited.has(lane)) {
        swipe.visited.add(lane); toggleChannelMute(lane);
      }
    });
    swipe.x = event.clientX; swipe.y = event.clientY;
  };
  const endChannelSwipe = (event: PointerEvent<HTMLDivElement>) => {
    const swipe = channelSwipe.current;
    if (!swipe || swipe.id !== event.pointerId) return;
    if (!swipe.moved && event.type === 'pointerup') {
      const previous = lastChannelTap.current;
      if (previous?.lane === swipe.lane && performance.now() - previous.time < 350) {
        editChannel(swipe.lane); lastChannelTap.current = null;
      } else lastChannelTap.current = { lane: swipe.lane, time: performance.now() };
    } else lastChannelTap.current = null;
    channelSwipe.current = null;
  };

  const canAddLane = visibleLanes.length < laneNames.length;
  const gridRows = visibleLanes.length + (canAddLane ? 1 : 0);
  const addLane = () => {
    const lane = laneNames.findIndex((_, index) => !visibleLanes.includes(index));
    if (lane < 0) return;
    setVisibleLanes((current) => [...current, lane].sort((a, b) => a - b));
    setEditingLane(lane); setDialog('lane');
  };

  return (
    <div className="page-layout sequencer-page">
      <div className="page-content sequencer-content">
        <section className="step-editor">
          <div className="step-grid" onPointerDown={beginChannelSwipe} onPointerMove={moveChannelSwipe} onPointerUp={endChannelSwipe} onPointerCancel={endChannelSwipe} onLostPointerCapture={endChannelSwipe} style={{ '--visible-steps': visibleSteps, '--lane-width': `calc(100% / ${visibleSteps + 1})`, '--grid-rows': gridRows, '--grid-min-width': `${(visibleSteps + 1) * 22}px` } as React.CSSProperties}>
            <div className="sequence-playhead" style={{ bottom: canAddLane ? 'calc((100% - 26px) / var(--grid-rows))' : 0, left: `calc(var(--lane-width) + (100% - var(--lane-width)) * ${Math.max(0, Math.min(1, playhead * bars - bar))})`, opacity: Math.floor(playhead * bars) === bar || (playhead === 1 && bar === bars - 1) ? 1 : 0 }} />
            <div className="step-header">
              <span aria-label="Channel">Ch</span>
              {Array.from({ length: visibleSteps }, (_, step) => (
                <span key={step} className={step % stepsPerBeat === 0 ? 'beat' : ''}>{step + 1}</span>
              ))}
            </div>
            {visibleLanes.map((laneIndex) => {
              const lane = lanes[laneIndex];
              return (
                <div className="lane-row" key={laneNames[laneIndex]}>
                  <button
                    data-channel={laneIndex}
                    className={`channel-button ${lane.muted ? 'muted' : ''}`}
                    aria-label={`Channel ${laneIndex + 1}: ${laneNames[laneIndex]}`}
                    aria-pressed={lane.muted}
                    aria-description={`Channel ${laneIndex + 1}: ${lane.label}. ${lane.muted ? 'Muted' : 'Unmuted'}. Tap to bypass. Double tap or press F2 to edit.`}
                    title={`${lane.label} · MIDI ${lane.note}${lane.sample ? ` · ${lane.sample}` : ''} — tap to bypass, double tap to edit`}
                    onClick={(event) => { if (event.detail === 0) toggleChannelMute(laneIndex); }}
                    onDoubleClick={() => editChannel(laneIndex)}
                    onKeyDown={(event) => { if (event.key === 'F2') { event.preventDefault(); editChannel(laneIndex); } }}
                  ><span className={`channel-number lane-colour ${laneColours[laneIndex]}`}>{laneIndex + 1}</span></button>
                  {Array.from({ length: visibleSteps }, (_, step) => {
                    const absoluteStep = bar * visibleSteps + step;
                    const key = stepKey(laneIndex, absoluteStep);
                    const active = Object.prototype.hasOwnProperty.call(steps, key);
                    const velocity = steps[key] ?? 0;
                    const selected = selectedStep?.lane === laneIndex && selectedStep.step === absoluteStep;
                    return (
                      <button
                        key={step}
                        aria-label={`${laneNames[laneIndex]} step ${step + 1}`}
                        aria-pressed={active}
                        className={`sequence-step ${step % stepsPerBeat === 0 ? 'beat' : ''} ${active ? `active ${laneColours[laneIndex]}` : ''} ${selected ? 'velocity-selected' : ''}`}
                        style={{ '--step-velocity': velocity / 127 } as React.CSSProperties}
                        onClick={() => toggleStep(laneIndex, step)}
                      >
                        {active ? <span /> : null}
                      </button>
                    );
                  })}
                </div>
              );
            })}
            {canAddLane ? <button className="add-lane-row" onClick={addLane}><Plus size={24} /> Add row</button> : null}
          </div>
        </section>
      </div>

      <PageActions active={active}>            <ControlButton icon={<FolderOpen size={21} />} compact onClick={() => midiInput.current?.click()}>Load MIDI</ControlButton>
            <ControlButton icon={<Save size={21} />} compact onClick={() => void commitPattern().catch(reportError)}>Save MIDI</ControlButton>
            <ControlButton icon={<MousePointerClick size={21} />} compact active={metronome} onClick={() => { const next = !metronome; setMetronome(next); void api.rpc('sequencer', 'metronome', [next ? 1 : 0]).catch(reportError); }}>Click</ControlButton>
<span className="action-empty" /></PageActions>
      <input ref={midiInput} className="visually-hidden" type="file" accept=".mid,.midi" onChange={(event) => void importMidi(event)} />
      <BottomBar page="sequencer" status={<><span className={`transport-light ${playing ? 'playing' : ''}`} /> {status}</>}>
        {selectedStep ? (
          <div className="velocity-editor">
            <div><span>Note velocity</span><strong>{lanes[selectedStep.lane]?.label} · step {selectedStep.step % visibleSteps + 1}</strong></div>
            <input aria-label="Note velocity" type="range" min="0" max="127" value={steps[stepKey(selectedStep.lane, selectedStep.step)] ?? 0} onChange={(event) => {
              const velocity = Number(event.target.value);
              setSteps((current) => ({ ...current, [stepKey(selectedStep.lane, selectedStep.step)]: velocity }));
            }} />
            <output>{steps[stepKey(selectedStep.lane, selectedStep.step)] ?? 0}</output>
            <button className="velocity-confirm" onClick={() => setSelectedStep(null)}><Check size={22} /> Confirm</button>
          </div>
        ) : (
          <>
            <button className="sequencer-value-tile" aria-label="Edit tempo" onClick={() => { setTempoDraft(bpm); setMeterDraft(timeSignature); setDialog('tempo'); }}><Gauge size={18} /><strong>{bpm}</strong><small>BPM</small></button>
            <button className="sequencer-value-tile" aria-label="Edit meter" onClick={() => { setTempoDraft(bpm); setMeterDraft(timeSignature); setDialog('meter'); }}><Music2 size={18} /><strong>{timeSignature.numerator}/{timeSignature.denominator}</strong><small>Meter</small></button>
            <button className="sequencer-value-tile kit-tile" aria-label="Select kit" onClick={() => setDialog('kit')}><PackageOpen size={18} /><strong>{kits.find((kit) => kit.id === kitId)?.name ?? 'Kit'}</strong><small>Select</small></button>
            <button className="sequencer-value-tile" aria-label="Edit pattern" onClick={() => setDialog('pattern')}><strong>{patternName}</strong><small>Pattern · {bars} bar{bars > 1 ? 's' : ''}</small></button>
            <div className="bar-pager"><button aria-label="Previous bar" disabled={bar === 0} onClick={() => setBar(bar - 1)}><Minus /></button><span>Bar {bar + 1} / {bars}</span><button aria-label="Next bar" disabled={bar === bars - 1} onClick={() => setBar(bar + 1)}><Plus /></button></div>
          </>
        )}
      </BottomBar>

      {dialog ? (
        <div className="dialog-backdrop" onMouseDown={(event) => { if (event.target === event.currentTarget) setDialog(null); }}>
          <section className={`sequencer-dialog dialog-${dialog}`} data-osk-persistent="true" data-osk-keep-controls="true" role="dialog" aria-modal="true" aria-labelledby="sequencer-dialog-title">
            <button data-osk-dismiss="true" className="dialog-close" aria-label="Close dialog" onClick={() => setDialog(null)}><X size={22} /></button>
            {dialog === 'lane' ? <>
              <span className="section-kicker">SAMPLER · LANE {editingLane + 1}</span><h2 id="sequencer-dialog-title">Edit sound</h2>
              <label className="dialog-field">Name<input aria-label={`Lane ${editingLane + 1} label`} value={lanes[editingLane].label} onChange={(event) => updateLane(editingLane, { label: event.target.value })} /></label>
              <label className="dialog-field">Sample<input aria-label="Sample path" readOnly value={lanes[editingLane].sample || lanes[editingLane].path} placeholder="Choose a sample below" /></label>
              <label className="sample-upload">Choose sample<input aria-label={`Load ${laneNames[editingLane]} sample`} type="file" accept={'audio/*,.wav,.flac,.aif,.aiff'} onChange={(event) => void handleSample(editingLane, event)} /></label>
              <DialogStepper label={`${laneNames[editingLane]} MIDI note`} value={lanes[editingLane].note} min={0} max={127} onChange={(value) => { const note = Math.max(0, Math.min(127, Math.round(value || 0))); updateLane(editingLane, { note }); void api.rpc('sequencer', 'sample_note', [editingLane, note]).catch(reportError); }} />
              <div className="dialog-actions">
                <button disabled={patternSteps.some((step) => step.lane === editingLane)} onClick={() => {
                  setVisibleLanes((current) => current.filter((lane) => lane !== editingLane));
                  setSelectedStep(null); setDialog(null);
                }}>Remove empty row</button>
                <button data-osk-dismiss="true" className="primary" onClick={() => setDialog(null)}>Done</button>
              </div>
            </> : null}
            {dialog === 'pattern' ? <>
              <span className="section-kicker">SEQUENCE</span><h2 id="sequencer-dialog-title">Pattern settings</h2>
              <label className="dialog-field">Name<input aria-label="Pattern name" value={patternName} onChange={(event) => setPatternName(event.target.value)} /></label>
              <div className="dialog-field"><span>Length</span><SwipeSelect label="Pattern length" value={String(bars)} options={[1, 2, 4, 8].map((value) => ({ value: String(value), label: `${value} ${value === 1 ? "bar" : "bars"}` }))} onChange={(value) => changeBars(Number(value))} /></div>
              <div className="dialog-actions"><button data-osk-dismiss="true" className="primary" onClick={() => setDialog(null)}>Done</button></div>
            </> : null}
            {dialog === 'tempo' || dialog === 'meter' ? <>
              <span className="section-kicker">PLAYBACK</span><h2 id="sequencer-dialog-title">Tempo &amp; meter</h2>
              <TimingControls bpm={tempoDraft} signature={meterDraft} click={metronome}
                onTempo={(value) => setTempoDraft(Math.max(1, Math.min(999, value || 1)))}
                onSignature={(numerator, denominator) => setMeterDraft({ numerator: Math.max(1, Math.min(255, numerator || 1)), denominator })}
                onClick={() => { const next = !metronome; setMetronome(next); void api.rpc('sequencer', 'metronome', [next ? 1 : 0]).catch(reportError); }} />
              <div className="dialog-actions"><button data-osk-dismiss="true" className="primary" onClick={() => { if (tempoDraft !== bpm) changeTempo(tempoDraft); if (meterDraft.numerator !== timeSignature.numerator || meterDraft.denominator !== timeSignature.denominator) changeSignature(meterDraft.numerator, meterDraft.denominator); setDialog(null); }}>{dialog === 'tempo' ? 'Apply tempo' : 'Apply meter'}</button></div>
            </> : null}
            {dialog === 'kit' ? <>
              <span className="section-kicker">SAMPLER</span><h2 id="sequencer-dialog-title">Choose a kit</h2>
              <div className="kit-carousel" aria-label="Available kits">
                {kits.length ? kits.map((kit) => <button key={kit.id} className={kit.id === kitId ? 'active' : ''} onClick={() => void loadKit(kit.id)}><strong>{kit.name}</strong><small>Kit {kit.midiIndex}</small></button>) : <p>No saved kits yet. Name this setup below to create one.</p>}
              </div>
              <div className="kit-save-row"><label><span>Kit name</span><input aria-label="Kit name" value={kitName} onChange={(event) => { setKitName(event.target.value); setKitDirty(true); }} /></label><button disabled={!kitDirty} onClick={() => void saveCurrentKit()}><Save size={20} /> Save kit</button></div>
              <div className="dialog-actions"><button data-osk-dismiss="true" className="primary" onClick={() => setDialog(null)}>Done</button></div>
            </> : null}
          </section>
        </div>
      ) : null}
    </div>
  );
}
