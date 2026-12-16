import { cleanup, fireEvent, render, screen, waitFor, within } from '@testing-library/react';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import App from './App';

let mockBeats: Array<{ id: string; name: string; extension: string; size: number; modified: number }> = [];
let mockSequencer: Record<string, unknown> | undefined;
let mockPlaying = false;
let mockTempo = 120;
let mockRecorderHasAudio = false;
let mockRecorderCapturing = false;
let mockRecorderSelected = 0;

const fetchMock = vi.fn(async (input: RequestInfo | URL, _init?: RequestInit) => {
  const url = String(input);
  if (url.includes('/api/health')) return { ok: true, status: 200, json: async () => ({ ok: true }) } as Response;
  if (url.includes('/api/system/exit')) return { ok: true, status: 200, json: async () => ({ ok: true, result: { accepted: true, detail: 'Returning to Launchpad.' } }) } as Response;
  if (url.includes('/api/rpc')) {
    const body = typeof _init?.body === 'string' ? JSON.parse(_init.body) : {};
    if (body.target === 'recorder') {
      if (body.command === 'select') mockRecorderSelected = Number(body.args?.[0] ?? 0);
      if (body.command === 'capture_toggle') mockRecorderCapturing = true;
      if (body.command === 'stop_all') { mockRecorderCapturing = false; mockRecorderHasAudio = true; }
      if (body.command === 'clear') mockRecorderHasAudio = false;
    }
    return { ok: true, status: 200, json: async () => ({ ok: true, result: { accepted: true } }) } as Response;
  }
  const jack = {
    running: true,
    bridgeReady: true,
    inputs: [{ id: 'Tascam', name: 'Tascam US-1x2', ports: ['Tascam:capture_FL', 'Tascam:capture_FR'], selected: true }],
    outputs: [
      { id: 'HDMI', name: 'HDMI', ports: ['HDMI:playback_FL', 'HDMI:playback_FR'], selected: true },
      { id: 'Tascam out', name: 'Tascam US-1x2', ports: ['Tascam:playback_FL', 'Tascam:playback_FR'], selected: false },
    ],
    inputPorts: ['Tascam:capture_FL', 'Tascam:capture_FR'],
    outputPorts: ['HDMI:playback_FL', 'HDMI:playback_FR'],
    clients: { groovebox: true, recorder8: true, sequencer8: true, 'surge-xt-1': true, 'surge-xt-2': true },
  };
  if (url.includes('/api/jack/config')) return { ok: true, status: 200, json: async () => ({ ok: true, result: { ...jack, applied: true, detail: 'Connected Tascam.' } }) } as Response;
  if (url.includes('/api/jack')) return { ok: true, status: 200, json: async () => ({ ok: true, result: jack }) } as Response;
  const midi = { channel: 1, path: '/data/midi/map.md', updated: false, entryCount: 2, entries: [
    { type: 'PC', messageType: 'pc', address: '0', program: 0, controller: null, value: null, label: 'Sequencer Play / Pause', action: 'sequencer_toggle_play' },
    { type: 'CC', messageType: 'cc', address: '0,n', program: null, controller: 0, value: null, label: 'Load Kit', action: 'load_kit' },
  ] };
  if (url.includes('/api/midi/config')) return { ok: true, status: 200, json: async () => ({ ok: true, result: { ...midi, channel: 10 } }) } as Response;
  if (url.includes('/api/midi')) return { ok: true, status: 200, json: async () => ({ ok: true, result: midi }) } as Response;
  const mixer = { card: 'CS4282P', channels: [
    { id: 'output-1', name: 'Output 1', direction: 'output', alsa_control: 'OUT1 Volume', level: 100, rawValue: 255, rawMin: 0, rawMax: 255 },
    { id: 'output-2', name: 'Output 2', direction: 'output', alsa_control: 'OUT2 Volume', level: 100, rawValue: 255, rawMin: 0, rawMax: 255 },
    { id: 'input-1', name: 'Input 1', direction: 'input', alsa_control: 'IN1 Volume', level: 100, rawValue: 255, rawMin: 0, rawMax: 255 },
    { id: 'input-2', name: 'Input 2', direction: 'input', alsa_control: 'IN2 Volume', level: 100, rawValue: 255, rawMin: 0, rawMax: 255 },
  ] };
  if (url.includes('/api/mixer/level')) { const body = JSON.parse(String(_init?.body)); return { ok: true, status: 200, json: async () => ({ ok: true, result: { ...mixer.channels.find((channel) => channel.id === body.channelId), level: body.level } }) } as Response; }
  if (url.includes('/api/mixer')) return { ok: true, status: 200, json: async () => ({ ok: true, result: mixer }) } as Response;
  const performanceState = { bpm: mockTempo, playing: mockPlaying, looping: true, position: 0, generation: 0, sceneRevision: 0, bypassed: { sequencer: false, recorder: false, synth: false }, synth: { one: { midiChannel: 1, transpose: 0, noteLow: 0, noteHigh: 127 }, two: { midiChannel: 2, transpose: 0, noteLow: 0, noteHigh: 127 } }, components: mockSequencer ? { sequencer: mockSequencer } : {} };
  if (url.includes('/api/performance')) {
    const body = typeof _init?.body === 'string' ? JSON.parse(_init.body) : {};
    if (body.bpm) mockTempo = body.bpm;
    if (body.action === 'play') mockPlaying = Boolean(body.value);
    return { ok: true, status: 200, json: async () => ({ ok: true, result: { ...performanceState, bpm: mockTempo, playing: mockPlaying } }) } as Response;
  }
  if (url.includes('/api/objects?')) return { ok: true, status: 200, json: async () => ({ ok: true, result: [] }) } as Response;
  if (url.includes('/api/kits')) return { ok: true, status: 200, json: async () => ({ ok: true, result: { id: 'live-kit.json', type: 'Kit', name: 'Live Kit', midiIndex: 0, createdAt: '', updatedAt: '', samples: [] } }) } as Response;
  if (url.includes('/api/songs')) return { ok: true, status: 200, json: async () => ({ ok: true, result: { id: 'session.json', type: 'Song', name: 'Session 01', tag: '', bpm: 120, bars: 4, midiIndex: 0, createdAt: '', updatedAt: '', timeSignature: { numerator: 4, denominator: 4 }, tracks: [] } }) } as Response;
  if (url.includes('/api/library?')) return { ok: true, status: 200, json: async () => ({ ok: true, items: url.includes('kind=midi') ? mockBeats : [] }) } as Response;
  if (url.includes('/api/sequencer/pattern')) {
    return { ok: true, status: 200, json: async () => ({ ok: true, result: { id: 'New Beat.mid', bpm: 150, bars: 1, stepCount: 12 } }) } as Response;
  }
  if (url.includes('/api/recorder/export')) {
    return { ok: true, status: 200, json: async () => ({ ok: true, result: { accepted: true, id: 'Office Demo.wav' } }) } as Response;
  }
  if (url.includes('/api/recorder/state')) {
    const tracks = Array.from({ length: 8 }, (_, index) => {
      const populated = index === 0 && (mockRecorderHasAudio || mockRecorderCapturing);
      return {
        id: `track-${index + 1}`, index, frames: populated ? 480 : 0, duration_seconds: populated ? .01 : 0,
        selected: index === mockRecorderSelected, has_audio: populated, playing: false,
        recording: index === 0 && mockRecorderCapturing, overdubbing: false, looping: false,
        playhead_frame: 0, playhead_ratio: 0, trim_start: 0, trim_end: populated ? 480 : 0,
        trim_start_ratio: 0, trim_end_ratio: 1,
        waveform_left: populated && index === mockRecorderSelected ? [[-.5, .8], [-.2, .6]] : [],
        waveform_right: populated && index === mockRecorderSelected ? [[-.3, .7], [-.6, .4]] : [],
      };
    });
    return { ok: true, status: 200, json: async () => ({ ok: true, result: {
      ready: true, version: 1, sample_rate: 48000, updated_at_ms: Date.now(),
      transport: { playing: mockRecorderCapturing, recording: mockRecorderCapturing, loop_enabled: false, session_frames: mockRecorderHasAudio ? 480 : 0, session_seconds: mockRecorderHasAudio ? .01 : 0, selected_track_id: `track-${mockRecorderSelected + 1}`, selected_track_index: mockRecorderSelected },
      waveform: { track: mockRecorderSelected, samples_per_point: 2, point_count: mockRecorderHasAudio ? 2 : 0 }, tracks,
    } }) } as Response;
  }
  if (url.includes('/api/recorder/preview')) {
    mockRecorderHasAudio = true;
    return { ok: true, status: 200, json: async () => ({ ok: true, result: { track: 0, occupied: true, left: [[-0.1, 0.5], [-0.8, 0.7]], right: [[-0.2, 0.4], [-0.7, 0.9]] } }) } as Response;
  }
  if (url.includes('/api/synth/pattern')) {
    return { ok: true, status: 200, json: async () => ({ ok: true, result: { id: 'Synth Loop.mid', bpm: 120, noteCount: 3 } }) } as Response;
  }
  const surgeParameters = [
    { address: '/param/macro/1', name: 'Macro 1', group: 'Macros', type: 'float', min: 0, max: 1, value: 0.25, display: '25.0 %', extensions: [] },
    { address: '/param/a/filter/1/cutoff', name: 'Filter Cutoff', group: 'Scene A · Filter', type: 'float', min: -60, max: 70, value: 0.5, display: '440 Hz', extensions: [] },
  ];
  const surgePatches = [
    { id: 'factory:Basses/Alpha', name: 'Alpha', category: 'Basses', collection: 'Factory', path: '/patches/Basses/Alpha.fxp' },
    { id: 'factory:Leads/Beta', name: 'Beta', category: 'Leads', collection: 'Factory', path: '/patches/Leads/Beta.fxp' },
  ];
  if (url.includes('/api/synth/patches')) return { ok: true, status: 200, json: async () => ({ ok: true, result: surgePatches }) } as Response;
  if (url.includes('/api/synth/state')) {
    const one = url.includes('instance=one');
    return { ok: true, status: 200, json: async () => ({ ok: true, result: { instance: one ? 'one' : 'two', connected: true, patch: one ? surgePatches[0].id : surgePatches[1].id, patchPath: '', parameters: surgeParameters, macroAssignments: [{ macro: 1, address: '/param/a/filter/1/cutoff', depth: .5 }] } }) } as Response;
  }
  if (url.includes('/api/synth/patch')) {
    const body = JSON.parse(String(_init?.body));
    return { ok: true, status: 200, json: async () => ({ ok: true, result: { instance: body.instance, connected: true, patch: body.patchId, patchPath: '', parameters: surgeParameters, macroAssignments: [] } }) } as Response;
  }
  if (url.includes('/api/synth/parameter')) return { ok: true, status: 200, json: async () => ({ ok: true, result: { accepted: true } }) } as Response;
  return { ok: true, status: 200, json: async () => ({ ok: true, result: { accepted: true } }) } as Response;
});

