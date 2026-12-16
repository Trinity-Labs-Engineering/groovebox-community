import { useState } from 'react';
import { ChevronDown, Grid2X2, ListMusic, X, Circle, CircleDot, Disc3, FolderKanban, Piano, Play, Radio, Repeat2, SkipBack, Square, Waves } from 'lucide-react';
import { useTransport } from './TransportContext';
import type { Page } from '../types';

interface NavigationProps {
  page: Page;
  online: boolean;
  onNavigate: (page: Page) => void;
  onAudioSetup: () => void;
  onOpenMenu: () => void;
}

const destinations: Array<{ page: Page; label: string; icon: typeof Disc3 }> = [
  { page: 'sequencer', label: 'Sequencer', icon: Disc3 },
  { page: 'recorder', label: 'Recorder', icon: Waves },
  { page: 'synth', label: 'Synth', icon: Piano },
  { page: 'manager', label: 'Manager', icon: FolderKanban },
];

const sequencerDestinations: typeof destinations = [
  { page: 'pads', label: 'Pads', icon: Grid2X2 },
  { page: 'sequencer', label: 'Sequencer', icon: Disc3 },
  { page: 'arranger', label: 'Arranger', icon: ListMusic },
];
const isInstrument = (page: Page): page is 'sequencer' | 'recorder' | 'synth' =>
  page === 'sequencer' || page === 'recorder' || page === 'synth';

export function Navigation({ page, online, onNavigate, onAudioSetup, onOpenMenu }: NavigationProps) {
  const [pagesOpen, setPagesOpen] = useState(false);
  const current = [...destinations, ...sequencerDestinations].find((item) => item.page === page)!;
  const { states, trigger, performance, toggleBypass } = useTransport();
  const transport = isInstrument(page) ? states[page] : null;
  const pageButton = ({ page: destination, label, icon: Icon }: (typeof destinations)[number], group = false) => (
    <button key={destination} className={`nav-segment ${page === destination ? 'active' : ''} ${isInstrument(destination) && performance.bypassed[destination] ? 'bypassed' : ''}`} aria-current={page === destination ? 'page' : undefined} aria-label={group ? 'Sequencer workspaces' : label} title={isInstrument(destination) ? 'Double-tap to bypass / enable' : undefined} onClick={() => { onNavigate(destination); }} onDoubleClick={() => { if (isInstrument(destination)) toggleBypass(destination); }}>
      <Icon size={38} strokeWidth={1.8} /><span>{label}</span>
    </button>
  );
  return (
    <header className="top-navigation">
      <nav aria-label="Main navigation">
        <button className="brand-mark" aria-label="Configure audio devices" onClick={onAudioSetup}><CircleDot size={30} /></button>
        <button className="page-selector" aria-label="Choose workspace" aria-expanded={pagesOpen} onClick={() => setPagesOpen(!pagesOpen)}><current.icon size={30} /><span>{current.label}</span><ChevronDown size={22} /></button>
        <div id="page-actions" className="page-actions" aria-label={`${current.label} actions`} />
        <div className="global-transport" aria-label="Transport controls">
          <button disabled={page === 'pads' || page === 'arranger'} aria-label="Return to beginning" onClick={() => trigger(page, 'rewind')}><SkipBack size={23} fill="currentColor" /></button>
          <button disabled={page === 'pads' || page === 'arranger'} aria-label={performance.playing ? 'Stop playback' : 'Start playback'} className={performance.playing ? 'playing' : ''} onClick={() => trigger(page, 'play')}>{performance.playing ? <Square size={21} fill="currentColor" /> : <Play size={23} fill="currentColor" />}</button>
          <button aria-label="Record arm" className={transport?.recording ? 'recording' : ''} disabled={!transport} onClick={() => trigger(page, 'record')}><Circle size={21} fill="currentColor" /></button>
          <button disabled={page === 'pads' || page === 'arranger'} aria-label="Toggle loop mode" className={performance.looping ? 'looping' : ''} onClick={() => trigger(page, 'loop')}><Repeat2 size={23} /></button>
        </div>
        <button className={`audio-link-button ${online ? 'online' : ''}`} aria-label="Open Groovebox menu" title={online ? 'Groovebox menu · audio linked' : 'Groovebox menu · audio unavailable'} onClick={onOpenMenu}><Radio size={26} /></button>
      </nav>
      {pagesOpen ? <div className="workspace-backdrop" onClick={() => setPagesOpen(false)}><section className="workspace-picker" data-osk-persistent="true" data-osk-keep-controls="true" role="dialog" aria-label="Choose workspace" onClick={(event) => event.stopPropagation()}><div className="workspace-picker-heading"><span>Workspaces</span><button aria-label="Close workspace chooser" onClick={() => setPagesOpen(false)}><X /></button></div><div className="workspace-options">{destinations.map((item) => pageButton(item, item.page === 'sequencer'))}</div><div className="workspace-subheading">Sequencer</div><div className="workspace-options sequencer-workspaces">{sequencerDestinations.map((item) => pageButton(item))}</div><p>Choose a workspace. Double-tap its tile to bypass or enable it.</p><button className="workspace-done" onClick={() => setPagesOpen(false)}>Done</button></section></div> : null}
    </header>
  );
}
