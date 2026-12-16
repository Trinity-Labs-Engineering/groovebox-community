import { SwipeSelect } from '../components/SwipeSelect';
import { X } from 'lucide-react';
import { TimingControls } from '../components/TimingControls';
import { useCallback, useEffect, useMemo, useRef, useState, type PointerEvent as ReactPointerEvent } from 'react';
import { StereoWaveform, type WaveformEnvelopePoint } from '@artemis-os/waveforms';
import { Circle, Download, Eraser, FolderOpen, Layers3, Repeat2, Save } from 'lucide-react';
import { PageActions } from '../components/PageActions';
import { BottomBar } from '../components/BottomBar';
import { ControlButton } from '../components/ControlButton';
import { usePageTransport, useTransport } from '../components/TransportContext';
import * as api from '../lib/api';
import type { RecorderState, Song, TimeSignature } from '../types';

interface TrackState {
  label: string;
  playing: boolean;
  recording: boolean;
  overdubbing: boolean;
  looping: boolean;
  occupied: boolean;
  left: WaveformEnvelopePoint[];
  right: WaveformEnvelopePoint[];
  playhead: number;
  trimStart: number;
  trimEnd: number;
}

const emptyTrack = (index = 0): TrackState => ({
  label: `Track ${index + 1}`,
  playing: false,
  recording: false,
  overdubbing: false,
  looping: false,
  occupied: false,
  left: [],
  right: [],
  playhead: 0,
  trimStart: 0,
  trimEnd: 100,
});

