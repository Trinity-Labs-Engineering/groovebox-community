export type Page = 'sequencer' | 'pads' | 'arranger' | 'recorder' | 'synth' | 'manager';
export type TransportAction = 'rewind' | 'play' | 'record' | 'loop';
export interface TransportState { playing: boolean; recording: boolean; looping: boolean }

export type LibraryKind = 'midi' | 'synth-midi' | 'audio' | 'patch';
export type ManagerKind = LibraryKind | 'kit' | 'song' | 'scene';

export interface LibraryItem {
  id: string;
  name: string;
  extension: string;
  size: number;
  modified: number;
}

export interface PatternStep {
  lane: number;
  step: number;
  velocity: number;
}
export interface LoadedPattern { bpm: number; bars: number; timeSignature: TimeSignature; steps: PatternStep[] }
export interface UploadedMidi extends LibraryItem { pattern?: LoadedPattern }
export type WaveformEnvelopePoint = [number, number];
export interface RecorderPreview { track: number; occupied: boolean; left: WaveformEnvelopePoint[]; right: WaveformEnvelopePoint[] }
export interface RecorderTrackTelemetry {
  id: string;
  index: number;
  frames: number;
  duration_seconds: number;
  selected: boolean;
  has_audio: boolean;
  playing: boolean;
  recording: boolean;
  overdubbing: boolean;
  looping: boolean;
  playhead_frame: number;
  playhead_ratio: number;
  trim_start: number;
  trim_end: number;
  trim_start_ratio: number;
  trim_end_ratio: number;
  waveform_left: WaveformEnvelopePoint[];
  waveform_right: WaveformEnvelopePoint[];
}
export interface RecorderState {
  ready: boolean;
  version: number;
  sample_rate: number;
  updated_at_ms: number;
  transport: {
    playing: boolean;
    recording: boolean;
    loop_enabled: boolean;
    session_frames: number;
    session_seconds: number;
    selected_track_id: string;
    selected_track_index: number;
  };
  waveform: { track: number; samples_per_point: number; point_count: number };
  tracks: RecorderTrackTelemetry[];
}

export interface JackDevice {
  id: string;
  name: string;
  ports: [string, string];
  selected: boolean;
}

export interface JackStatus {
  running: boolean;
  bridgeReady: boolean;
  inputs: JackDevice[];
  outputs: JackDevice[];
  inputPorts: string[];
  outputPorts: string[];
  clients: Record<string, boolean>;
  applied?: boolean;
  detail?: string;
  error?: string;
}

export interface MidiMapEntry {
  type: string;
  messageType: 'pc' | 'cc';
  address: string;
  program: number | null;
  controller: number | null;
  value: number | null;
  label: string;
  action: string;
  targetId?: string;
  targetType?: string;
}

export interface MidiStatus {
  channel: number;
  path: string;
  updated: boolean;
  entryCount: number;
  entries: MidiMapEntry[];
  hardwareInput?: {
    enabled: boolean;
    running: boolean;
    mode: 'notes-only';
    port: string;
    notesReceived: number;
    detail: string;
  };
}

export interface MixerChannel {
  id: 'output-1' | 'output-2' | 'input-1' | 'input-2';
  name: string;
  direction: 'input' | 'output';
  alsa_control: string;
  level: number;
  rawValue: number;
  rawMin: number;
  rawMax: number;
  requestedLevel?: number;
}

export interface MixerStatus { card: string; channels: MixerChannel[] }

export interface KitSample { slot: number; label: string; path: string; note: number }
export interface Kit { id: string; type: 'Kit'; name: string; midiIndex: number; createdAt: string; updatedAt: string; samples: KitSample[] }
export interface SongTrack { slot: number; label: string; path: string }
export interface TimeSignature { numerator: number; denominator: number }
export interface Song { id: string; type: 'Song'; name: string; tag: string; bpm: number; bars: number; midiIndex: number; createdAt: string; updatedAt: string; timeSignature: TimeSignature; tracks: SongTrack[] }
export interface Scene { id: string; type: 'Scene'; name: string; midiIndex: number; createdAt: string; updatedAt: string; snapshot: PerformanceState }
export interface SynthRouting { midiChannel: number; transpose: number; noteLow: number; noteHigh: number }
export interface PerformanceState {
  bpm: number; playing: boolean; looping: boolean; position: number; generation: number; sceneRevision: number;
  bypassed: Record<'sequencer' | 'recorder' | 'synth', boolean>;
  synth: Record<'one' | 'two', SynthRouting>;
  components: Record<string, Record<string, unknown>>;
}
