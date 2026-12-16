import { SwipeSelect } from './SwipeSelect';
import { useEffect, useState } from 'react';
import { ArrowRight, Check, CircleAlert, Cpu, Music2, RefreshCw, Save, X } from 'lucide-react';
import * as api from '../lib/api';
import type { JackDevice, JackStatus, MidiStatus } from '../types';

interface AudioSetupProps {
  onClose: () => void;
  onStatusChange: (ready: boolean) => void;
}

const clientLabels: Record<string, string> = {
  groovebox: 'Groovebox bridge',
  recorder8: 'recorder8',
  sequencer8: 'sequencer8',
  'surge-xt-1': 'Surge XT 1',
  'surge-xt-2': 'Surge XT 2',
};

function selectedDevice(devices: JackDevice[]) {
  return devices.find((device) => device.selected)?.id ?? devices[0]?.id ?? '';
}

export function AudioSetup({ onClose, onStatusChange }: AudioSetupProps) {
  const [jack, setJack] = useState<JackStatus | null>(null);
  const [midi, setMidi] = useState<MidiStatus | null>(null);
  const [tab, setTab] = useState<'audio' | 'midi'>('audio');
  const [midiChannel, setMidiChannel] = useState(1);
  const [inputId, setInputId] = useState('');
  const [outputId, setOutputId] = useState('');
  const [message, setMessage] = useState('Reading the JACK graph…');
  const [busy, setBusy] = useState(true);

  const adopt = (result: JackStatus) => {
    setJack(result);
    setInputId(selectedDevice(result.inputs));
    setOutputId(selectedDevice(result.outputs));
    onStatusChange(result.running && result.bridgeReady && Object.values(result.clients).every(Boolean));
  };

  const refresh = async () => {
    setBusy(true);
    try {
      const [result, midiResult] = await Promise.all([api.jackStatus(), api.midiStatus()]);
      adopt(result); setMidi(midiResult); setMidiChannel(midiResult.channel);
      setMessage(result.error ?? (result.bridgeReady ? 'Groovebox is visible in JACK.' : 'The bridge is still starting.'));
    } catch (error) {
      setMessage(error instanceof Error ? error.message : 'Could not read JACK');
    } finally {
      setBusy(false);
    }
  };

  useEffect(() => { void refresh(); }, []);

  const apply = async () => {
    if (!inputId || !outputId) return;
    setBusy(true);
    setMessage('Rebuilding the device connections…');
    try {
      const result = await api.configureJack(inputId, outputId);
      adopt(result);
      setMessage(result.detail ?? 'JACK device routing updated.');
    } catch (error) {
      setMessage(error instanceof Error ? error.message : 'Could not update JACK');
    } finally {
      setBusy(false);
    }
  };

  const applyMidi = async () => {
    setBusy(true);
    try {
      const result = await api.configureMidi(midiChannel);
      setMidi(result); setMidiChannel(result.channel);
      setMessage(`Groovebox now responds to MIDI channel ${result.channel}.`);
    } catch (error) {
      setMessage(error instanceof Error ? error.message : 'Could not update MIDI input');
    } finally { setBusy(false); }
  };


  return (
    <div className="dialog-backdrop full-page-backdrop audio-setup-backdrop" role="presentation">
      <section className={`audio-setup-dialog full-page-dialog ${tab === 'midi' ? 'midi-mode' : ''}`} data-osk-persistent="true" data-osk-keep-controls="true" role="dialog" aria-modal="true" aria-labelledby="audio-setup-title">
        <header className="audio-setup-header">
          <div><span className="section-kicker">JACK CONNECTIONS</span><h2 id="audio-setup-title">Audio devices</h2></div>
          <div className="audio-setup-tabs" role="tablist"><button className={tab === 'audio' ? 'active' : ''} onClick={() => setTab('audio')}>Audio graph</button><button className={tab === 'midi' ? 'active' : ''} onClick={() => setTab('midi')}>MIDI map</button></div>
          <div className="audio-header-actions">
            <button aria-label="Refresh JACK devices" onClick={() => void refresh()}><RefreshCw size={18} className={busy ? 'spin' : ''} /></button>
            <button aria-label="Close audio setup" onClick={onClose}><X size={20} /></button>
          </div>
        </header>

        {tab === 'audio' ? <><div className="jack-signal-flow" aria-label="Groovebox signal flow">
          <div><small>INPUTS</small><strong>Device + sequencer8<br />+ Surge XT × 2</strong></div>
          <ArrowRight size={20} />
          <div className="signal-core"><Cpu size={22} /><strong>groovebox</strong><small>STEREO + MIDI THRU</small></div>
          <ArrowRight size={20} />
          <div><small>OUTPUTS</small><strong>recorder8<br />+ output device</strong></div>
        </div>

        <div className="device-selectors">
          <label>
            <span>Input device</span>
            <SwipeSelect label="JACK input device" value={inputId} disabled={busy || !jack?.inputs.length} options={(jack?.inputs ?? []).map((device) => ({ value: device.id, label: device.name }))} onChange={setInputId} />
            <small>{jack?.inputs.find((device) => device.id === inputId)?.ports.join('  ·  ') ?? 'No physical capture pair is exposed to JACK.'}</small>
          </label>
          <label>
            <span>Output device</span>
            <SwipeSelect label="JACK output device" value={outputId} disabled={busy || !jack?.outputs.length} options={(jack?.outputs ?? []).map((device) => ({ value: device.id, label: device.name }))} onChange={setOutputId} />
            <small>{jack?.outputs.find((device) => device.id === outputId)?.ports.join('  ·  ') ?? 'No physical playback pair is exposed to JACK.'}</small>
          </label>
        </div>

        <section className="jack-client-status">
          <div className="client-status-heading"><span>Audio stack</span><small>{jack?.running ? 'JACK server online' : 'JACK server unavailable'}</small></div>
          <div className="client-status-grid">
            {Object.entries(clientLabels).map(([id, label]) => {
              const ready = jack?.clients?.[id] === true;
              return <div key={id} className={ready ? 'ready' : 'missing'}>{ready ? <Check size={15} /> : <CircleAlert size={15} />}<span>{label}</span><small>{ready ? 'Ready' : 'Missing'}</small></div>;
            })}
          </div>
          <div className="jack-port-contract">
            <span>IN</span><code>in_L</code><code>in_R</code><code>in_M</code><span>OUT</span><code>out_L</code><code>out_R</code><code>out_M</code>
          </div>
        </section></> : <section className="midi-map-panel">
          <header className="midi-map-controls">
            <div><Music2 size={24} /><span><strong>Global receive channel</strong><small>JACK MIDI thru remains channel-transparent</small></span></div>
            <div className="midi-channel-choice"><span>Channel</span><SwipeSelect label="MIDI input channel" value={String(midiChannel)} disabled={busy} options={Array.from({ length: 16 }, (_, index) => ({ value: String(index + 1), label: String(index + 1) }))} onChange={(value) => setMidiChannel(Number(value))} /></div>
          </header>
          <div className="midi-map-summary"><span>Generated from Groovebox commands, Kits, and Songs</span><code>midi/map.md</code><strong>{midi?.entryCount ?? 0} commands</strong></div>
          <div className="midi-map-table" role="table" aria-label="MIDI command map">
            <div className="midi-map-row header" role="row"><span>Type</span><span>Ch</span><span>CC</span><span>Value / PC</span><span>Function</span></div>
            {midi?.entries.map((entry, index) => <div className="midi-map-row" role="row" key={`${entry.messageType}-${entry.address}-${index}`}><strong className={entry.messageType}>{entry.type}</strong><span>{midiChannel}</span><span>{entry.messageType === 'cc' ? entry.controller : '—'}</span><span>{entry.messageType === 'pc' ? entry.program : entry.value ?? 'n'}</span><span>{entry.label}</span></div>)}
          </div>
        </section>}

        <footer className="audio-setup-footer">
          <p className={jack?.bridgeReady ? 'ready' : ''}>{jack?.bridgeReady ? <Check size={16} /> : <CircleAlert size={16} />}{message}</p>
          <button className="apply-audio" disabled={busy || (tab === 'audio' && (!inputId || !outputId))} onClick={() => void (tab === 'audio' ? apply() : applyMidi())}><Save size={18} /> {tab === 'audio' ? 'Apply routing' : 'Save MIDI channel'}</button>
        </footer>
      </section>
    </div>
  );
}