beforeEach(() => {
  mockBeats = [];
  mockSequencer = undefined;
  mockPlaying = false; mockTempo = 120;
  mockRecorderHasAudio = false; mockRecorderCapturing = false; mockRecorderSelected = 0;
  fetchMock.mockClear();
  vi.stubGlobal('fetch', fetchMock);
});

afterEach(() => {
  cleanup();
  window.history.replaceState(null, '', '/');
  vi.unstubAllGlobals();
});

describe('Groovebox application shell', () => {
  const navigateTo = (page: string) => {
    const navigation = screen.getByRole('navigation', { name: 'Main navigation' });
    fireEvent.click(within(navigation).getByRole('button', { name: 'Choose workspace' }));
    fireEvent.click(within(screen.getByRole('dialog', { name: 'Choose workspace' })).getByRole('button', { name: page }));
    fireEvent.click(screen.getByRole('button', { name: 'Done' }));
  };

  const activePage = () => within(document.querySelector('.page-host.active') as HTMLElement);

  it('keeps native Recorder and Synth available even with a legacy Shuttle URL', async () => {
    window.history.replaceState(null, '', '/?shuttle=1');
    render(<App />);
    expect(activePage().getByText('8-TRACK STEREO RECORDER')).toBeTruthy();
    navigateTo('Synth');
    expect(activePage().getByLabelText('On-screen piano keyboard')).toBeTruthy();
    await waitFor(() => expect(fetchMock).toHaveBeenCalled());
    expect(fetchMock.mock.calls.every(([url]) => String(url).startsWith('http://127.0.0.1:8765/'))).toBe(true);
    expect(screen.queryByText(/not available on Android/i)).toBeNull();
  });

  it('launches into Recorder without a Home destination and navigates through every page', async () => {
    render(<App />);
    expect(activePage().getByText('8-TRACK STEREO RECORDER')).toBeTruthy();
    expect(within(screen.getByRole('navigation', { name: 'Main navigation' })).queryByRole('button', { name: 'Home' })).toBeNull();

    navigateTo('Sequencer');
    fireEvent.click(activePage().getByRole('button', { name: 'Edit tempo' }));
    expect(within(screen.getByRole('dialog')).getByLabelText('Tempo')).toHaveProperty('value', '120');
    fireEvent.click(screen.getByRole('button', { name: 'Close dialog' }));

    navigateTo('Recorder');
    expect(activePage().getByText('8-TRACK STEREO RECORDER')).toBeTruthy();

    navigateTo('Synth');
    expect(activePage().getByLabelText('On-screen piano keyboard')).toBeTruthy();

    navigateTo('Manager');
    expect(activePage().getByRole('heading', { name: 'Manager' })).toBeTruthy();
    await waitFor(() => expect(activePage().getByText(/No midi rolls yet/i)).toBeTruthy());
  });

  it('starts with three tracks and keeps an Add row slot as tracks are added', async () => {
    render(<App />); navigateTo('Sequencer');
    expect(document.querySelectorAll('.lane-row')).toHaveLength(3);
    expect(document.querySelector('.step-grid')?.getAttribute('style')).toContain('--grid-rows: 4');
    fireEvent.click(activePage().getByRole('button', { name: 'Add row' }));
    fireEvent.click(screen.getByRole('button', { name: 'Done' }));
    expect(activePage().getByRole('button', { name: 'Channel 4: Open hat' })).toBeTruthy();
    expect(document.querySelectorAll('.lane-row')).toHaveLength(4);
    expect(document.querySelector('.step-grid')?.getAttribute('style')).toContain('--grid-rows: 5');
    await waitFor(() => expect(fetchMock.mock.calls.some(([url, init]) => {
      if (!String(url).endsWith('/api/performance/component')) return false;
      const body = JSON.parse(String(init?.body));
      return body.page === 'sequencer' && JSON.stringify(body.value.visibleLanes) === '[0,1,2,3]';
    })).toBe(true));
    fireEvent.doubleClick(activePage().getByRole('button', { name: 'Channel 4: Open hat' }));
    fireEvent.click(screen.getByRole('button', { name: 'Remove empty row' }));
    expect(document.querySelectorAll('.lane-row')).toHaveLength(3);
    for (let lane = 3; lane < 8; lane++) {
      fireEvent.click(activePage().getByRole('button', { name: 'Add row' }));
      fireEvent.click(screen.getByRole('button', { name: 'Done' }));
    }
    expect(document.querySelectorAll('.lane-row')).toHaveLength(8);
    expect(activePage().queryByRole('button', { name: 'Add row' })).toBeNull();
  });

  it('taps channels to bypass and double taps to edit', async () => {
    render(<App />); navigateTo('Sequencer');
    const channel = activePage().getByRole('button', { name: 'Channel 1: Kick' });
    expect(channel.textContent).toBe('1');
    expect(activePage().queryByText('Level')).toBeNull();
    fireEvent.click(channel);
    expect(channel.classList.contains('muted')).toBe(true);
    expect(screen.queryByRole('dialog')).toBeNull();
    fireEvent.click(channel);
    expect(channel.classList.contains('muted')).toBe(false);
    fireEvent.doubleClick(channel);
    expect(screen.getByRole('dialog', { name: 'Edit sound' })).toBeTruthy();
  });

  it('inverts each channel only once when swiping over it and back', async () => {
    vi.stubGlobal('PointerEvent', MouseEvent);
    render(<App />); navigateTo('Sequencer');
    const channels = [...document.querySelectorAll<HTMLElement>('[data-channel]')];
    channels.forEach((channel, index) => vi.spyOn(channel, 'getBoundingClientRect').mockReturnValue({ left: 0, right: 50, top: index * 60, bottom: (index + 1) * 60 } as DOMRect));
    fireEvent.click(channels[1]); // Start with a mixture of enabled and bypassed channels.
    fireEvent.pointerDown(channels[0], { button: 0, clientX: 25, clientY: 30 });
    fireEvent.pointerMove(channels[0], { clientX: 25, clientY: 150 });
    fireEvent.pointerMove(channels[0], { clientX: 25, clientY: 30 });
    fireEvent.pointerUp(channels[0], { clientX: 25, clientY: 30 });
    expect(channels.map((channel) => channel.classList.contains('muted'))).toEqual([true, false, true]);
    expect(screen.queryByRole('dialog')).toBeNull();
  });

  it('plays loaded pads and offers empty slots for samples', async () => {
    mockSequencer = { steps: [], lanes: [
      { label: 'Kick', path: 'samples/kick.wav', note: 42 },
      ...Array.from({ length: 7 }, (_, i) => ({ label: `Lane ${i + 2}`, path: '', note: 37 + i })),
    ] };
    render(<App />); navigateTo('Pads');
    const pad = await activePage().findByRole('button', { name: 'Play Kick' });
    expect(document.querySelector('.performance-pads.single-row')).toBeTruthy();
    expect(activePage().getAllByRole('button', { name: /Choose sample for/ })).toHaveLength(3);
    fireEvent.keyDown(pad, { key: ' ' });
    expect(pad.getAttribute('aria-pressed')).toBe('true');
    await waitFor(() => expect(fetchMock.mock.calls.some(([url, init]) => String(url).includes('/api/rpc') && String(init?.body).includes('"note_on"') && String(init?.body).includes('[42,127]'))).toBe(true));
    fireEvent.keyUp(pad, { key: ' ' });
    expect(pad.getAttribute('aria-pressed')).toBe('false');
    fireEvent.click(activePage().getByRole('button', { name: 'Show all pads' }));
    expect(activePage().getAllByRole('button', { name: /Choose sample for/ })).toHaveLength(7);
  });

  it('builds, repeats and reorders a sequence draft from saved beats', async () => {
    mockBeats = [{ id: 'verse.mid', name: 'Verse', extension: '.mid', size: 100, modified: 0 }, { id: 'fill.mid', name: 'Fill', extension: '.mid', size: 100, modified: 0 }];
    render(<App />); navigateTo('Arranger');
    fireEvent.click(await activePage().findByRole('button', { name: 'Verse' }));
    fireEvent.click(activePage().getByRole('button', { name: 'Fill' }));
    fireEvent.click(activePage().getByRole('button', { name: 'Increase section repeats' }));
    fireEvent.click(activePage().getByRole('button', { name: 'Move section earlier' }));
    const sequence = activePage().getByRole('region', { name: 'Sequence draft' });
    expect(within(sequence).getAllByRole('button').map((button) => button.getAttribute('aria-label'))).toEqual(['Section 1: Fill', 'Section 2: Verse']);
    expect(within(sequence).getByRole('button', { name: 'Section 1: Fill' }).textContent).toContain('×2');
    fireEvent.click(screen.getByRole('button', { name: 'Duplicate' }));
    expect(within(sequence).getAllByRole('button')).toHaveLength(3);
    fireEvent.click(screen.getByRole('button', { name: 'Remove' }));
    expect(within(sequence).getAllByRole('button')).toHaveLength(2);
    navigateTo('Sequencer'); navigateTo('Arranger');
    expect(activePage().getByRole('button', { name: 'Section 1: Fill' })).toBeTruthy();
  });

  it('restores only used tracks from older beats and preserves their lane indices', async () => {
    mockSequencer = { steps: [{ lane: 6, step: 0, velocity: 100 }], bars: 1 };
    render(<App />); navigateTo('Sequencer');
    await waitFor(() => expect(document.querySelectorAll('.lane-row')).toHaveLength(1));
    expect(activePage().getByRole('button', { name: 'Clap step 1' }).getAttribute('aria-pressed')).toBe('true');
    expect(activePage().queryByRole('button', { name: 'Channel 1: Kick' })).toBeNull();
    fireEvent.doubleClick(activePage().getByRole('button', { name: 'Channel 7: Clap' }));
    expect((screen.getByRole('button', { name: 'Remove empty row' }) as HTMLButtonElement).disabled).toBe(true);
  });

  it('restores explicitly added empty rows with the beat', async () => {
    mockSequencer = { steps: [{ lane: 0, step: 0, velocity: 100 }], visibleLanes: [0, 5], bars: 1 };
    render(<App />); navigateTo('Sequencer');
    await waitFor(() => expect(document.querySelectorAll('.lane-row')).toHaveLength(2));
    expect(activePage().getByRole('button', { name: 'Channel 6: High tom' })).toBeTruthy();
  });

  it('opens the shared keyboard and updates a controlled lane name', async () => {
    render(<App />); navigateTo('Sequencer');
    fireEvent.doubleClick(activePage().getByRole('button', { name: 'Channel 1: Kick' }));
    const field = screen.getByLabelText('Lane 1 label') as HTMLInputElement;
    field.setSelectionRange(0, field.value.length);
    fireEvent.focusIn(field);
    const keyboard = within(document.querySelector('.osk-root') as HTMLElement);
    fireEvent.click(keyboard.getByRole('button', { name: 'Q' }));
    expect(field.value).toBe('Q');
    fireEvent.click(screen.getByRole('button', { name: 'Done' }));
    await waitFor(() => expect(document.querySelector('.osk-root')?.getAttribute('aria-hidden')).toBe('true'));
    expect(activePage().getByRole('button', { name: 'Channel 1: Kick' }).getAttribute('title')).toContain('Q');
  });

  it('uses the shared number keypad for tempo editing', async () => {
    render(<App />); navigateTo('Sequencer');
    fireEvent.click(activePage().getByRole('button', { name: 'Edit tempo' }));
    expect(screen.getByLabelText('Tempo')).toHaveProperty('type', 'text');
    expect(screen.getByLabelText('Tempo')).toHaveProperty('inputMode', 'none');
    fireEvent.focusIn(screen.getByLabelText('Tempo'));
    const keyboard = within(document.querySelector('.osk-root') as HTMLElement);
    expect(keyboard.getByRole('button', { name: '7' })).toBeTruthy();
    expect(keyboard.queryByRole('button', { name: 'Q' })).toBeNull();
    fireEvent.click(keyboard.getByRole('button', { name: 'DEL' }));
    expect(screen.getByLabelText('Tempo')).toHaveProperty('value', '12');
    fireEvent.click(keyboard.getByRole('button', { name: 'HIDE' }));
    await waitFor(() => expect(document.querySelector('.osk-root')?.getAttribute('aria-hidden')).toBe('true'));
  });

  it('opens the audio chip and applies a different JACK output device', async () => {
    render(<App />);
    fireEvent.click(screen.getByRole('button', { name: 'Configure audio devices' }));
    expect(await screen.findByRole('heading', { name: 'Audio devices' })).toBeTruthy();
    expect(screen.getByText('in_M')).toBeTruthy();
    fireEvent.click(screen.getByRole('button', { name: 'Next JACK output device' }));
    fireEvent.click(screen.getByRole('button', { name: 'Apply routing' }));
    await waitFor(() => {
      expect(fetchMock.mock.calls.some(([url, init]) => String(url).includes('/api/jack/config') && String(init?.body).includes('Tascam out'))).toBe(true);
    });
    expect(screen.getByText('Connected Tascam.')).toBeTruthy();
  });

  it('opens the top-right system menu and returns to Launchpad', async () => {
    render(<App />);
    fireEvent.click(screen.getByRole('button', { name: 'Open Groovebox menu' }));
    expect(screen.getByRole('heading', { name: 'System menu' })).toBeTruthy();
    fireEvent.click(screen.getByRole('button', { name: /Return to Launchpad/i }));
    await waitFor(() => expect(fetchMock.mock.calls.some(([url]) => String(url).includes('/api/system/exit'))).toBe(true));
    expect(screen.getByText('Returning to Launchpad.')).toBeTruthy();
  });

  it('opens hardware volume controls and applies an output gain immediately', async () => {
    render(<App />);
    fireEvent.click(screen.getByRole('button', { name: 'Open Groovebox menu' }));
    fireEvent.click(screen.getByRole('button', { name: 'Volume' }));
    expect(await screen.findByRole('heading', { name: 'Volume' })).toBeTruthy();
    expect(screen.getByLabelText('Sequencer8 volume unavailable').hasAttribute('disabled')).toBe(true);
    fireEvent.change(screen.getByLabelText('Output 1 gain'), { target: { value: '20' } });
    await waitFor(() => expect(fetchMock.mock.calls.some(([url, init]) => String(url).includes('/api/mixer/level') && String(init?.body).includes('"level":20'))).toBe(true));
  });

  it('shows the generated MIDI map and saves the global receive channel', async () => {
    render(<App />);
    fireEvent.click(screen.getByRole('button', { name: 'Configure audio devices' }));
    fireEvent.click(await screen.findByRole('button', { name: 'MIDI map' }));
    expect(screen.getByText('Sequencer Play / Pause')).toBeTruthy();
    for (let channel = 1; channel < 10; channel++) fireEvent.click(screen.getByRole('button', { name: 'Next MIDI input channel' }));
    fireEvent.click(screen.getByRole('button', { name: 'Save MIDI channel' }));
    await waitFor(() => expect(screen.getByText(/responds to MIDI channel 10/i)).toBeTruthy());
  });

  it('edits and starts a 150 BPM sequencer pattern through the API', async () => {
    render(<App />);
    navigateTo('Sequencer');
    fireEvent.click(activePage().getByRole('button', { name: 'Kick step 2' }));
    fireEvent.click(screen.getByRole('button', { name: 'Start playback' }));

    await waitFor(() => {
      expect(fetchMock.mock.calls.some(([url]) => String(url).includes('/api/sequencer/pattern'))).toBe(true);
      expect(fetchMock.mock.calls.some(([url]) => String(url).includes('/api/rpc'))).toBe(true);
    });
    expect(activePage().getByText(/Playing New Beat at 120 BPM/i)).toBeTruthy();
  });

  it('keeps a running sequencer active while visiting another page', async () => {
    render(<App />);
    navigateTo('Sequencer');
    fireEvent.click(screen.getByRole('button', { name: 'Start playback' }));
    await waitFor(() => expect(screen.getByRole('button', { name: 'Stop playback' })).toBeTruthy());
    navigateTo('Recorder');
    expect(screen.getByRole('button', { name: 'Stop playback' })).toBeTruthy();
    navigateTo('Sequencer');
    expect(screen.getByRole('button', { name: 'Stop playback' })).toBeTruthy();
  });

  it('loads a drum sample and forwards a reduced tempo to sequencer8', async () => {
    render(<App />);
    navigateTo('Sequencer');

    fireEvent.doubleClick(activePage().getByRole('button', { name: 'Channel 1: Kick' }));
    const sample = new File([new Uint8Array([82, 73, 70, 70])], 'kick.wav', { type: 'audio/wav' });
    fireEvent.change(activePage().getByLabelText('Load Kick sample'), { target: { files: [sample] } });
    fireEvent.click(screen.getByRole('button', { name: 'Done' }));
    fireEvent.click(activePage().getByRole('button', { name: 'Edit tempo' }));
    fireEvent.change(within(screen.getByRole('dialog')).getByLabelText('Tempo'), { target: { value: '112' } });
    fireEvent.click(screen.getByRole('button', { name: 'Apply tempo' }));

    await waitFor(() => {
      expect(fetchMock.mock.calls.some(([url]) => String(url).includes('/api/upload?kind=sample&lane=0'))).toBe(true);
      expect(fetchMock.mock.calls.some(([url, init]) => {
        if (!String(url).includes('/api/performance/tempo') || typeof init?.body !== 'string') return false;
        return init.body.includes('112');
      })).toBe(true);
    });
    expect(activePage().getByText(/Kick loaded · kick.wav/i)).toBeTruthy();
  });

  it('saves edited lane labels as a reusable kit', async () => {
    render(<App />); navigateTo('Sequencer');
    fireEvent.doubleClick(activePage().getByRole('button', { name: 'Channel 1: Kick' }));
    fireEvent.change(activePage().getByLabelText('Lane 1 label'), { target: { value: 'Sub Kick' } });
    fireEvent.click(screen.getByRole('button', { name: 'Done' }));
    fireEvent.click(activePage().getByRole('button', { name: 'Select kit' }));
    fireEvent.change(screen.getByLabelText('Kit name'), { target: { value: 'Live Kit' } });
    fireEvent.click(screen.getByRole('button', { name: 'Save kit' }));
    await waitFor(() => expect(fetchMock.mock.calls.some(([url, init]) => String(url).includes('/api/kits') && String(init?.body).includes('Sub Kick'))).toBe(true));
  });

  it('resizes the sequencer grid for odd meters and sends the signature to sequencer8', async () => {
    render(<App />); navigateTo('Sequencer');
    fireEvent.click(activePage().getByRole('button', { name: 'Edit meter' }));
    fireEvent.change(screen.getByLabelText('Beats per bar'), { target: { value: '7' } });
    fireEvent.click(screen.getByRole('button', { name: 'Next Beat unit' }));
    fireEvent.click(screen.getByRole('button', { name: 'Apply meter' }));

    expect(activePage().getByRole('button', { name: 'Kick step 14' })).toBeTruthy();
    expect(activePage().queryByRole('button', { name: 'Kick step 15' })).toBeNull();
    await waitFor(() => expect(fetchMock.mock.calls.some(([url, init]) => String(url).includes('/api/rpc') && String(init?.body).includes('time_signature') && String(init?.body).includes('[7,8]'))).toBe(true));
  });

  it('edits note velocity in the bottom bar and deletes on the next tap', () => {
    render(<App />); navigateTo('Sequencer');
    const step = activePage().getByRole('button', { name: 'Kick step 1' });
    fireEvent.click(step);
    const velocity = activePage().getByLabelText('Note velocity');
    fireEvent.change(velocity, { target: { value: '32' } });
    expect(step.getAttribute('style')).toContain(`--step-velocity: ${32 / 127}`);
    fireEvent.click(step);
    expect(step.getAttribute('aria-pressed')).toBe('false');
  });

  it('changes sampler MIDI notes with touch-sized decrement and increment buttons', async () => {
    render(<App />); navigateTo('Sequencer');
    fireEvent.doubleClick(activePage().getByRole('button', { name: 'Channel 1: Kick' }));
    fireEvent.click(activePage().getByRole('button', { name: 'Increase Kick MIDI note' }));
    expect(activePage().getByLabelText('Kick MIDI note')).toHaveProperty('value', '37');
    await waitFor(() => expect(fetchMock.mock.calls.some(([url, init]) => String(url).includes('/api/rpc') && String(init?.body).includes('sample_note') && String(init?.body).includes('[0,37]'))).toBe(true));
  });

  it('edits sequencer tempo and meter together and toggles click', async () => {
    render(<App />); navigateTo('Sequencer');
    fireEvent.click(activePage().getByRole('button', { name: 'Edit tempo' }));
    const dialog = within(screen.getByRole('dialog', { name: 'Tempo & meter' }));
    fireEvent.change(dialog.getByLabelText('Tempo'), { target: { value: '110' } });
    fireEvent.change(dialog.getByLabelText('Beats per bar'), { target: { value: '7' } });
    fireEvent.click(dialog.getByRole('button', { name: 'Next Beat unit' }));
    fireEvent.click(dialog.getByRole('button', { name: /Click/ }));
    expect(dialog.getByRole('button', { name: /Click/ }).getAttribute('aria-pressed')).toBe('true');
    fireEvent.click(dialog.getByRole('button', { name: 'Apply tempo' }));
    await waitFor(() => {
      expect(fetchMock.mock.calls.some(([url, init]) => String(url).includes('/api/performance/tempo') && String(init?.body).includes('110'))).toBe(true);
      expect(fetchMock.mock.calls.some(([url, init]) => String(url).includes('/api/rpc') && String(init?.body).includes('time_signature') && String(init?.body).includes('[7,8]'))).toBe(true);
      expect(fetchMock.mock.calls.some(([url, init]) => String(url).includes('/api/rpc') && String(init?.body).includes('metronome') && String(init?.body).includes('[1]'))).toBe(true);
    });
  });

  it('edits recorder timing through its expanded settings', async () => {
    render(<App />);
    fireEvent.click(activePage().getByRole('button', { name: 'Edit recorder meter' }));
    const dialog = within(screen.getByRole('dialog', { name: 'Tempo & meter' }));
    fireEvent.change(dialog.getByLabelText('Tempo'), { target: { value: '112' } });
    fireEvent.change(dialog.getByLabelText('Meter top'), { target: { value: '7' } });
    fireEvent.click(dialog.getByRole('button', { name: 'Done' }));
    await waitFor(() => expect(fetchMock.mock.calls.some(([url, init]) => String(url).includes('/api/rpc') && String(init?.body).includes('time_signature') && String(init?.body).includes('[7,4]'))).toBe(true));
  });

  it('arms recorder track one and queues a named WAV export', async () => {
    render(<App />);
    fireEvent.click(screen.getByRole('button', { name: 'Record arm' }));
    fireEvent.click(screen.getByRole('button', { name: 'Start playback' }));
    expect(activePage().getByText(/Recording groovebox stereo mix into track 1/i)).toBeTruthy();
    fireEvent.click(screen.getByRole('button', { name: 'Stop playback' }));
    await waitFor(() => expect(activePage().getByText(/Stereo waveform captured on track 1/i)).toBeTruthy());

    fireEvent.click(screen.getByRole('button', { name: 'Export' }));
    fireEvent.change(screen.getByLabelText('Export file name'), { target: { value: 'Office Demo' } });
    fireEvent.click(screen.getByRole('button', { name: 'Export recording' }));
    await waitFor(() => expect(fetchMock.mock.calls.some(([url]) => String(url).includes('/api/recorder/export'))).toBe(true));
    expect(screen.getByText(/Office Demo.wav queued for export/i)).toBeTruthy();
  });

  it('shows four recorder waveforms at a time and pages tracks from the bottom navbar', async () => {
    render(<App />);
    expect(activePage().getAllByLabelText('Left channel waveform')).toHaveLength(4);
    expect(activePage().getByRole('button', { name: 'Select track 4' })).toBeTruthy();
    expect(activePage().queryByRole('button', { name: 'Select track 5' })).toBeNull();

    const pager = activePage().getByRole('group', { name: 'Recorder track page' });
    fireEvent.click(within(pager).getByRole('button', { name: '5–8' }));
    expect(activePage().queryByRole('button', { name: 'Select track 4' })).toBeNull();
    fireEvent.click(activePage().getByRole('button', { name: 'Select track 5' }));

    await waitFor(() => expect(fetchMock.mock.calls.some(([url, init]) => {
      return String(url).includes('/api/rpc') && typeof init?.body === 'string'
        && init.body.includes('"command":"select"') && init.body.includes('[4]');
    })).toBe(true));
  });


  it('sends piano note-on and note-off commands', async () => {
    render(<App />);
    navigateTo('Synth');
    const key = activePage().getByRole('button', { name: 'Note C3' });
    fireEvent.pointerDown(key);
    fireEvent.pointerUp(key);
    await waitFor(() => {
      const noteCalls = fetchMock.mock.calls.filter(([url]) => String(url).includes('/api/synth/note'));
      expect(noteCalls.length).toBeGreaterThanOrEqual(2);
    });
  });

  it('separates both keyboards from controls and targets the selected instance', async () => {
    render(<App />); navigateTo('Synth');
    expect(activePage().queryByRole('button', { name: 'Macro 1' })).toBeNull();
    fireEvent.click(activePage().getByRole('button', { name: 'Surge 2 Keyboard' }));
    fireEvent.pointerDown(activePage().getByRole('button', { name: 'Note C3' }));
    fireEvent.pointerUp(activePage().getByRole('button', { name: 'Note C3' }));
    await waitFor(() => expect(fetchMock.mock.calls.some(([url, init]) => String(url).includes('/api/synth/note') && String(init?.body).includes('"target":"two"'))).toBe(true));
    fireEvent.click(activePage().getByRole('button', { name: 'Surge 2 Controls' }));
    expect(activePage().queryByLabelText('On-screen piano keyboard')).toBeNull();
    expect(await activePage().findByRole('button', { name: 'Macro 1' })).toBeTruthy();
    fireEvent.click(activePage().getByRole('button', { name: 'Surge 1 Keyboard' }));
    expect(activePage().getByLabelText('On-screen piano keyboard')).toBeTruthy();
  });

  it('edits and saves synth MIDI in its distinct library', async () => {
    render(<App />);
    navigateTo('Synth');
    fireEvent.click(screen.getByRole('button', { name: 'Piano roll' }));
    expect(activePage().getByRole('button', { name: 'Delete C note' })).toBeTruthy();
    fireEvent.click(screen.getByRole('button', { name: 'Save roll' }));
    await waitFor(() => expect(fetchMock.mock.calls.some(([url]) => String(url).includes('/api/synth/pattern'))).toBe(true));
    navigateTo('Manager');
    fireEvent.click(activePage().getByRole('button', { name: /Synth MIDI/i }));
    await waitFor(() => expect(fetchMock.mock.calls.some(([url]) => String(url).includes('kind=synth-midi'))).toBe(true));
  });

  it('loads patches independently and changes a Surge parameter during roll playback', async () => {
    render(<App />); navigateTo('Synth');
    await activePage().findByRole('option', { name: 'Alpha' });

    fireEvent.change(activePage().getByLabelText('Surge 1 patch bank'), { target: { value: 'Factory · Leads' } });
    fireEvent.change(activePage().getByLabelText('Surge 1 patch'), { target: { value: 'factory:Leads/Beta' } });
    fireEvent.click(activePage().getByRole('button', { name: 'Surge 2 Keyboard' }));
    fireEvent.change(activePage().getByLabelText('Surge 2 patch bank'), { target: { value: 'Factory · Basses' } });
    fireEvent.change(activePage().getByLabelText('Surge 2 patch'), { target: { value: 'factory:Basses/Alpha' } });
    fireEvent.click(screen.getByRole('button', { name: 'Start playback' }));
    fireEvent.click(activePage().getByRole('button', { name: 'Surge 2 Controls' }));
    fireEvent.click(activePage().getByRole('button', { name: 'All parameters' }));
    fireEvent.change(activePage().getByTitle('/param/a/filter/1/cutoff').querySelector('input') as HTMLInputElement, { target: { value: '0.8' } });

    await waitFor(() => {
      const patchBodies = fetchMock.mock.calls.filter(([url]) => String(url).includes('/api/synth/patch') && !String(url).includes('patches')).map(([, init]) => String(init?.body));
      expect(patchBodies.some((body) => body.includes('"instance":"one"') && body.includes('factory:Leads/Beta'))).toBe(true);
      expect(patchBodies.some((body) => body.includes('"instance":"two"') && body.includes('factory:Basses/Alpha'))).toBe(true);
      expect(fetchMock.mock.calls.some(([url, init]) => String(url).includes('/api/synth/parameter') && String(init?.body).includes('/param/a/filter/1/cutoff'))).toBe(true);
      expect(fetchMock.mock.calls.some(([url]) => String(url).includes('/api/synth/note'))).toBe(true);
    });
  });
});
