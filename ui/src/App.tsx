import { useEffect, useState } from 'react';
import { OnScreenKeyboard } from '@artemis-os/on-screen-keyboard';
import { Navigation } from './components/Navigation';
import { AudioSetup } from './components/AudioSetup';
import { SystemMenu } from './components/SystemMenu';
import { VolumeControl } from './components/VolumeControl';
import { TransportProvider } from './components/TransportContext';
import * as api from './lib/api';
import { Manager } from './pages/Manager';
import { Recorder } from './pages/Recorder';
import { Sequencer } from './pages/Sequencer';
import { Pads, Arranger } from './pages/SequencerWorkspaces';
import { Synth } from './pages/Synth';
import type { Page } from './types';

export default function App() {
  const [page, setPage] = useState<Page>('recorder');
  const [online, setOnline] = useState(false);
  const [audioSetupOpen, setAudioSetupOpen] = useState(false);
  const [systemMenuOpen, setSystemMenuOpen] = useState(false);
  const [volumeOpen, setVolumeOpen] = useState(false);

  useEffect(() => {
    let active = true;
    const audioReady = api.jackStatus().then((jack) => jack.running && jack.bridgeReady && Object.values(jack.clients).every(Boolean));
    void Promise.all([api.health(), audioReady]).then(([controlReady, ready]) => {
      if (active) setOnline(controlReady && ready);
    }).catch(() => { if (active) setOnline(false); });
    return () => { active = false; };
  }, []);

  return (
    <TransportProvider>
      <div className="app-shell">
        <Navigation page={page} online={online} onNavigate={setPage} onAudioSetup={() => setAudioSetupOpen(true)} onOpenMenu={() => setSystemMenuOpen(true)} />
        <main className="app-main">
          <div aria-hidden={page !== 'sequencer'} className={page === 'sequencer' ? 'page-host active' : 'page-host'}><Sequencer active={page === 'sequencer'} /></div>
          <div aria-hidden={page !== 'pads'} className={page === 'pads' ? 'page-host active' : 'page-host'}><Pads active={page === 'pads'} /></div>
          <div aria-hidden={page !== 'arranger'} className={page === 'arranger' ? 'page-host active' : 'page-host'}><Arranger active={page === 'arranger'} /></div>
          <div aria-hidden={page !== 'recorder'} className={page === 'recorder' ? 'page-host active' : 'page-host'}><Recorder active={page === 'recorder'} /></div>
          <div aria-hidden={page !== 'synth'} className={page === 'synth' ? 'page-host active' : 'page-host'}><Synth active={page === 'synth'} /></div>
          <div aria-hidden={page !== 'manager'} className={page === 'manager' ? 'page-host active' : 'page-host'}><Manager /></div>
        </main>
        {audioSetupOpen ? <AudioSetup onClose={() => setAudioSetupOpen(false)} onStatusChange={setOnline} /> : null}
        {systemMenuOpen ? <SystemMenu online={online} onClose={() => setSystemMenuOpen(false)} onAudioSetup={() => { setSystemMenuOpen(false); setAudioSetupOpen(true); }} onVolume={() => { setSystemMenuOpen(false); setVolumeOpen(true); }} /> : null}
        {volumeOpen ? <VolumeControl onClose={() => setVolumeOpen(false)} /> : null}
      </div>
      <OnScreenKeyboard />
    </TransportProvider>
  );
}
