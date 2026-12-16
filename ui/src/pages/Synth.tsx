import { SwipeSelect } from '../components/SwipeSelect';
import { useEffect, useMemo, useRef, useState, type PointerEvent as ReactPointerEvent } from 'react';
import { CircleOff, Grid3X3, Keyboard, Minus, Plus, RefreshCw, Save, SlidersHorizontal, Waves, X } from 'lucide-react';
import { PageActions } from '../components/PageActions';
import { BottomBar } from '../components/BottomBar';
import { ControlButton } from '../components/ControlButton';
import { TouchStepper } from '../components/TouchStepper';
import { usePageTransport, useTransport } from '../components/TransportContext';
import * as api from '../lib/api';

const names = ['C', 'C♯', 'D', 'D♯', 'E', 'F', 'F♯', 'G', 'G♯', 'A', 'A♯', 'B'];
interface PianoKey { note: number; name: string; black: boolean }
interface SynthClip { id: number; note: number; start: number; length: number }
type Instance = 'one' | 'two';
type Mode = 'keyboard' | 'parameters' | 'roll';

const emptyState = (instance: Instance): api.SurgeState => ({ instance, connected: false, patch: '', patchPath: '', parameters: [], macroAssignments: [] });

function PatchPicker({ instance, patches, state, loading, onLoad }: {
  instance: Instance;
  patches: api.SurgePatch[];
  state: api.SurgeState;
  loading: boolean;
  onLoad: (id: string) => void;
}) {
  const groups = useMemo(() => Array.from(new Set(patches.map((patch) => `${patch.collection} · ${patch.category}`))), [patches]);
  const current = patches.find((patch) => patch.id === state.patch);
  const preferred = current ? `${current.collection} · ${current.category}` : groups.find((group) => group.endsWith('Templates')) ?? groups[0] ?? '';
  const [group, setGroup] = useState(preferred);

  useEffect(() => {
    if (current) setGroup(`${current.collection} · ${current.category}`);
    else if (!groups.includes(group)) setGroup(preferred);
  }, [current?.id, groups.length, preferred]);

  const visible = patches.filter((patch) => `${patch.collection} · ${patch.category}` === group);
  const currentInGroup = visible.some((patch) => patch.id === state.patch);

  return <div className={`surge-patch-card ${state.connected ? 'connected' : ''}`}>
    <div className="surge-instance-label"><span>Surge {instance === 'one' ? '1' : '2'}</span><small>{state.connected ? 'OSC linked' : 'Waiting for OSC'}</small></div>
    <label><span>Bank</span><select aria-label={`Surge ${instance === 'one' ? '1' : '2'} patch bank`} value={group} onChange={(event) => setGroup(event.target.value)} disabled={!groups.length}>{groups.map((item) => <option key={item}>{item}</option>)}</select></label>
    <label><span>Patch</span><select aria-label={`Surge ${instance === 'one' ? '1' : '2'} patch`} value={currentInGroup ? state.patch : ''} onChange={(event) => onLoad(event.target.value)} disabled={loading || !visible.length}><option value="" disabled>{loading ? 'Loading…' : 'Choose patch'}</option>{visible.map((patch) => <option key={patch.id} value={patch.id}>{patch.name}</option>)}</select></label>
  </div>;
}

