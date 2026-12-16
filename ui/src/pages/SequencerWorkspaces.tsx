import { useEffect, useRef, useState } from 'react';
import { ArrowLeft, ArrowRight, Copy, Minus, Plus, Trash2 } from 'lucide-react';
import { BottomBar } from '../components/BottomBar';
import { PageActions } from '../components/PageActions';
import { ControlButton } from '../components/ControlButton';
import * as api from '../lib/api';
import type { Kit, LibraryItem } from '../types';

const sounds = ['Kick', 'Snare', 'Closed hat', 'Open hat', 'Low tom', 'High tom', 'Clap', 'Percussion'];
const colours = ['#4ed7e8', '#9b83f2', '#cfaa59', '#8bc79a', '#70a5ff', '#f38fcb', '#ef875d', '#acd85f'];

type PadLane = { label: string; sample: string; path: string; note: number; muted: boolean };
const emptyLanes = () => sounds.map((label, lane) => ({ label, sample: '', path: '', note: 36 + lane, muted: false }));

export function Pads({ active }: { active: boolean }) {
  const [kits, setKits] = useState<Kit[]>([]);
  const [kitId, setKitId] = useState('');
  const [lanes, setLanes] = useState<PadLane[]>(emptyLanes);
  const [held, setHeld] = useState<Set<number>>(new Set());
  const [showAll, setShowAll] = useState(false);
  const [status, setStatus] = useState('Tap a pad');
  const [busy, setBusy] = useState(false);
  const pointers = useRef(new Map<number, number>());
  const fileInput = useRef<HTMLInputElement>(null);
  const uploadLane = useRef(0);
  useEffect(() => {
    if (!active) { pointers.current.clear(); setHeld(new Set()); return; }
    let cancelled = false;
    void api.listObjects('kit').then((items) => { if (!cancelled) setKits(items); }).catch(() => setStatus('Could not load kits'));
    void api.performanceState().then((state) => {
      if (cancelled) return;
      const seq = state.components.sequencer;
      if (seq && Array.isArray(seq.lanes)) {
        setLanes(emptyLanes().map ( (lane, i) => ({ ...lane, ...(seq.lanes as Partial<PadLane>[])[i] })));
        setKitId(String(seq.kitId ?? ''));
      }
    }).catch(() => undefined);
    return () => { cancelled = true; };
  }, [active]);
  const sync = (next: PadLane[], id: string) => {
    setLanes(next); setKitId(id);
    window.dispatchEvent(new CustomEvent('groovebox-pad-lanes', { detail: { lanes: next, kitId: id } }));
  };
  const selectKit = async (id: string) => {
    if (!id) return;
    setBusy(true);
    try {
      const kit = await api.objectAction('kit', 'load', id) as Kit;
      const next = emptyLanes().map((lane, i) => {
        const sample = kit.samples.find((item) => item.slot === i);
        return sample ? { ...lane, ...sample, sample: sample.path.split('/').pop() ?? '' } : lane;
      });
      sync(next, kit.id); setStatus(`${kit.name} loaded`);
    } catch (error) { setStatus(error instanceof Error ? error.message : 'Could not load kit'); }
    finally { setBusy(false); }
  };
  const hit = (lane: number) => {
    setStatus(lanes[lane].label);
    void api.rpc('sequencer', 'note_on', [lanes[lane].note, 127]).catch((error) => setStatus(error instanceof Error ? error.message : 'Could not play sample'));
  };
  const chooseSample = (lane: number) => { uploadLane.current = lane; fileInput.current?.click(); };
  const release = (pointerId: number) => { pointers.current.delete(pointerId); setHeld(new Set(pointers.current.values())); };
  const occupied = lanes.map((lane, i) => lane.path ? i : -1).filter((i) => i >= 0);
  const visible = showAll || occupied.length > 4 ? lanes.map((_, i) => i) : [...occupied, ...lanes.map((_, i) => i).filter((i) => !occupied.includes(i))].slice(0, 4).sort((a, b) => a - b);
  return <div className="page-layout pads-page">
    <div className="page-content workspace-content">
      <div className="workspace-intro"><div><span className="section-kicker">SEQUENCER · PADS</span><h1>Play the kit</h1></div><button className="workspace-footer-button" onClick={() => setShowAll(!showAll)}>{showAll ? 'Auto layout' : 'Show all pads'}</button></div>
      <div className={`performance-pads ${visible.length === 4 ? 'single-row' : ''}`} aria-label="Kit pads">
        {visible.map((lane) => {
          const sound = lanes[lane];
          return <button key={lane} className={`performance-pad ${sound.path ? '' : 'empty'} ${held.has(lane) ? 'held' : ''}`} style={{ '--pad-colour': colours[lane] } as React.CSSProperties}
            aria-label={sound.path ? `Play ${sound.label}` : `Choose sample for ${sound.label}`} aria-pressed={sound.path ? held.has(lane) : undefined} disabled={busy}
            onClick={() => { if (!sound.path) chooseSample(lane); }}
            onPointerDown={(event) => {
              if (!sound.path || event.button !== 0) return;
              event.preventDefault(); event.currentTarget.setPointerCapture?.(event.pointerId);
              pointers.current.set(event.pointerId, lane); setHeld(new Set(pointers.current.values())); hit(lane);
            }}
            onPointerUp={(event) => release(event.pointerId)} onPointerCancel={(event) => release(event.pointerId)} onLostPointerCapture={(event) => release(event.pointerId)}
            onKeyDown={(event) => { if (sound.path && (event.key === ' ' || event.key === 'Enter') && !event.repeat) { event.preventDefault(); setHeld((current) => new Set([...current, lane])); hit(lane); } }}
            onKeyUp={(event) => { if (event.key === ' ' || event.key === 'Enter') setHeld((current) => new Set([...current].filter((value) => value !== lane))); }}
            onBlur={() => setHeld((current) => new Set([...current].filter((value) => value !== lane)))}>
            <span className="pad-index">{lane + 1}</span><strong>{sound.label}</strong><small>{sound.path ? `MIDI ${sound.note}` : 'Choose sample'}</small>
          </button>;
        })}
      </div>
      <input ref={fileInput} className="visually-hidden" aria-label="Choose pad sample" type="file" accept={'audio/*,.wav,.flac,.aif,.aiff'} onChange={(event) => {
        const file = event.target.files?.[0]; event.target.value = '';
        if (!file) return;
        const lane = uploadLane.current; setBusy(true); setStatus(`Loading ${file.name}…`);
        void api.uploadSample(lane, file).then((uploaded) => {
          const next = lanes.map((item, i) => i === lane ? { ...item, sample: file.name, path: uploaded.id } : item);
          sync(next, kitId); setStatus(`${file.name} loaded`);
        }).catch((error) => setStatus(error instanceof Error ? error.message : 'Could not load sample')).finally(() => setBusy(false));
      }} />
    </div>
    <PageActions active={active}><span className="action-empty" /></PageActions>
    <BottomBar page="pads" status={status}>
      <label className="workspace-kit-select"><span>Kit</span><select aria-label="Pad kit" value={kitId} disabled={busy} onChange={(event) => void selectKit(event.target.value)}><option value="">Current kit</option>{kits.map((item) => <option key={item.id} value={item.id}>{item.name}</option>)}</select></label>
      <div className="workspace-readout"><strong>{status}</strong><small>{held.size ? `${held.size} held` : 'Ready'}</small></div>
      <div className="workspace-readout"><strong>{occupied.length} samples</strong><small>Tap an empty pad to add a sample</small></div>
    </BottomBar>
  </div>;
}