export function Recorder({ active = false }: { active?: boolean }) {
  const { performance: shared, setTempo } = useTransport();
  const bpm = shared.bpm;
  const [tracks, setTracks] = useState<TrackState[]>(Array.from({ length: 8 }, (_, index) => emptyTrack(index)));
  const [selected, setSelected] = useState(0);
  const [trackPage, setTrackPage] = useState<0 | 1>(0);
  const [playhead, setPlayhead] = useState(0);
  const [recordArmed, setRecordArmed] = useState(false);
  const [telemetryOnline, setTelemetryOnline] = useState(false);
  const [status, setStatus] = useState('Track 1 ready for stereo capture');
  const [timingOpen, setTimingOpen] = useState(false);
  const [songOpen, setSongOpen] = useState(false);
  const [exportOpen, setExportOpen] = useState(false);
  const [exportName, setExportName] = useState('Groovebox Take');
  const [exportFormat, setExportFormat] = useState<'wav' | 'mp3'>('wav');
  const [songs, setSongs] = useState<Song[]>([]);
  const [songId, setSongId] = useState('');
  const [songName, setSongName] = useState('Session 01');
  const [tag, setTag] = useState('');
  const [bars, setBars] = useState(1);
  const [timeSignature, setTimeSignature] = useState<TimeSignature>({ numerator: 4, denominator: 4 });
  const [metronome, setMetronome] = useState(false);
  const laneRefs = useRef<Array<HTMLDivElement | null>>([]);
  const previewsInFlight = useRef(new Set<number>());
  const previewsAttempted = useRef(new Set<number>());
  const sceneGeneration = useRef(shared.sceneRevision);

  const selectedTrack = tracks[selected];
  const visibleTracks = useMemo(
    () => tracks.slice(trackPage * 4, trackPage * 4 + 4).map((track, offset) => ({ track, index: trackPage * 4 + offset })),
    [trackPage, tracks],
  );
  const transportActive = (shared.playing && !shared.bypassed.recorder)
    || tracks.some((track) => track.playing || track.recording || track.overdubbing);
  const loopingActive = tracks.some((track) => track.looping);
  const duration = bars * timeSignature.numerator * (60 / Math.max(1, bpm)) * (4 / timeSignature.denominator);
  const persistedTracks = useMemo(() => tracks.map((track) => ({
    label: track.label,
    looping: track.looping,
    occupied: track.occupied,
    trimStart: track.trimStart,
    trimEnd: track.trimEnd,
  })), [tracks]);
  const persistedTracksKey = JSON.stringify(persistedTracks);

  const reportError = useCallback((error: unknown) => {
    setStatus(error instanceof Error ? error.message : 'Audio service unavailable');
  }, []);
  const updateTrack = useCallback((track: number, patch: Partial<TrackState>) => {
    setTracks((current) => current.map((item, index) => index === track ? { ...item, ...patch } : item));
  }, []);
  const command = useCallback((name: string, args: number[]) => {
    void api.rpc('recorder', name, args).catch(reportError);
  }, [reportError]);
  const refreshPreview = useCallback(async (track: number, announce = true) => {
    if (previewsInFlight.current.has(track)) return;
    previewsInFlight.current.add(track);
    try {
      const preview = await api.recorderPreview(track);
      updateTrack(track, { occupied: preview.occupied, left: preview.left, right: preview.right });
      if (announce) {
        setStatus(preview.occupied
          ? `Stereo waveform captured on track ${track + 1}`
          : `Track ${track + 1} contains no recorded signal`);
      }
    } catch (error) {
      if (announce) reportError(error);
    } finally {
      previewsInFlight.current.delete(track);
    }
  }, [reportError, updateTrack]);
  const applyRecorderState = useCallback((state: RecorderState) => {
    setTelemetryOnline(state.ready);
    setSelected(state.transport.selected_track_index);
    setTracks((current) => current.map((track, index) => {
      const telemetry = state.tracks[index];
      if (!telemetry) return track;
      return {
        ...track,
        playing: telemetry.playing,
        recording: telemetry.recording,
        overdubbing: telemetry.overdubbing,
        looping: telemetry.looping,
        occupied: telemetry.has_audio,
        playhead: telemetry.playhead_ratio,
        trimStart: telemetry.trim_start_ratio * 100,
        trimEnd: telemetry.trim_end_ratio * 100,
        left: !telemetry.has_audio ? [] : telemetry.waveform_left.length ? telemetry.waveform_left : track.left,
        right: !telemetry.has_audio ? [] : telemetry.waveform_right.length ? telemetry.waveform_right : track.right,
      };
    }));
    const selectedTelemetry = state.tracks[state.transport.selected_track_index];
    if (selectedTelemetry) setPlayhead(selectedTelemetry.playhead_ratio * 100);
  }, []);

  useEffect(() => {
    void api.listObjects('song').then(setSongs).catch(() => undefined);
  }, []);
  useEffect(() => {
    const timer = window.setTimeout(() => {
      void api.updatePerformanceComponent('recorder', { songName, songId, tag, bars, timeSignature, tracks: persistedTracks }).catch(() => undefined);
    }, 400);
    return () => window.clearTimeout(timer);
  }, [songName, songId, tag, bars, timeSignature, persistedTracksKey]);
  useEffect(() => {
    void api.rpc('recorder', 'record_limit', [duration]).catch(reportError);
  }, [duration, reportError]);
  useEffect(() => {
    let cancelled = false;
    const poll = () => {
      void api.recorderState().then((state) => {
        if (!cancelled) applyRecorderState(state);
      }).catch(() => {
        if (!cancelled) setTelemetryOnline(false);
      });
    };
    poll();
    const timer = window.setInterval(poll, 160);
    return () => {
      cancelled = true;
      window.clearInterval(timer);
    };
  }, [applyRecorderState]);
  useEffect(() => {
    visibleTracks.forEach(({ track, index }) => {
      if (track.occupied && !track.recording && !track.overdubbing && !track.left.length && !previewsAttempted.current.has(index)) {
        previewsAttempted.current.add(index);
        void refreshPreview(index, false);
      }
    });
  }, [refreshPreview, visibleTracks]);
  useEffect(() => {
    setTrackPage(selected < 4 ? 0 : 1);
  }, [selected]);
  useEffect(() => {
    if (sceneGeneration.current === shared.sceneRevision) return;
    sceneGeneration.current = shared.sceneRevision;
    const value = shared.components.recorder;
    if (!value) return;
    setSongName(String(value.songName ?? value.name ?? 'Scene Session'));
    setSongId(String(value.songId ?? ''));
    setTag(String(value.tag ?? ''));
    setBars(Number(value.bars ?? 4));
    if (value.timeSignature) setTimeSignature(value.timeSignature as TimeSignature);
    const sceneTracks = value.tracks;
    if (Array.isArray(sceneTracks)) {
      setTracks(Array.from({ length: 8 }, (_, index) => ({
        ...emptyTrack(index),
        ...(sceneTracks[index] && typeof sceneTracks[index] === 'object' ? sceneTracks[index] as Partial<TrackState> : {}),
        left: [],
        right: [],
        playhead: 0,
      })));
      previewsAttempted.current.clear();
    }
  }, [shared.sceneRevision, shared.components]);

  const stopTransport = () => {
    const captured = tracks.flatMap((track, index) => track.recording || track.overdubbing ? [index] : []);
    setTracks((current) => current.map((track) => ({ ...track, playing: false, recording: false, overdubbing: false })));
    command('stop_all', []);
    setStatus('Transport stopped');
    for (const track of captured) window.setTimeout(() => void refreshPreview(track), 180);
  };
  const startTransport = () => {
    if (playhead >= 100) setPlayhead(0);
    if (recordArmed) {
      updateTrack(selected, {
        recording: !selectedTrack.occupied,
        overdubbing: selectedTrack.occupied,
        playing: selectedTrack.occupied,
      });
      setStatus(`${selectedTrack.occupied ? 'Overdubbing' : 'Recording'} groovebox stereo mix into track ${selected + 1} · ${bars} bar take`);
      void (async () => {
        try {
          await api.rpc('recorder', 'record_limit', [duration]);
          await api.rpc('recorder', 'seek', [selected, playhead >= 100 ? 0 : playhead / 100]);
          await api.rpc('recorder', 'capture_toggle', [selected]);
        } catch (error) {
          reportError(error);
        }
      })();
    } else {
      setTracks((current) => current.map((track) => ({ ...track, playing: track.occupied })));
      command('play_all', []);
      setStatus('Playing all occupied tracks');
    }
  };
  const changeTempo = (value: number) => {
    setTempo(Number.isFinite(value) ? Math.max(20, value) : 120);
  };
  const changeSignature = (numerator: number, denominator: number) => {
    const next = { numerator: Math.max(2, numerator), denominator: Math.max(2, denominator) };
    setTimeSignature(next);
    command('time_signature', [next.numerator, next.denominator]);
  };
  const seekTimeline = (value: number) => {
    const next = Math.max(0, Math.min(100, value));
    setPlayhead(next);
    setTracks((current) => current.map((track) => ({ ...track, playhead: next / 100 })));
    for (let track = 0; track < 8; track += 1) command('seek', [track, next / 100]);
  };

  usePageTransport('recorder', {
    playing: transportActive,
    recording: recordArmed || tracks.some((track) => track.recording || track.overdubbing),
    looping: loopingActive,
  }, (action) => {
    if (action === 'rewind') {
      seekTimeline(0);
      setStatus('Returned to beginning');
    } else if (action === 'play') {
      if (transportActive) stopTransport(); else startTransport();
    } else if (action === 'record') {
      setRecordArmed((value) => !value);
      setStatus(recordArmed ? 'Record disarmed' : `Track ${selected + 1} record armed`);
    } else {
      const next = !loopingActive;
      setTracks((current) => current.map((track) => ({ ...track, looping: next })));
      command('loop_all', [next ? 1 : 0]);
    }
  });

  const selectTrack = (index: number) => {
    setSelected(index);
    command('select', [index]);
    setStatus(`Track ${index + 1} selected`);
  };
  const loadSong = async (id: string) => {
    if (!id) return;
    try {
      const song = await api.objectAction('song', 'load', id) as Song;
      previewsInFlight.current.clear();
      previewsAttempted.current.clear();
      setSongId(song.id);
      setSongName(song.name);
      setTag(song.tag);
      setTempo(song.bpm);
      setBars(song.bars);
      setTimeSignature(song.timeSignature);
      seekTimeline(0);
      setTracks(Array.from({ length: 8 }, (_, index) => ({
        ...emptyTrack(index),
        label: song.tracks[index]?.label ?? `Track ${index + 1}`,
        occupied: Boolean(song.tracks[index]?.path),
      })));
      song.tracks.forEach((track, index) => {
        if (track.path) window.setTimeout(() => void refreshPreview(index, false), 200 + index * 60);
      });
      setStatus(`${song.name} loaded · ${song.bpm} BPM`);
    } catch (error) {
      reportError(error);
    }
  };
  const saveCurrentSong = async () => {
    try {
      const song = await api.saveSong(songName, tag, bpm, bars, timeSignature, tracks.map((track) => ({
        label: track.label,
        path: '',
        occupied: track.occupied,
      })));
      setSongs((current) => [...current, song]);
      setSongId(song.id);
      setStatus(`${song.name} saved as Song ${song.midiIndex}`);
    } catch (error) {
      reportError(error);
    }
  };
  const exportTake = async () => {
    try {
      await api.exportRecording(selected, exportName, exportFormat);
      setExportOpen(false);
      setStatus(`${exportName}.${exportFormat} queued for export`);
    } catch (error) {
      reportError(error);
    }
  };
  const resizeClip = (event: ReactPointerEvent<HTMLButtonElement>, track: number, edge: 'start' | 'end') => {
    event.stopPropagation();
    if (event.type === 'pointerdown') event.currentTarget.setPointerCapture?.(event.pointerId);
    if (event.type === 'pointermove' && event.currentTarget.hasPointerCapture && !event.currentTarget.hasPointerCapture(event.pointerId)) return;
    const lane = laneRefs.current[track];
    if (!lane) return;
    const bounds = lane.getBoundingClientRect();
    const percent = Math.max(0, Math.min(100, (event.clientX - bounds.left - 10) / Math.max(1, bounds.width - 20) * 100));
    const item = tracks[track];
    const start = edge === 'start' ? Math.min(percent, item.trimEnd - 1) : item.trimStart;
    const end = edge === 'end' ? Math.max(percent, item.trimStart + 1) : item.trimEnd;
    updateTrack(track, { trimStart: start, trimEnd: end });
    if (event.type === 'pointerup') command('trim', [track, start / 100, end / 100]);
  };

  return (
    <div className="page-layout recorder-page">
      <div className="page-content recorder-content">
        <section className="recorder-main">
          <div className="recorder-timeline">
            <span className="section-kicker">8-TRACK STEREO RECORDER</span>
            <input
              aria-label="Recorder timeline"
              type="range"
              min="0"
              max="100"
              value={playhead}
              onChange={(event) => seekTimeline(Number(event.target.value))}
              onWheel={(event) => {
                event.preventDefault();
                seekTimeline(playhead + (event.deltaY > 0 ? 2 : -2));
              }}
            />
            <output>{Math.min(bars, Math.floor(playhead / 100 * bars) + 1)}.1 · {(playhead / 100 * duration).toFixed(2)}s</output>
          </div>
          <div className="track-stack" data-track-page={trackPage + 1}>
            {visibleTracks.map(({ track, index }) => (
              <div
                role="button"
                tabIndex={0}
                aria-label={`Select track ${index + 1}`}
                key={index}
                className={`track-row ${selected === index ? 'selected' : ''} ${track.recording || track.overdubbing ? 'recording' : ''}`}
                onClick={() => selectTrack(index)}
                onKeyDown={(event) => {
                  if (event.key === 'Enter' || event.key === ' ') selectTrack(index);
                }}
              >
                <span className="track-number">{String(index + 1).padStart(2, '0')}</span>
                <span className="track-meta">
                  <strong>{track.label}</strong>
                  <small>{track.recording ? 'CAPTURING L + R' : track.overdubbing ? 'OVERDUBBING L + R' : track.playing ? 'PLAYING' : track.occupied ? 'Stereo · 48 kHz' : 'Empty stereo track'}</small>
                </span>
                <div className="track-audio-lane" ref={(node) => { laneRefs.current[index] = node; }}>
                  <StereoWaveform
                    left={track.left}
                    right={track.right}
                    playhead={track.playhead}
                    emptyLabel={track.recording || track.overdubbing ? 'Capturing stereo input' : track.occupied ? 'Loading stereo waveform' : 'Empty stereo track'}
                  />
                  {track.occupied ? (
                    <>
                      <span className="trim-shade start" style={{ width: `calc((100% - 20px) * ${track.trimStart / 100})` }} />
                      <span className="trim-shade end" style={{ left: `calc(10px + (100% - 20px) * ${track.trimEnd / 100})` }} />
                      <button
                        className="clip-handle start"
                        style={{ left: `calc(10px + (100% - 20px) * ${track.trimStart / 100})` }}
                        aria-label={`Trim track ${index + 1} start`}
                        onClick={(event) => event.stopPropagation()}
                        onPointerDown={(event) => resizeClip(event, index, 'start')}
                        onPointerMove={(event) => resizeClip(event, index, 'start')}
                        onPointerUp={(event) => resizeClip(event, index, 'start')}
                      />
                      <button
                        className="clip-handle end"
                        style={{ left: `calc(10px + (100% - 20px) * ${track.trimEnd / 100})` }}
                        aria-label={`Trim track ${index + 1} end`}
                        onClick={(event) => event.stopPropagation()}
                        onPointerDown={(event) => resizeClip(event, index, 'end')}
                        onPointerMove={(event) => resizeClip(event, index, 'end')}
                        onPointerUp={(event) => resizeClip(event, index, 'end')}
                      />
                    </>
                  ) : null}
                </div>
                <span className="track-flags">
                  {track.looping ? <Repeat2 size={17} /> : null}
                  {track.recording || track.overdubbing ? <Circle size={13} fill="currentColor" /> : null}
                </span>
              </div>
            ))}
          </div>
        </section>
      </div>
      <PageActions active={active}>        <ControlButton icon={<Layers3 size={22} />} compact active={selectedTrack.overdubbing} disabled={!selectedTrack.occupied} onClick={() => { const next = !selectedTrack.overdubbing; updateTrack(selected, { overdubbing: next, playing: next, recording: false }); command('overdub', [selected, next ? 1 : 0]); }}>Overdub</ControlButton>
        <ControlButton icon={<Download size={22} />} compact disabled={!selectedTrack.occupied} onClick={() => setExportOpen(true)}>Export</ControlButton>
        <ControlButton icon={<Eraser size={22} />} compact disabled={!selectedTrack.occupied} onClick={() => { updateTrack(selected, emptyTrack(selected)); command('clear', [selected]); setStatus(`Track ${selected + 1} deleted`); }}>Clear</ControlButton></PageActions>
      <BottomBar page="recorder" status={<><span className={`transport-light ${transportActive ? 'playing' : ''} ${tracks.some((track) => track.recording || track.overdubbing) ? 'recording' : ''}`} /> {telemetryOnline ? status : `${status} · waiting for waveforms`}</>}>
        <div className="track-page-toggle" role="group" aria-label="Recorder track page">
          <span>Tracks</span>
          <button type="button" className={trackPage === 0 ? 'active' : ''} aria-pressed={trackPage === 0} onClick={() => setTrackPage(0)}>1–4</button>
          <button type="button" className={trackPage === 1 ? 'active' : ''} aria-pressed={trackPage === 1} onClick={() => setTrackPage(1)}>5–8</button>
        </div>

        <button className="sequencer-value-tile" aria-label="Edit recorder tempo" onClick={() => setTimingOpen(true)}><strong>{bpm}</strong><small>BPM</small></button>
        <button className="sequencer-value-tile" aria-label="Edit recorder meter" onClick={() => setTimingOpen(true)}><strong>{timeSignature.numerator}/{timeSignature.denominator}</strong><small>Meter</small></button>
        <label className="recording-length-field"><span>Take length</span><select aria-label="Recorder length" value={bars} onChange={(event) => setBars(Number(event.target.value))}>{[1, 2, 4, 8].map((value) => <option key={value} value={value}>{value} bar{value > 1 ? 's' : ''}</option>)}</select></label>
        <button className="sequencer-value-tile" aria-label="Song settings" onClick={() => setSongOpen(true)}><strong>{songName}</strong><small>Song · load & save</small></button>
      </BottomBar>
      {timingOpen ? <div className="dialog-backdrop"><section className="export-dialog recorder-timing-dialog" data-osk-persistent="true" data-osk-keep-controls="true" role="dialog" aria-modal="true" aria-labelledby="timing-title"><button data-osk-dismiss="true" className="dialog-close" aria-label="Close timing dialog" onClick={() => setTimingOpen(false)}><X /></button><h2 id="timing-title">Tempo &amp; meter</h2>
        <TimingControls recorder bpm={bpm} signature={timeSignature} click={metronome} onTempo={changeTempo} onSignature={changeSignature} onClick={() => { const next = !metronome; setMetronome(next); command('metronome', [next ? 1 : 0]); }} />
        <div className="dialog-actions"><button data-osk-dismiss="true" className="primary" onClick={() => setTimingOpen(false)}>Done</button></div></section></div> : null}
      {songOpen ? <div className="dialog-backdrop"><section className="export-dialog" data-osk-persistent="true" data-osk-keep-controls="true" role="dialog" aria-modal="true" aria-labelledby="song-title"><button data-osk-dismiss="true" className="dialog-close" aria-label="Close song dialog" onClick={() => setSongOpen(false)}><X /></button><h2 id="song-title">Song settings</h2>        <label className="recorder-song-field"><span>Song</span><input aria-label="Song name" value={songName} onChange={(event) => setSongName(event.target.value)} /></label>
        <div className="recorder-song-select"><FolderOpen size={17} /><SwipeSelect label="Current song" value={songId} options={songs.map((song) => ({ value: song.id, label: song.name }))} onChange={(value) => void loadSong(value)} /></div>
        <ControlButton icon={<Save size={22} />} compact onClick={() => void saveCurrentSong()}>Save song</ControlButton>
        <div className="dialog-actions"><button data-osk-dismiss="true" className="primary" onClick={() => setSongOpen(false)}>Done</button></div></section></div> : null}
      {exportOpen ? <div className="dialog-backdrop" role="presentation" onMouseDown={() => setExportOpen(false)}><section className="export-dialog" data-osk-persistent="true" data-osk-keep-controls="true" role="dialog" aria-modal="true" aria-labelledby="export-title" onMouseDown={(event) => event.stopPropagation()}><button data-osk-dismiss="true" className="dialog-close" aria-label="Close export dialog" onClick={() => setExportOpen(false)}><X /></button><span className="section-kicker">SHARE A RECORDING</span><h2 id="export-title">Export track {selected + 1}</h2><label>File name<input aria-label="Export file name" value={exportName} onChange={(event) => setExportName(event.target.value)} /></label><div className="format-choice" role="group" aria-label="Export format"><button className={exportFormat === 'wav' ? 'active' : ''} onClick={() => setExportFormat('wav')}><strong>WAV</strong><small>48 kHz · 24 bit</small></button><button className={exportFormat === 'mp3' ? 'active' : ''} onClick={() => setExportFormat('mp3')}><strong>MP3</strong><small>192 kbps</small></button></div><div className="dialog-actions"><button data-osk-dismiss="true" onClick={() => setExportOpen(false)}>Cancel</button><button data-osk-dismiss="true" className="primary" onClick={() => void exportTake()}>Export recording</button></div></section></div> : null}
    </div>
  );
}
