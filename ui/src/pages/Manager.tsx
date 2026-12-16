import { ChangeEvent, useEffect, useRef, useState } from 'react';
import { Copy, FileAudio, FileMusic, FolderOpen, ListMusic, Package, Pencil, Play, RefreshCw, Save, Trash2, Upload } from 'lucide-react';
import { BottomBar } from '../components/BottomBar';
import { ControlButton } from '../components/ControlButton';
import * as api from '../lib/api';
import type { Kit, LibraryItem, ManagerKind, Scene, Song } from '../types';

const labels: Record<ManagerKind, { title: string; singular: string; accept: string }> = {
  midi: { title: 'MIDI rolls', singular: 'MIDI roll', accept: '.mid,.midi' },
  'synth-midi': { title: 'Synth MIDI', singular: 'synth MIDI roll', accept: '.mid,.midi' },
  audio: { title: 'Recordings', singular: 'recording', accept: 'audio/*,.wav,.mp3,.flac' },
  patch: { title: 'Synth patches', singular: 'patch', accept: '.fxp,.fxb,.srg,.vstpreset' },
  kit: { title: 'Sample kits', singular: 'kit', accept: '' },
  song: { title: 'Songs', singular: 'song', accept: '' },
  scene: { title: 'Scenes', singular: 'scene', accept: '' },
};

function formatBytes(bytes: number) {
  if (bytes < 1024) return `${bytes} B`;
  if (bytes < 1024 * 1024) return `${Math.round(bytes / 1024)} KB`;
  return `${(bytes / 1024 / 1024).toFixed(1)} MB`;
}