type Clip = { id: number; beat: string; name: string; repeats: number };
export function Arranger({ active }: { active: boolean }) {
  const [beats, setBeats] = useState<LibraryItem[]>([]);
  const [loadState, setLoadState] = useState('');
  const [clips, setClips] = useState<Clip[]>([]);
  const [selected, setSelected] = useState<number | null>(null);
  const nextId = useRef(1);
  useEffect(() => {
    if (!active) return;
    let cancelled = false;
    setLoadState('Loading saved beats…');
    void api.listLibrary('midi').then((items) => { if (!cancelled) { setBeats(items); setLoadState(items.length ? '' : 'No saved beats yet. Save MIDI in Sequencer to add it here.'); } })
      .catch(() => { if (!cancelled) setLoadState('Saved beats could not be loaded.'); });
    return () => { cancelled = true; };
  }, [active]);
  const chosen = clips.find((clip) => clip.id === selected);
  const index = clips.findIndex((clip) => clip.id === selected);
  const move = (direction: number) => setClips((current) => {
    const from = current.findIndex((clip) => clip.id === selected), to = from + direction;
    if (from < 0 || to < 0 || to >= current.length) return current;
    const updated = [...current]; [updated[from], updated[to]] = [updated[to], updated[from]]; return updated;
  });
  return <div className="page-layout arranger-page">
    <div className="page-content workspace-content">
      <div className="workspace-intro"><div><span className="section-kicker">SEQUENCER · ARRANGER</span><h1>Build a sequence</h1></div><span className="preview-badge">Unsaved draft</span></div>
      <div className="arranger-layout">
        <section className="beat-browser" aria-label="Saved beats"><h2>Saved beats</h2><p>Tap a beat to append it.</p>{loadState ? <p role="status">{loadState}</p> : null}
          {beats.map((beat) => <button key={beat.id} onClick={() => { const id = nextId.current++; setClips((current) => [...current, { id, beat: beat.id, name: beat.name, repeats: 1 }]); setSelected(id); }}><span>{beat.name}</span><Plus size={22} /></button>)}
        </section>
        <section className="arrangement" aria-label="Sequence draft"><h2>Sequence <small>{clips.length} sections</small></h2>
          {clips.length ? <ol className="arrangement-clips">{clips.map((clip, position) => <li key={clip.id}><button aria-label={`Section ${position + 1}: ${clip.name}`} aria-pressed={selected === clip.id} onClick={() => setSelected(clip.id)}><span>{String(position + 1).padStart(2, '0')}</span><strong>{clip.name}</strong><small>×{clip.repeats}</small></button></li>)}</ol> : <div className="arrangement-empty"><Plus size={36} /><strong>Your sequence starts here</strong><p>Add saved beats, then reorder and repeat them.</p></div>}
        </section>
      </div>
    </div>
    <PageActions active={active}><ControlButton icon={<Copy size={21} />} className="arranger-action" compact disabled={!chosen} onClick={() => { if (chosen) { const id = nextId.current++; setClips((current) => [...current.slice(0, index + 1), { ...chosen, id }, ...current.slice(index + 1)]); setSelected(id); } }}>Duplicate</ControlButton><ControlButton icon={<Trash2 size={21} />} className="arranger-action" compact disabled={!chosen} onClick={() => { setClips((current) => current.filter((clip) => clip.id !== selected)); setSelected(null); }}>Remove</ControlButton></PageActions>
    <BottomBar page="arranger" status="Arrange a draft here. Saving and sequence playback will be added later.">
      <div className="workspace-readout"><strong>{chosen?.name ?? 'Select a section'}</strong><small>{clips.length} sections · {clips.reduce((total, clip) => total + clip.repeats, 0)} plays</small></div>
      <div className="workspace-repeat"><button aria-label="Decrease section repeats" disabled={!chosen || chosen.repeats <= 1} onClick={() => setClips((current) => current.map((clip) => clip.id === selected ? { ...clip, repeats: clip.repeats - 1 } : clip))}><Minus /></button><span>{chosen?.repeats ?? '–'}<small>Repeats</small></span><button aria-label="Increase section repeats" disabled={!chosen || chosen.repeats >= 64} onClick={() => setClips((current) => current.map((clip) => clip.id === selected ? { ...clip, repeats: clip.repeats + 1 } : clip))}><Plus /></button></div>
      <button className="workspace-footer-button" aria-label="Move section earlier" disabled={index <= 0} onClick={() => move(-1)}><ArrowLeft /> Earlier</button>
      <button className="workspace-footer-button" aria-label="Move section later" disabled={index < 0 || index >= clips.length - 1} onClick={() => move(1)}>Later <ArrowRight /></button>
    </BottomBar>
  </div>;
}
