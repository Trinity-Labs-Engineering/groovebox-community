import type { JackStatus, Kit, KitSample, LibraryItem, LibraryKind, MidiStatus, MixerChannel, MixerStatus, PatternStep, PerformanceState, RecorderPreview, RecorderState, Scene, Song, SongTrack, SynthRouting, TimeSignature, UploadedMidi } from '../types';

const API_BASE = import.meta.env.VITE_GROOVEBOX_API_URL ?? 'http://127.0.0.1:8765';

interface Envelope<T> {
  ok: boolean;
  result?: T;
  error?: string;
}

export interface SurgePatch {
  id: string;
  name: string;
  category: string;
  collection: string;
}

export interface SurgeParameter {
  address: string;
  name: string;
  group: string;
  type: 'float' | 'int' | 'bool' | string;
  min: number;
  max: number;
  value: number;
  display: string;
  extensions: string[];
}

export interface SurgeState {
  instance: 'one' | 'two';
  connected: boolean;
  patch: string;
  patchPath: string;
  parameters: SurgeParameter[];
  accepted?: boolean;
  macroAssignments: Array<{ macro: number; address: string; depth: number }>;
}

async function request<T>(path: string, init?: RequestInit): Promise<T> {
  const response = await fetch(`${API_BASE}${path}`, init);
  const payload = (await response.json()) as Envelope<T>;
  if (!response.ok || !payload.ok || payload.result === undefined) {
    throw new Error(payload.error || `Groovebox API returned ${response.status}`);
  }
  return payload.result;
}

export async function health(): Promise<boolean> {
  const response = await fetch(`${API_BASE}/api/health`);
  if (!response.ok) return false;
  const payload = (await response.json()) as { ok?: boolean };
  return payload.ok === true;
}

export function rpc(target: 'recorder' | 'sequencer', command: string, args: Array<string | number> = []) {
  return request<{ accepted: boolean }>('/api/rpc', {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({ target, command, args }),
  });
}

export function savePattern(name: string, bpm: number, bars: number, steps: PatternStep[], timeSignature: TimeSignature = { numerator: 4, denominator: 4 }) {
  return request<{ id: string; bpm: number; bars: number; stepCount: number }>('/api/sequencer/pattern', {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({ name, bpm, bars, steps, timeSignature }),
  });
}

async function upload(path: string, file: File) {
  return request<LibraryItem>(path, {
    method: 'POST',
    headers: { 'Content-Type': 'application/octet-stream', 'X-Filename': file.name },
    body: file,
  });
}

export function uploadSample(lane: number, file: File) {
  return upload(`/api/upload?kind=sample&lane=${lane}`, file);
}

export function uploadMidi(file: File) {
  return request<UploadedMidi>('/api/upload?kind=midi', { method: 'POST', headers: { 'Content-Type': 'application/octet-stream', 'X-Filename': file.name }, body: file });
}

export function uploadLibrary(kind: LibraryKind, file: File) {
  return upload(`/api/upload?kind=${kind}`, file);
}

export function exportRecording(track: number, name: string, format: 'wav' | 'mp3') {
  return request<{ accepted: boolean; id: string }>('/api/recorder/export', {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({ track, name, format }),
  });
}
export function recorderPreview(track: number) {
  return request<RecorderPreview>('/api/recorder/preview', { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify({ track }) });
}

export function recorderState() {
  return request<RecorderState>('/api/recorder/state');
}

export function listLibrary(kind: LibraryKind) {
  return fetch(`${API_BASE}/api/library?kind=${kind}`)
    .then(async (response) => {
      const payload = (await response.json()) as { ok: boolean; items?: LibraryItem[]; error?: string };
      if (!response.ok || !payload.ok) throw new Error(payload.error || 'Could not load library');
      return payload.items ?? [];
    });
}

export function libraryAction(
  kind: LibraryKind,
  action: 'rename' | 'duplicate' | 'delete' | 'play',
  id: string,
  options: { name?: string; track?: number } = {},
) {
  return request<Record<string, unknown>>('/api/library/action', {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({ kind, action, id, ...options }),
  });
}

export function jackStatus() {
  return request<JackStatus>('/api/jack');
}

export function configureJack(inputId: string, outputId: string) {
  return request<JackStatus>('/api/jack/config', {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({ inputId, outputId }),
  });
}

