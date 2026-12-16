import { ArrowDownToLine, ArrowUpFromLine, SlidersHorizontal, X } from 'lucide-react';
import { useEffect, useRef, useState } from 'react';
import * as api from '../lib/api';
import type { MixerChannel } from '../types';

interface VolumeControlProps { onClose: () => void }

const PLACEHOLDER_PLUGINS = ['Sequencer8', 'Recorder8', 'Synth'];

export function VolumeControl({ onClose }: VolumeControlProps) {
  const [channels, setChannels] = useState<MixerChannel[]>([]);
  const [card, setCard] = useState('audio codec');
  const [message, setMessage] = useState('Reading audio codec gains…');
  const pendingLevels = useRef(new Map<MixerChannel['id'], number>());
  const timers = useRef(new Map<MixerChannel['id'], number>());

  useEffect(() => {
    let active = true;
    void api.mixerStatus().then((status) => {
      if (!active) return;
      setChannels(status.channels);
      setCard(status.card);
      setMessage('Changes apply immediately while Groovebox is playing.');
    }).catch((error: unknown) => {
      if (active) setMessage(error instanceof Error ? error.message : 'Could not read audio codec gains.');
    });
    return () => {
      active = false;
      timers.current.forEach((timer) => window.clearTimeout(timer));
    };
  }, []);

  const applyLevel = (channelId: MixerChannel['id']) => {
    const level = pendingLevels.current.get(channelId);
    if (level === undefined) return;
    pendingLevels.current.delete(channelId);
    const timer = timers.current.get(channelId);
    if (timer !== undefined) {
      window.clearTimeout(timer);
      timers.current.delete(channelId);
    }
    void api.setMixerLevel(channelId, level).then((channel) => {
      setChannels((current) => current.map((item) => item.id === channel.id ? channel : item));
      setMessage(`${channel.name} set to ${channel.level}%.`);
    }).catch((error: unknown) => {
      setMessage(error instanceof Error ? error.message : 'Could not change audio codec gain.');
    });
  };

  const previewLevel = (channel: MixerChannel, level: number) => {
    setChannels((current) => current.map((item) => item.id === channel.id ? { ...item, level } : item));
    pendingLevels.current.set(channel.id, level);
    const existing = timers.current.get(channel.id);
    if (existing !== undefined) window.clearTimeout(existing);
    timers.current.set(channel.id, window.setTimeout(() => applyLevel(channel.id), 75));
  };

  const gainGroup = (direction: MixerChannel['direction'], title: string, Icon: typeof ArrowUpFromLine) => (
    <section className="volume-gain-group" aria-label={`${title} gain controls`}>
      <header><Icon size={17} /><span>{title}</span><small>ALSA codec</small></header>
      <div className="volume-gain-sliders">
        {channels.filter((channel) => channel.direction === direction).map((channel) => (
          <label key={channel.id} className="volume-slider">
            <span>{channel.name}</span>
            <output>{channel.level}%</output>
            <input aria-label={`${channel.name} gain`} type="range" min="0" max="100" step="1" value={channel.level}
              onChange={(event) => previewLevel(channel, Number(event.target.value))}
              onPointerUp={() => applyLevel(channel.id)} />
          </label>
        ))}
      </div>
    </section>
  );

  return (
    <div className="dialog-backdrop volume-backdrop" role="presentation" onMouseDown={onClose}>
      <section className="volume-dialog" data-osk-persistent="true" data-osk-keep-controls="true" role="dialog" aria-modal="true" aria-labelledby="volume-title" onMouseDown={(event) => event.stopPropagation()}>
        <button data-osk-dismiss="true" className="dialog-close" aria-label="Close volume controls" onClick={onClose}><X size={22} /></button>
        <span className="section-kicker">GROOVEBOX · {card}</span>
        <h2 id="volume-title"><SlidersHorizontal size={25} /> Volume</h2>
        <p className="volume-intro">Hardware gains</p>
        <div className="volume-gain-grid">
          {gainGroup('output', 'Output gain', ArrowUpFromLine)}
          {gainGroup('input', 'Input gain', ArrowDownToLine)}
        </div>
        <section className="plugin-volume-section" aria-labelledby="plugin-volume-title">
          <div><strong id="plugin-volume-title">Plugin volume</strong><small>Per-plugin gain is not available yet.</small></div>
          <div className="plugin-volume-sliders">
            {PLACEHOLDER_PLUGINS.map((plugin) => <label key={plugin}><span>{plugin}</span><input aria-label={`${plugin} volume unavailable`} type="range" min="0" max="100" value="100" disabled /><output>Coming soon</output></label>)}
          </div>
        </section>
        <p className="volume-message">{message}</p>
      </section>
    </div>
  );
}