export function Manager() {
  const [kind, setKind] = useState<ManagerKind>('midi');
  const [items, setItems] = useState<LibraryItem[]>([]);
  const [objects, setObjects] = useState<Array<Kit | Song | Scene>>([]);
  const [selectedId, setSelectedId] = useState('');
  const [renameValue, setRenameValue] = useState('');
  const [status, setStatus] = useState('Library ready');
  const [loading, setLoading] = useState(false);
  const [sceneName, setSceneName] = useState('Live Scene');
  const importInput = useRef<HTMLInputElement>(null);

  const selected = items.find((item) => item.id === selectedId) ?? null;

  const refresh = async (nextKind = kind) => {
    setLoading(true);
    try {
      let result: LibraryItem[];
      if (nextKind === 'kit') {
        const values = await api.listObjects('kit'); setObjects(values);
        result = values.map((item) => ({ id: item.id, name: item.name, extension: '.kit', size: item.samples.filter((sample) => sample.path).length, modified: Date.parse(item.updatedAt) / 1000 }));
      } else if (nextKind === 'song') {
        const values = await api.listObjects('song'); setObjects(values);
        result = values.map((item) => ({ id: item.id, name: item.name, extension: '.song', size: item.tracks.filter((track) => track.path).length, modified: Date.parse(item.updatedAt) / 1000 }));
      } else if (nextKind === 'scene') {
        const values = await api.listObjects('scene'); setObjects(values);
        result = values.map((item) => ({ id: item.id, name: item.name, extension: '.scene', size: 3, modified: Date.parse(item.updatedAt) / 1000 }));
      } else { result = await api.listLibrary(nextKind); setObjects([]); }
      setItems(result);
      setSelectedId((current) => result.some((item) => item.id === current) ? current : result[0]?.id ?? '');
      setStatus(`${result.length} ${labels[nextKind].title.toLowerCase()}`);
    } catch (error) {
      setItems([]);
      setSelectedId('');
      setStatus(error instanceof Error ? error.message : 'Library service unavailable');
    } finally {
      setLoading(false);
    }
  };

  useEffect(() => { void refresh(kind); }, [kind]);
  useEffect(() => { setRenameValue(selected?.name ?? ''); }, [selected?.id]);

  const action = async (name: 'rename' | 'duplicate' | 'delete' | 'play', item = selected) => {
    if (!item) return;
    try {
      const result = kind === 'kit' || kind === 'song' || kind === 'scene'
        ? await api.objectAction(kind, name === 'play' ? 'load' : name, item.id, renameValue)
        : await api.libraryAction(kind, name, item.id, { name: renameValue, track: 0 });
      if (name === 'play' && 'accepted' in result && result.accepted === false) {
        setStatus(String(result.detail ?? 'Patch playback is not available yet'));
        return;
      }
      setStatus(name === 'delete' ? `${item.name} deleted` : name === 'rename' ? `Renamed to ${renameValue}` : name === 'duplicate' ? `${item.name} duplicated` : `Playing ${item.name}`);
      if (name !== 'play') await refresh();
    } catch (error) {
      setStatus(error instanceof Error ? error.message : 'Library operation failed');
    }
  };

  const saveScene = async () => {
    try { const scene = await api.saveScene(sceneName); setStatus(`${scene.name} saved · MIDI CC 12 ${scene.midiIndex}`); await refresh('scene'); }
    catch (error) { setStatus(error instanceof Error ? error.message : 'Could not save scene'); }
  };

  const importFile = async (event: ChangeEvent<HTMLInputElement>) => {
    const file = event.target.files?.[0];
    if (!file) return;
    if (kind === 'kit' || kind === 'song' || kind === 'scene') return;
    try {
      await api.uploadLibrary(kind, file);
      setStatus(`${file.name} imported`);
      await refresh();
    } catch (error) {
      setStatus(error instanceof Error ? error.message : 'Import failed');
    }
    event.target.value = '';
  };

  return (
    <div className="page-layout manager-page">
      <div className="page-content manager-content">
        <aside className="library-types">
          <div className="title-stack">
            <span className="section-kicker">GROOVEBOX LIBRARY</span>
            <h1>Manager</h1>
          </div>
          {(['midi', 'synth-midi', 'audio', 'patch', 'kit', 'song', 'scene'] as ManagerKind[]).map((value) => (
            <button key={value} className={kind === value ? 'active' : ''} onClick={() => setKind(value)}>
              {value === 'midi' || value === 'synth-midi' ? <FileMusic size={22} /> : value === 'audio' ? <FileAudio size={22} /> : value === 'kit' ? <Package size={22} /> : value === 'song' ? <ListMusic size={22} /> : <Save size={22} />}
              <span><strong>{labels[value].title}</strong><small>{value === 'midi' ? 'Eight-lane drum patterns' : value === 'synth-midi' ? 'Pitched Surge piano rolls' : value === 'audio' ? 'WAV, MP3, and takes' : value === 'kit' ? 'Eight labelled sample slots' : value === 'song' ? 'Eight tracks and session tempo' : value === 'scene' ? 'Complete live Groovebox recall' : 'Surge XT sounds'}</small></span>
            </button>
          ))}
        </aside>

        <section className="library-browser">
          <div className="library-header">
            <div><span className="section-kicker">BROWSING</span><h2>{labels[kind].title}</h2></div>
            <button aria-label="Refresh library" onClick={() => void refresh()}><RefreshCw size={20} className={loading ? 'spin' : ''} /></button>
          </div>
          <div className="library-table" role="listbox" aria-label={labels[kind].title}>
            <div className="library-table-header"><span>Name</span><span>Type</span><span>Size</span><span>Modified</span></div>
            {items.length === 0 ? (
              <button className="empty-library" onClick={() => { if (kind !== 'kit' && kind !== 'song' && kind !== 'scene') importInput.current?.click(); }}>
                <FolderOpen size={38} />
                <strong>No {labels[kind].title.toLowerCase()} yet</strong>
                <span>{kind === 'kit' || kind === 'song' ? `Create one from the ${kind === 'kit' ? 'Sequencer' : 'Recorder'} page.` : kind === 'scene' ? 'Name and save the complete current setup below.' : `Tap to import your first ${labels[kind].singular}.`}</span>
              </button>
            ) : items.map((item) => (
              <button
                role="option"
                aria-selected={selectedId === item.id}
                key={item.id}
                className={`library-row ${selectedId === item.id ? 'selected' : ''}`}
                onClick={() => setSelectedId(item.id)}
                onDoubleClick={() => {
                  setSelectedId(item.id);
                  void action('play', item);
                }}
              >
                <span className="library-name">{kind === 'audio' ? <FileAudio size={18} /> : <FileMusic size={18} />}<strong>{item.name}</strong></span>
                <span>{item.extension.replace('.', '').toUpperCase()}</span>
                <span>{formatBytes(item.size)}</span>
                <span>{new Date(item.modified * 1000).toLocaleDateString()}</span>
              </button>
            ))}
          </div>
        </section>

        <aside className="library-inspector">
          <span className="section-kicker">SELECTED FILE</span>
          {selected ? (
            <>
              <span className="selected-file-icon">{kind === 'audio' ? <FileAudio size={34} /> : kind === 'midi' || kind === 'synth-midi' ? <FileMusic size={34} /> : <Save size={34} />}</span>
              <h2>{selected.name}</h2>
              <p>{selected.extension.replace('.', '').toUpperCase()} · {formatBytes(selected.size)}</p>
              <label>Display name<input aria-label="Rename selected file" value={renameValue} onChange={(event) => setRenameValue(event.target.value)} /></label>
              <button data-osk-dismiss="true" className="inspector-action" disabled={!renameValue.trim() || renameValue === selected.name} onClick={() => void action('rename')}><Pencil size={17} /> Apply name</button>
              <div className="file-facts"><span>Modified</span><strong>{new Date(selected.modified * 1000).toLocaleString()}</strong><span>Location</span><strong>Groovebox / {labels[kind].title}</strong>{kind === 'kit' || kind === 'song' || kind === 'scene' ? <><span>MIDI load</span><strong>CC {kind === 'kit' ? 0 : kind === 'song' ? 1 : 12} {(objects.find((item) => item.id === selected.id)?.midiIndex ?? 0)}</strong></> : null}</div>
            </>
          ) : (
            <div className="nothing-selected"><FolderOpen size={32} /><span>Select a file to see its details.</span></div>
          )}
        </aside>
      </div>

      <input ref={importInput} className="visually-hidden" type="file" accept={labels[kind].accept} onChange={(event) => void importFile(event)} />
      <BottomBar status={<>{status}</>}>
        {kind === 'scene' ? <><input className="synth-roll-name" aria-label="New scene name" value={sceneName} onChange={(event) => setSceneName(event.target.value)} /><ControlButton data-osk-dismiss="true" icon={<Save size={20} />} disabled={!sceneName.trim()} onClick={() => void saveScene()}>Save current scene</ControlButton></> : kind !== 'kit' && kind !== 'song' ? <ControlButton icon={<Upload size={20} />} onClick={() => importInput.current?.click()}>Import {labels[kind].singular}</ControlButton> : null}
        <span className="bottom-divider" />
        <ControlButton icon={<Play size={20} fill="currentColor" />} disabled={!selected} onClick={() => void action('play')}>Play</ControlButton>
        <ControlButton icon={<Copy size={20} />} disabled={!selected} onClick={() => void action('duplicate')}>Duplicate</ControlButton>
        <ControlButton icon={<Trash2 size={20} />} danger disabled={!selected} onClick={() => void action('delete')}>Delete</ControlButton>
      </BottomBar>
    </div>
  );
}