export function midiStatus() { return request<MidiStatus>('/api/midi'); }
export function mixerStatus() { return request<MixerStatus>('/api/mixer'); }
export function setMixerLevel(channelId: MixerChannel['id'], level: number) {
  return request<MixerChannel>('/api/mixer/level', { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify({ channelId, level }) });
}
export function configureMidi(channel: number) {
  return request<MidiStatus>('/api/midi/config', { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify({ channel }) });
}
export function synthNote(note: number, velocity: number, target: 'dual' | 'one' | 'two') {
  return request<{ accepted: boolean }>('/api/synth/note', { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify({ note, velocity, target }) });
}
export function synthPanic() { return request<{ accepted: boolean }>('/api/synth/panic', { method: 'POST' }); }
export function surgePatches() { return request<SurgePatch[]>('/api/synth/patches'); }
export function surgeState(instance: 'one' | 'two', refresh = false) {
  return request<SurgeState>(`/api/synth/state?instance=${instance}&refresh=${refresh ? 1 : 0}`);
}
export function loadSurgePatch(instance: 'one' | 'two', patchId: string) {
  return request<SurgeState>('/api/synth/patch', {
    method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify({ instance, patchId }),
  });
}
export function setSurgeParameter(instance: 'one' | 'two', address: string, value: number) {
  return request<{ accepted: boolean; address: string; value: number }>('/api/synth/parameter', {
    method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify({ instance, address, value }),
  });
}
export function assignSurgeMacro(instance: 'one' | 'two', macro: number, address: string, depth = .5) {
  return request<{ accepted: boolean }>('/api/synth/macro', { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify({ instance, macro, address, depth }) });
}
export function saveSynthPattern(name: string, bpm: number, notes: Array<{ note: number; start: number; length: number }>) {
  return request<LibraryItem & { bpm: number; noteCount: number }>('/api/synth/pattern', { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify({ name, bpm, notes }) });
}
export function listObjects(kind: 'kit'): Promise<Kit[]>;
export function listObjects(kind: 'song'): Promise<Song[]>;
export function listObjects(kind: 'scene'): Promise<Scene[]>;
export function listObjects(kind: 'kit' | 'song' | 'scene') { return request<Array<Kit | Song | Scene>>(`/api/objects?kind=${kind}`); }
export function saveKit(name: string, samples: Array<Omit<KitSample, 'slot'>>) {
  return request<Kit>('/api/kits', { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify({ name, samples }) });
}
export function saveSong(name: string, tag: string, bpm: number, bars: number, timeSignature: TimeSignature, tracks: Array<Omit<SongTrack, 'slot'> & { occupied: boolean }>) {
  return request<Song>('/api/songs', { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify({ name, tag, bpm, bars, timeSignature, tracks }) });
}
export function saveScene(name: string) { return request<Scene>('/api/scenes', { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify({ name }) }); }
export function objectAction(kind: 'kit' | 'song' | 'scene', action: 'load' | 'rename' | 'duplicate' | 'delete', id: string, name = '') {
  return request<Kit | Song | Scene | { deleted: string }>('/api/objects/action', { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify({ kind, action, id, name }) });
}
export function performanceState() { return request<PerformanceState>('/api/performance'); }
export function setPerformanceTempo(bpm: number) { return request<PerformanceState>('/api/performance/tempo', { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify({ bpm }) }); }
export function performanceTransport(action: 'play' | 'rewind' | 'loop', value?: boolean) { return request<PerformanceState>('/api/performance/transport', { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify({ action, value }) }); }
export function togglePerformanceBypass(page: 'sequencer' | 'recorder' | 'synth') { return request<PerformanceState>('/api/performance/bypass', { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify({ page }) }); }
export function configureSynthRouting(instance: 'one' | 'two', value: Partial<SynthRouting>) { return request<PerformanceState>('/api/performance/synth', { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify({ instance, ...value }) }); }
export function updatePerformanceComponent(page: 'sequencer' | 'recorder' | 'synth', value: Record<string, unknown>) { return request<PerformanceState>('/api/performance/component', { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify({ page, value }) }); }
export function exitGroovebox() { return request<{ accepted: boolean; detail: string }>('/api/system/exit', { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: '{}' }); }
