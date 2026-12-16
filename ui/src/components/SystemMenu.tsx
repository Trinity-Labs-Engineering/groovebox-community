import { ArrowLeft, Radio, Settings2, SlidersHorizontal, X } from 'lucide-react';
import { useState } from 'react';
import * as api from '../lib/api';

interface SystemMenuProps {
  online: boolean;
  onAudioSetup: () => void;
  onVolume: () => void;
  onClose: () => void;
}

export function SystemMenu({ online, onAudioSetup, onVolume, onClose }: SystemMenuProps) {
  const [leaving, setLeaving] = useState(false);
  const [message, setMessage] = useState('Choose where to go next.');

  const leave = async () => {
    setLeaving(true);
    setMessage('Stopping Groovebox audio and returning to Launchpad…');
    try {
      const result = await api.exitGroovebox();
      if (!result.accepted) throw new Error(result.detail);
      setMessage(result.detail);
    } catch (error) {
      setMessage(error instanceof Error ? error.message : 'Could not return to Launchpad.');
      setLeaving(false);
    }
  };

  return (
    <div className="dialog-backdrop full-page-backdrop system-menu-backdrop" role="presentation">
      <section className="system-menu-dialog full-page-dialog" data-osk-persistent="true" data-osk-keep-controls="true" role="dialog" aria-modal="true" aria-labelledby="system-menu-title">
        <button data-osk-dismiss="true" className="dialog-close" aria-label="Close Groovebox menu" disabled={leaving} onClick={onClose}><X size={22} /></button>
        <span className="section-kicker">GROOVEBOX</span>
        <h2 id="system-menu-title">System menu</h2>
        <div className={`system-menu-status ${online ? 'online' : ''}`}><Radio size={18} /><span><strong>{online ? 'Audio stack connected' : 'Audio stack incomplete'}</strong><small>JACK, MIDI and application lifecycle</small></span></div>
        <div className="system-menu-actions">
          <button disabled={leaving} onClick={onAudioSetup}><Settings2 size={24} /><span><strong>Audio &amp; MIDI settings</strong><small>Inspect clients, ports and controller mapping</small></span></button>
          <button aria-label="Volume" disabled={leaving} onClick={onVolume}><SlidersHorizontal size={24} /><span><strong>Volume</strong><small>Set input and output hardware gains</small></span></button>
          <button className="return-launchpad" disabled={leaving} onClick={() => void leave()}><ArrowLeft size={24} /><span><strong>Return to Launchpad</strong><small>Stop Groovebox cleanly and restore Launchpad control</small></span></button>
        </div>
        <p className={leaving ? 'leaving' : ''}>{message}</p>
      </section>
    </div>
  );
}