export function Synth({ active = false }: { active?: boolean }) {
  const { performance: shared, setTempo } = useTransport();
  const bpm = shared.bpm;
  const playing = shared.playing;
  const looping = shared.looping;
  const [activeNotes, setActiveNotes] = useState<Set<number>>(new Set());
  const [sustain, setSustain] = useState(false);
  const [layer, setLayer] = useState<'dual' | Instance>('one');
  const [editInstance, setEditInstance] = useState<Instance>('one');
  const [routingOpen, setRoutingOpen] = useState(false);
  const [allParameters, setAllParameters] = useState(false);
  const [mode, setMode] = useState<Mode>('keyboard');
  const [status, setStatus] = useState('Connecting to both Surge XT control ports…');
  const [recordArmed, setRecordArmed] = useState(false);
  const [playStep, setPlayStep] = useState(0);
  const [rollName, setRollName] = useState('Synth Loop');
  const [clips, setClips] = useState<SynthClip[]>([{ id: 1, note: 48, start: 0, length: 4 }, { id: 2, note: 52, start: 4, length: 4 }, { id: 3, note: 55, start: 8, length: 8 }]);
  const [patches, setPatches] = useState<api.SurgePatch[]>([]);
  const [surgeStates, setSurgeStates] = useState<Record<Instance, api.SurgeState>>({ one: emptyState('one'), two: emptyState('two') });
  const [patchLoading, setPatchLoading] = useState<Instance | null>(null);
  const [parameterSearch, setParameterSearch] = useState('');
  const [parameterGroup, setParameterGroup] = useState('All');
  const nextId = useRef(4);
  const rollRef = useRef<HTMLDivElement>(null);
  const potDrag = useRef<{ address: string; y: number; value: number } | null>(null);
  const parameterTimers = useRef<Record<string, number>>({});
  const sceneGeneration = useRef(shared.sceneRevision);

  const refreshSurge = (showStatus = false) => {
    if (showStatus) setStatus('Refreshing both Surge parameter maps…');
    return Promise.all([api.surgeState('one', true), api.surgeState('two', true)]).then(([one, two]) => {
      if (Array.isArray(one.parameters) && Array.isArray(two.parameters)) {
        setSurgeStates({ one, two });
        setStatus(`${one.parameters.length + two.parameters.length} live controls mapped across both Surge instances`);
      }
    }).catch(() => setStatus('Surge XT OSC return channels are unavailable'));
  };

  useEffect(() => {
    let disposed = false;
    let retryTimer = 0;
    const connect = async () => {
      const [patchResult, stateResult] = await Promise.allSettled([
        api.surgePatches(),
        Promise.all([api.surgeState('one', true), api.surgeState('two', true)]),
      ]);
      if (disposed) return;
      let ready = true;
      if (patchResult.status === 'fulfilled' && Array.isArray(patchResult.value)) setPatches(patchResult.value);
      else ready = false;
      if (stateResult.status === 'fulfilled') {
        const [one, two] = stateResult.value;
        if (Array.isArray(one.parameters) && Array.isArray(two.parameters)) {
          setSurgeStates({ one, two });
          ready = ready && one.connected && two.connected;
          if (ready) setStatus(`${one.parameters.length + two.parameters.length} live controls mapped across both Surge instances`);
        } else ready = false;
      } else ready = false;
      if (!ready) {
        setStatus('Waiting for both Surge XT OSC return channels…');
        retryTimer = window.setTimeout(connect, 2000);
      }
    };
    void connect();
    return () => {
      disposed = true;
      window.clearTimeout(retryTimer);
      Object.values(parameterTimers.current).forEach((timer) => window.clearTimeout(timer));
    };
  }, []);

  useEffect(() => {
    const timer = window.setTimeout(() => void api.updatePerformanceComponent('synth', { rollName, clips, layer, editInstance }).catch(() => undefined), 350);
    return () => window.clearTimeout(timer);
  }, [rollName, clips, layer, editInstance]);
  useEffect(() => {
    if (sceneGeneration.current === shared.sceneRevision) return;
    sceneGeneration.current = shared.sceneRevision;
    const value = shared.components.synth;
    if (value) {
      setRollName(String(value.rollName ?? 'Scene Synth Loop'));
      if (Array.isArray(value.clips)) setClips(value.clips as SynthClip[]);
      if (value.layer === 'dual' || value.layer === 'one' || value.layer === 'two') setLayer(value.layer);
      if (value.editInstance === 'one' || value.editInstance === 'two') setEditInstance(value.editInstance);
    }
    void refreshSurge();
  }, [shared.sceneRevision, shared.components]);

  const keys = useMemo<PianoKey[]>(() => Array.from({ length: 24 }, (_, index) => {
    const note = 48 + index;
    return { note, name: `${names[note % 12]}${Math.floor(note / 12) - 1}`, black: names[note % 12].includes('♯') };
  }), []);
  const whiteKeys = keys.filter((key) => !key.black);
  const rollNotes = useMemo(() => Array.from({ length: 12 }, (_, index) => 59 - index), []);
  const selectedState = surgeStates[editInstance];
  const quickParameters = useMemo(() => {
    const enabled = selectedState.parameters.filter((parameter) => parameter.name !== 'Disabled' && !parameter.address.endsWith('+'));
    const macros = enabled.filter((parameter) => parameter.group === 'Macros').sort((left, right) => Number(left.address.split('/').pop()) - Number(right.address.split('/').pop()));
    return [...macros, ...enabled.filter((parameter) => parameter.group !== 'Macros')].slice(0, 8);
  }, [selectedState.parameters]);
  const macroTargets = useMemo(() => selectedState.parameters.filter((parameter) => parameter.group !== 'Macros' && parameter.type === 'float' && parameter.name !== 'Disabled' && !parameter.address.endsWith('+')), [selectedState.parameters]);
  const selectedRouting = shared.synth[editInstance];
  const parameterGroups = useMemo(() => Array.from(new Set(selectedState.parameters.map((parameter) => parameter.group))), [selectedState.parameters]);
  const visibleParameters = useMemo(() => {
    const query = parameterSearch.trim().toLowerCase();
    return selectedState.parameters.filter((parameter) => (parameterGroup === 'All' || parameter.group === parameterGroup)
      && (!query || `${parameter.name} ${parameter.address}`.toLowerCase().includes(query)));
  }, [selectedState.parameters, parameterGroup, parameterSearch]);

  const noteOn = (key: PianoKey) => {
    if (activeNotes.has(key.note)) return;
    setActiveNotes((current) => new Set(current).add(key.note));
    if (recordArmed) setClips((current) => [...current, { id: nextId.current++, note: key.note, start: playStep, length: 1 }]);
    setStatus(`${key.name} · velocity 108 · ${layer === 'dual' ? 'dual layer' : layer === 'one' ? 'Surge 1' : 'Surge 2'}`);
    void api.synthNote(key.note, 108, layer).catch(() => setStatus('Surge XT note link unavailable'));
  };
  const noteOff = (key: PianoKey) => {
    if (sustain) return;
    setActiveNotes((current) => { const next = new Set(current); next.delete(key.note); return next; });
    void api.synthNote(key.note, 0, layer).catch(() => setStatus('Surge XT note link unavailable'));
  };
  const panic = () => { void api.synthPanic().catch(() => setStatus('Surge XT note link unavailable')); setActiveNotes(new Set()); setStatus('All notes off'); };

  const selectView = (instance: Instance, nextMode: Mode) => {
    if (activeNotes.size) panic();
    setEditInstance(instance); setLayer(instance); setMode(nextMode);
    setParameterGroup('All'); setParameterSearch('');
  };

  const loadPatch = (instance: Instance, patchId: string) => {
    const patch = patches.find((item) => item.id === patchId);
    setPatchLoading(instance); setStatus(`Loading ${patch?.name ?? 'patch'} into Surge ${instance === 'one' ? '1' : '2'}…`);
    void api.loadSurgePatch(instance, patchId).then((state) => {
      setSurgeStates((current) => ({ ...current, [instance]: state }));
      setStatus(`${patch?.name ?? 'Patch'} loaded on Surge ${instance === 'one' ? '1' : '2'} · ${state.parameters.length} controls ready${playing ? ' · roll still playing' : ''}`);
    }).catch(() => setStatus(`Could not load patch on Surge ${instance === 'one' ? '1' : '2'}`)).finally(() => setPatchLoading(null));
  };

  const updateParameter = (instance: Instance, parameter: api.SurgeParameter, value: number, immediate = false) => {
    const nextValue = parameter.type === 'float' ? Math.max(0, Math.min(1, value)) : Math.max(parameter.min, Math.min(parameter.max, Math.round(value)));
    setSurgeStates((current) => ({ ...current, [instance]: { ...current[instance], parameters: current[instance].parameters.map((item) => item.address === parameter.address ? { ...item, value: nextValue, display: '' } : item) } }));
    const key = `${instance}:${parameter.address}`;
    if (parameterTimers.current[key]) window.clearTimeout(parameterTimers.current[key]);
    const send = () => { delete parameterTimers.current[key]; void api.setSurgeParameter(instance, parameter.address, nextValue).catch(() => setStatus(`Could not change ${parameter.name}`)); };
    if (immediate) send(); else parameterTimers.current[key] = window.setTimeout(send, 35);
  };
  const assignMacro = (parameter: api.SurgeParameter, address: string) => {
    const macro = Number(parameter.address.split('/').pop());
    if (!Number.isFinite(macro)) return;
    void api.assignSurgeMacro(editInstance, macro, address).then(() => {
      setSurgeStates((current) => ({ ...current, [editInstance]: { ...current[editInstance], macroAssignments: [...current[editInstance].macroAssignments.filter((item) => item.macro !== macro), { macro, address, depth: .5 }] } }));
      setStatus(`Macro ${macro} now controls ${macroTargets.find((item) => item.address === address)?.name ?? address}`);
    }).catch(() => setStatus(`Could not assign Macro ${macro}`));
  };

  useEffect(() => {
    if (!playing) return;
    const milliseconds = 60_000 / Math.max(1, bpm) / 4;
    const fire = (step: number) => clips.filter((clip) => clip.start === step).forEach((clip) => {
      void api.synthNote(clip.note, 104, layer);
      window.setTimeout(() => void api.synthNote(clip.note, 0, layer), Math.max(30, clip.length * milliseconds * 0.92));
    });
    fire(playStep);
    const timer = window.setInterval(() => setPlayStep((current) => {
      const next = current + 1;
      if (next >= 16) { if (!looping) return 15; fire(0); return 0; }
      fire(next); return next;
    }), milliseconds);
    return () => window.clearInterval(timer);
  }, [playing, bpm, looping, layer, clips]);

  usePageTransport('synth', { playing, recording: recordArmed, looping }, (action) => {
    if (action === 'rewind') { setPlayStep(0); panic(); setStatus('Synth roll returned to beginning'); }
    else if (action === 'play') { if (playing) panic(); setStatus(playing ? 'Synth roll stopped' : `Synth roll playing through ${layer === 'dual' ? 'both instances' : layer === 'one' ? 'Surge 1' : 'Surge 2'}`); }
    else if (action === 'record') { setRecordArmed((value) => !value); setStatus(recordArmed ? 'Synth MIDI record disarmed' : 'Play notes to add them at the playhead'); }
    else setStatus(shared.looping ? 'Loop disabled for all instruments' : 'Loop enabled for all instruments');
  });

  const beginRollNote = (event: ReactPointerEvent<HTMLButtonElement>, note: number, start: number) => {
    if (clips.some((clip) => clip.note === note && start >= clip.start && start < clip.start + clip.length)) return;
    event.currentTarget.setPointerCapture?.(event.pointerId);
    const id = nextId.current++;
    setClips((current) => [...current, { id, note, start, length: 1 }]);
    const move = (clientX: number) => {
      const rect = rollRef.current?.getBoundingClientRect(); if (!rect) return;
      const end = Math.max(start + 1, Math.min(16, Math.ceil((clientX - rect.left) / rect.width * 16)));
      setClips((current) => current.map((clip) => clip.id === id ? { ...clip, length: end - start } : clip));
    };
    const onMove = (moveEvent: PointerEvent) => move(moveEvent.clientX);
    const onUp = () => { window.removeEventListener('pointermove', onMove); window.removeEventListener('pointerup', onUp); };
    window.addEventListener('pointermove', onMove); window.addEventListener('pointerup', onUp);
  };
  const resizeClip = (event: ReactPointerEvent<HTMLButtonElement>, clip: SynthClip) => {
    event.stopPropagation(); event.currentTarget.setPointerCapture?.(event.pointerId);
    const move = (clientX: number) => {
      const rect = rollRef.current?.getBoundingClientRect(); if (!rect) return;
      const end = Math.max(clip.start + 1, Math.min(16, Math.round((clientX - rect.left) / rect.width * 16)));
      setClips((current) => current.map((item) => item.id === clip.id ? { ...item, length: end - clip.start } : item));
    };
    const onMove = (moveEvent: PointerEvent) => move(moveEvent.clientX);
    const onUp = () => { window.removeEventListener('pointermove', onMove); window.removeEventListener('pointerup', onUp); };
    window.addEventListener('pointermove', onMove); window.addEventListener('pointerup', onUp);
  };
  const turnPot = (event: ReactPointerEvent<HTMLButtonElement>, parameter: api.SurgeParameter) => {
    if (event.type === 'pointerdown') { event.currentTarget.setPointerCapture?.(event.pointerId); potDrag.current = { address: parameter.address, y: event.clientY, value: parameter.value }; }
    const drag = potDrag.current; if (!drag || drag.address !== parameter.address) return;
    const span = parameter.type === 'float' ? 1 : Math.max(1, parameter.max - parameter.min);
    if (event.type === 'pointermove') updateParameter(editInstance, parameter, drag.value + (drag.y - event.clientY) / 100 * span);
    if (event.type === 'pointerup' || event.type === 'pointercancel') { updateParameter(editInstance, parameter, parameter.value, true); potDrag.current = null; }
  };

  return <div className="page-layout synth-page"><div className={`page-content synth-content synth-mode-${mode}`}>
    <section className="synth-heading"><div className="title-stack"><span className="section-kicker">SURGE {editInstance === 'one' ? '1' : '2'} · {selectedState.connected ? 'CONNECTED' : 'WAITING FOR AUDIO'}</span><h1>{mode === 'roll' ? rollName : mode === 'parameters' ? 'Control surface' : 'Keyboard'}</h1></div>{mode === 'parameters' ? <div className="instance-selector"><button className={!allParameters ? 'active' : ''} onClick={() => setAllParameters(false)}>Macros</button><button className={allParameters ? 'active' : ''} onClick={() => setAllParameters(true)}>All parameters</button></div> : <span className="synth-layer-label">Notes → {layer === 'dual' ? 'Both instances' : `Surge ${layer === 'one' ? '1' : '2'}`}</span>}</section>
    <section className="surge-patch-rack"><PatchPicker key={editInstance} instance={editInstance} patches={patches} state={selectedState} loading={patchLoading === editInstance} onLoad={(id) => loadPatch(editInstance, id)} /></section>
    {mode === 'parameters' && !allParameters ? <section className="synth-panel surge-quick-panel"><div className="patch-summary"><span className="patch-icon"><Waves size={28} /></span><div><span>Editing Surge {editInstance === 'one' ? '1' : '2'}</span><strong>{patches.find((patch) => patch.id === selectedState.patch)?.name ?? (selectedState.connected ? 'Current patch' : 'Not connected')}</strong><small>Drag a macro pot, or choose any modulatable destination beneath it.</small></div></div><div className="macro-grid">{quickParameters.map((parameter) => { const normal = parameter.type === 'float' ? parameter.value : (parameter.value - parameter.min) / Math.max(1, parameter.max - parameter.min); const macro = Number(parameter.address.split('/').pop()); const assignment = selectedState.macroAssignments.find((item) => item.macro === macro); return <div className="macro-control" key={parameter.address}><span title={parameter.address}>{parameter.name}</span><button aria-label={parameter.name} className="macro-dial" style={{ '--macro-value': `${normal * 270}deg` } as React.CSSProperties} onPointerDown={(event) => turnPot(event, parameter)} onPointerMove={(event) => turnPot(event, parameter)} onPointerUp={(event) => turnPot(event, parameter)} onPointerCancel={(event) => turnPot(event, parameter)}><i /><strong>{parameter.display || (parameter.type === 'float' ? `${Math.round(parameter.value * 100)}%` : parameter.value)}</strong></button><select aria-label={`Assign ${parameter.name}`} value={assignment?.address ?? ''} onChange={(event) => assignMacro(parameter, event.target.value)}><option value="" disabled>Assign target</option>{macroTargets.map((target) => <option key={target.address} value={target.address}>{target.group} · {target.name}</option>)}</select></div>; })}{!quickParameters.length && <div className="surge-empty-controls">Start both Surge XT instances to map the live pots.</div>}</div></section> : mode === 'keyboard' ? <section className="piano" aria-label="On-screen piano keyboard"><div className="white-keys">{whiteKeys.map((key) => <button key={key.note} className={`white-key ${activeNotes.has(key.note) ? 'active' : ''}`} aria-label={`Note ${key.name}`} onPointerDown={(event) => { event.currentTarget.setPointerCapture?.(event.pointerId); noteOn(key); }} onPointerUp={() => noteOff(key)} onPointerCancel={() => noteOff(key)}><span>{key.name}</span></button>)}</div><div className="black-keys">{keys.filter((key) => key.black).map((key) => { const previousWhites = keys.filter((candidate) => !candidate.black && candidate.note < key.note).length; return <button key={key.note} className={`black-key ${activeNotes.has(key.note) ? 'active' : ''}`} style={{ left: `calc(${previousWhites / whiteKeys.length * 100}% - 2.2%)` }} aria-label={`Note ${key.name}`} onPointerDown={(event) => { event.currentTarget.setPointerCapture?.(event.pointerId); noteOn(key); }} onPointerUp={() => noteOff(key)} onPointerCancel={() => noteOff(key)} />; })}</div></section> : mode === 'parameters' ? <section className="surge-parameter-browser"><div className="surge-parameter-toolbar"><label><span>Section</span><select aria-label="Surge parameter section" value={parameterGroup} onChange={(event) => setParameterGroup(event.target.value)}><option>All</option>{parameterGroups.map((group) => <option key={group}>{group}</option>)}</select></label><label className="surge-parameter-search"><span>Find control</span><input aria-label="Find Surge parameter" value={parameterSearch} onChange={(event) => setParameterSearch(event.target.value)} placeholder="cutoff, envelope, fx…" /></label><strong>{visibleParameters.length} / {selectedState.parameters.length}</strong><button aria-label="Refresh Surge parameters" onClick={() => void refreshSurge(true)}><RefreshCw size={18} /> Refresh</button></div><div className="surge-parameter-grid">{visibleParameters.map((parameter) => parameter.type === 'bool' ? <button key={parameter.address} className={`surge-switch ${parameter.value ? 'active' : ''}`} title={parameter.address} onClick={() => updateParameter(editInstance, parameter, parameter.value ? 0 : 1, true)}><span>{parameter.group}</span><strong>{parameter.name}</strong><small>{parameter.value ? 'On' : 'Off'}</small></button> : <label className="surge-parameter-control" key={parameter.address} title={parameter.address}><span>{parameter.group}</span><strong>{parameter.name}</strong><input type="range" min={parameter.type === 'float' ? 0 : parameter.min} max={parameter.type === 'float' ? 1 : parameter.max} step={parameter.type === 'float' ? 0.001 : 1} value={parameter.value} onChange={(event) => updateParameter(editInstance, parameter, Number(event.target.value))} onPointerUp={() => updateParameter(editInstance, parameter, parameter.value, true)} /><small>{parameter.display || (parameter.type === 'float' ? `${Math.round(parameter.value * 1000) / 10}%` : parameter.value)}</small></label>)}</div></section> :
      <section className="synth-roll"><div className="roll-note-labels">{rollNotes.map((note) => <span key={note}>{names[note % 12]}{Math.floor(note / 12) - 1}</span>)}</div><div className="synth-roll-grid" ref={rollRef}>{rollNotes.flatMap((note) => Array.from({ length: 16 }, (_, step) => <button key={`${note}-${step}`} aria-label={`${names[note % 12]}${Math.floor(note / 12) - 1} step ${step + 1}`} className={step % 4 === 0 ? 'beat' : ''} onPointerDown={(event) => beginRollNote(event, note, step)} />))}{clips.filter((clip) => rollNotes.includes(clip.note)).map((clip) => <div key={clip.id} role="button" tabIndex={0} aria-label={`Delete ${names[clip.note % 12]} note`} className="synth-note-clip" style={{ left: `${clip.start / 16 * 100}%`, width: `${clip.length / 16 * 100}%`, top: `${rollNotes.indexOf(clip.note) / 12 * 100}%`, height: `${100 / 12}%` }} onClick={() => setClips((current) => current.filter((item) => item.id !== clip.id))} onKeyDown={(event) => { if (event.key === 'Enter' || event.key === 'Delete') setClips((current) => current.filter((item) => item.id !== clip.id)); }}><span>{names[clip.note % 12]}</span><button aria-label={`Resize ${names[clip.note % 12]} note`} onClick={(event) => event.stopPropagation()} onPointerDown={(event) => resizeClip(event, clip)} /></div>)}<div className="synth-roll-playhead" style={{ left: `${playStep / 16 * 100}%` }} /></div></section>}
  </div><PageActions active={active}><ControlButton icon={<Grid3X3 size={24} />} active={mode === 'roll'} onClick={() => setMode(mode === 'roll' ? 'keyboard' : 'roll')}>Piano roll</ControlButton><ControlButton icon={<Save size={22} />} compact onClick={() => void api.saveSynthPattern(rollName, bpm, clips).then(() => setStatus(`${rollName}.mid saved to Synth MIDI`)).catch(() => setStatus('Could not save synth MIDI'))}>Save roll</ControlButton><ControlButton active={sustain} onClick={() => { setSustain(!sustain); if (sustain) panic(); }}>Sustain</ControlButton><ControlButton icon={<CircleOff size={24} />} danger onClick={panic}>Panic</ControlButton></PageActions>
  <BottomBar page="synth" status={<><span className="status-dot synth" /> {status}</>}>{(['one', 'two'] as const).flatMap((instance) => [<ControlButton key={`${instance}-keyboard`} icon={<Keyboard size={26} />} active={editInstance === instance && mode === 'keyboard'} onClick={() => selectView(instance, 'keyboard')}>Surge {instance === 'one' ? '1' : '2'} Keyboard</ControlButton>, <ControlButton key={`${instance}-controls`} icon={<SlidersHorizontal size={26} />} active={editInstance === instance && mode === 'parameters'} onClick={() => selectView(instance, 'parameters')}>Surge {instance === 'one' ? '1' : '2'} Controls</ControlButton>])}<ControlButton icon={<Waves size={26} />} onClick={() => setRoutingOpen(true)}>MIDI & tempo</ControlButton></BottomBar>{routingOpen ? <div className="dialog-backdrop"><section className="sequencer-dialog synth-routing-dialog" data-osk-persistent="true" data-osk-keep-controls="true" role="dialog" aria-modal="true" aria-label="Synth MIDI and tempo"><button data-osk-dismiss="true" className="dialog-close" aria-label="Close synth settings" onClick={() => setRoutingOpen(false)}><X /></button><h2>Surge {editInstance === 'one' ? '1' : '2'} · MIDI & tempo</h2><div className="dialog-field"><span>Keyboard & roll target</span><SwipeSelect label="Synth note target" value={layer} options={[{value: "one", label: "Surge 1"}, {value: "two", label: "Surge 2"}, {value: "dual", label: "Both instances"}]} onChange={(value) => { panic(); setLayer(value as Instance | "dual"); }} /></div><div className="routing-controls"><ControlButton icon={<Minus size={22} />} compact onClick={() => void api.configureSynthRouting(editInstance, { transpose: Math.max(-48, selectedRouting.transpose - 12) })}>Surge {editInstance === 'one' ? '1' : '2'} octave</ControlButton><div className="octave-readout">{selectedRouting.transpose >= 0 ? '+' : ''}{selectedRouting.transpose / 12} oct</div><ControlButton icon={<Plus size={22} />} compact onClick={() => void api.configureSynthRouting(editInstance, { transpose: Math.min(48, selectedRouting.transpose + 12) })}>Surge {editInstance === 'one' ? '1' : '2'} octave</ControlButton><div className="synth-midi-channel"><span>MIDI Surge {editInstance === "one" ? "1" : "2"}</span><SwipeSelect label={`Surge ${editInstance === "one" ? "1" : "2"} MIDI channel`} value={String(selectedRouting.midiChannel)} options={[{ value: "0", label: "Omni" }, ...Array.from({ length: 16 }, (_, index) => ({ value: String(index + 1), label: `Ch ${index + 1}` }))]} onChange={(value) => void api.configureSynthRouting(editInstance, { midiChannel: Number(value) })} /></div><TouchStepper label="Groovebox tempo" value={bpm} suffix="BPM" onChange={(value) => setTempo(Math.max(20, value))} /><input className="synth-roll-name" aria-label="Synth roll name" value={rollName} onChange={(event) => setRollName(event.target.value)} /></div><div className="dialog-actions"><button data-osk-dismiss="true" className="primary" onClick={() => setRoutingOpen(false)}>Done</button></div></section></div> : null}</div>;
}
