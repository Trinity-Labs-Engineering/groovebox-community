# Groovebox

[Contributing](CONTRIBUTING.md) · [Software licence and exceptions](COPYING/COMMUNITY.md)

Groovebox is a recorder, drum sequencer, and software-synth controller for the
Trinity Labs Artemis. Its audio layer is a set of stereo audio/MIDI JUCE clients,
its launch and JACK graph layer is Python, and its 1560×720 touch UI is React in
a Chromium app-style kiosk window.

Groovebox includes working `recorder8` and `sequencer8` engines, their
Standalone/LV2/VST3 JUCE wrappers, dual Surge XT launch integration, JACK
routing, a browser-to-plugin OSC bridge, and the complete four-page control
surface.

## Repository layout

```text
audio_stack.py             Loading screen, process launcher, and JACK graph
backend/                   Local HTTP, OSC, MIDI-file, and library service
bin/                       Build, run, kill, UI, and test scripts
native/groovebox_jack/     Stereo audio bridge and JACK MIDI thru client
plugins/recorder8/         Standalone recorder8 Git submodule
plugins/sequencer8/        Standalone sequencer8 Git submodule
third_party/surge-xt/      Surge XT 1.3.4 Git submodule
ui/                        React/TypeScript/Vite application
tests/                     Python launcher and workflow tests
```

The recorder8 and sequencer8 engines are independent Trinity Labs repositories.
Groovebox pins them and the Artemis fork of Surge XT in [.gitmodules](.gitmodules).

Surge XT is based on upstream `release_xt_1.3.4` with the small Groovebox
standalone integration kept in `third_party/surge-xt`: per-process OSC input
and output ports can be supplied by the launcher, and a parameter-dump complete
message makes full headless state discovery deterministic.

## Requirements

The full audio stack requires Linux, CMake 3.22+, Ninja, a C++20 compiler,
Python 3.10+, Node 20+, npm, Chromium, JACK or PipeWire-JACK, Xvfb, and the
usual JUCE Linux audio/graphics development packages. `lame` is optional and
enables recorder MP3 export.

On an Arch-family x86_64 development machine or a Debian-based Raspberry Pi OS
target, run this once after cloning:

```sh
./main.sh init
```

It detects the local architecture, installs the build/runtime packages (including
`xvfb-run` for headless plug-in windows), and initialises all nested submodules.
Use `./main.sh init --dry-run` to see the package operation without changing the
machine.

On Debian-family systems, the base native dependencies are approximately:

```sh
sudo apt install build-essential cmake ninja-build python3 nodejs npm chromium alsa-utils \
  libasound2-dev libjack-jackd2-dev libfreetype-dev libfontconfig1-dev \
  libgl1-mesa-dev libx11-dev libxcomposite-dev libxcursor-dev libxext-dev \
  libxinerama-dev libxrandr-dev libwebkit2gtk-4.1-dev xvfb xauth lame
```

The initializer detects NodeSource-style `nodejs` packages that already bundle
and conflict with Debian's separate `npm` package, and omits the latter from the
APT transaction. Stock Debian/Raspberry Pi OS candidates still install both.

Surge XT has additional dependencies documented in its own README. Initialise
all external source after cloning with:

```sh
git submodule update --init --recursive
```

## Build

Build only the deployable React application, as specified by the top-level
workflow:

```sh
./main.sh build
```

Build and test the JACK bridge and two JUCE clients for the current machine:

```sh
./main.sh audio-build native
```

Set `JUCE_SOURCE_DIR=/path/to/JUCE` to reuse an existing JUCE checkout. When it
is unset, each plugin's CMake runner fetches JUCE 7.0.12. To cross-build for the
Debian OS Lite prototype, first sync its ARM64 development sysroot (the default
path is `/opt/pi-sysroot`) and install `aarch64-linux-gnu-gcc` and
`aarch64-linux-gnu-g++`. Then run:

```sh
GROOVEBOX_ARM64_SYSROOT=/path/to/debian-arm64-sysroot ./main.sh audio-build arm64
```

`GROOVEBOX_ARM64_SYSROOT` may be omitted when the sysroot is at
`/opt/pi-sysroot`; `ARM_SYSROOT` and `PI_SYSROOT` are accepted as fallbacks.
The target build deliberately does not run its compiled tests on the Arch host.
The sysroot must include the target development packages, notably
`libasound2-dev`, `libjack-jackd2-dev`, `libfontconfig1-dev`, `libfreetype-dev`,
`libx11-dev`, `libxext-dev`, `libxrandr-dev`, `libxinerama-dev`,
`libxcursor-dev`, and `libxi-dev`.
On an ARM64 host, the JUCE LV2 and VST3 manifest helpers run through the
sysroot's Debian dynamic loader so their manifests can be generated during the
cross build.

### Prototype-compatible ARM64 rebuild

The sysroot is the ABI contract: it must come from the running prototype, not
from the cross-build host. On the prototype, install the development packages
before syncing so its headers, linker scripts, and libraries are all captured:

```sh
sudo apt update
sudo apt install build-essential pkg-config libasound2-dev libjack-jackd2-dev \
  libfontconfig1-dev libfreetype-dev libgl1-mesa-dev libx11-dev \
  libxcomposite-dev libxcursor-dev libxext-dev libxi-dev libxinerama-dev \
  libxrandr-dev
```

The sync account must be allowed to run `sudo rsync` remotely. For a dedicated
`artemis` account, add the narrowly-scoped sudoers entry with
`sudo visudo -f /etc/sudoers.d/artemis-sysroot-sync`:

```sudoers
artemis ALL=(root) NOPASSWD: /usr/bin/rsync
```

From the development checkout, sync and build. The target test executables are
deliberately not run during this cross build:

```sh
src/houston/plugins/meter/scripts/sync-pi-sysroot.sh artemis@raspberrypi.local
cd src/groovebox
GROOVEBOX_ARM64_SYSROOT=/opt/pi-sysroot ./main.sh audio-build arm64
```

The build checks that both standalones request no newer GLIBC symbol than the
synced device libraries. To update the two prototype-bundle executables that
the launcher discovers, copy the resulting Standalone products to the workspace
root (adjust the workspace path if necessary):

```sh
install -m 755 plugins/recorder8/build-arm64/recorder8_artefacts/Release/Standalone/recorder8 ../../recorder8
install -m 755 plugins/sequencer8/build-arm64/sequencer8_artefacts/Release/Standalone/sequencer8 ../../sequencer8
```

To initialise Surge's own nested submodules and build its GUI Standalone target
too (the first build is large):

```sh
./main.sh audio-build native --with-surge
```

Set `GROOVEBOX_SURGE_XT_BIN` to use another compatible build in a non-standard
location. For deterministic dual-instance control, a normal run builds the
bundled Groovebox-enabled Standalone target automatically. An override must
either include the same environment-port integration or have equivalent OSC
input/output ports configured manually. Set `GROOVEBOX_AUTO_BUILD_SURGE=0` to
disable the automatic bundled build.

## Run

```sh
./main.sh run
```

The run sequence is:

1. Show the lightweight Python loading screen when a display is available.
2. Reuse the current JACK/PipeWire-JACK server, or start `jackd` at 48 kHz.
3. Launch the exact-name `groovebox` JACK bridge, `recorder8`, `sequencer8`,
   `surge-xt-1`, and `surge-xt-2`.
4. Start the local UI API and OSC bridge on `127.0.0.1:8765`.
5. Apply the saved JACK input/output selection and route input, sequencer8, and
   both Surge instances into Groovebox; route Groovebox through recorder8 and
   directly to the selected output; and route recorder playback there too.
6. Serve the Vite build and open Chromium at exactly 1560×720.

Click the audio chip at the top left of the UI to inspect client readiness and
switch between live JACK input/output devices. Applying a selection rewires the
graph immediately and saves it in `data/state/jack-devices.json` for the next
launch. This includes switching between the GP106 HDMI output and the Tascam
US-1x2 when both are exposed by JACK.

The status chip at the top right opens the Groovebox system menu. **Return to
Launchpad** asks the managed backend to stop the kiosk and every manifest-owned
audio process; Launchpad then restores storage and footswitch UART ownership.

Groovebox appears in qjackctl with this stable contract:

```text
inputs:  in_L  in_R  in_M
outputs: out_L out_R out_M
```

`in_L`/`in_R` sum the chosen device, sequencer8, and both Surge XT instances.
`out_L`/`out_R` feed recorder8 and the chosen output device. `in_M` accepts raw
JACK MIDI, `out_M` sends the same messages as a thru port, and the same messages
are dispatched to Groovebox's headless control path.

The MIDI tab in the audio panel selects the global receive channel (channel 1
by default) and displays the complete, vertically scrollable command map. The
thru port remains channel-transparent, while app commands, object loading,
sequencer triggering respond to the selected command channel. Surge 1 and
Surge 2 have independent Omni/1–16 input channels, note ranges, and ±4-octave
transposition on the Synth page. The command channel is saved in
`data/state/midi.json`; instrument routing and shared transport state live in
`data/state/performance.json`.

The generated, channel-less mapping is maintained at `data/midi/map.md`, using
Houston's `program: label` and `controller,value: label` format. PC `0..91`
covers sequencer/recorder transport, loop, record, overdub, metronomes, lane and
track selection, mute, clear, tempo, meter, rewind, global play/stop, per-view
bypass, and synth panic. Continuous controls use CC `2..11`. Dynamic object
loading is:

```text
CC 0,n  Load Kit creation index n
CC 1,n  Load Song creation index n
CC 12,n Load complete Scene creation index n
```

Environment configuration still takes precedence over the saved UI selection:

```sh
GROOVEBOX_CAPTURE_DEVICE=hw:Generic,0 \
GROOVEBOX_PLAYBACK_DEVICE=hw:NVidia,3 \
GROOVEBOX_CAPTURE_PORTS='system:capture_1,system:capture_2' \
GROOVEBOX_OUTPUT_PORTS='system:playback_1,system:playback_2' \
./main.sh run
```

Useful development switches:

- `GROOVEBOX_SKIP_SURGE=1` runs the recorder, sequencer, and JACK bridge without
  discovering, building, or launching Surge XT. Strict audio checks still apply
  to those three clients, so this also supports devices without Surge installed.
- `GROOVEBOX_AUDIO_STRICT=1` fails startup when the bridge, either plugin, or
  Surge is absent.
- `GROOVEBOX_SKIP_AUDIO_STACK=1` runs only the web UI.
- `GROOVEBOX_SKIP_ROUTING=1` launches clients without editing the JACK graph.
- `GROOVEBOX_UI_KIOSK=1` requests Chromium fullscreen kiosk mode; the default
  app window preserves the exact 1560×720 development footprint.
- `CHROMIUM_BIN=/path/to/chromium` overrides browser discovery.

Stop only processes recorded in Groovebox's PID manifests with:

```sh
./main.sh kill
```

## Artemis Launchpad integration

On the Artemis image, Groovebox is launched by Launchpad as a standard app.
Launchpad first verifies the managed JACK server and reapplies its canonical
UART route (both virtual loops active, physical inputs bypassed, Bus A/B
outputs), then starts Groovebox with the codec's logical channel order:

```text
left  = system:capture_2  / system:playback_2
right = system:capture_1  / system:playback_1
```

Runtime state and logs live below `GROOVEBOX_DATA_DIR`; factory kits, MIDI,
and samples are copied there once without replacing user files. The image
can provide the audio programs on `PATH` or set
`GROOVEBOX_RECORDER8_BIN`, `GROOVEBOX_SEQUENCER8_BIN`,
`GROOVEBOX_SURGE_XT_BIN`, and `GROOVEBOX_JACK_BRIDGE_BIN` explicitly.
Prototype source bundles may also place executable `recorder8` and `sequencer8`
files at the workspace root, beside `src`; the launcher discovers that layout
automatically. Prebuilt clients must target the device runtime (currently
Debian glibc 2.41 or older). Incompatible dynamic dependencies are reported and
the affected client is skipped so the bridge and Surge passthrough remain usable.

The three GUI-based audio programs run on private Xvfb displays by default, so
only Groovebox's Chromium control surface appears on the Artemis display. Each
Surge instance also gets an isolated runtime home: native JACK2 otherwise lets
the two processes contend for the same first-run patch database. The graph
router accepts both stable PipeWire-JACK names and JUCE's native JACK2
per-direction names (`recorder8.C.<pid>.<id>`, `sequencer8.P.<pid>.<id>`, and
`surge-xt.P.<pid>.<id>`).

### Persistent data and Launchpad archives

On Artemis, Groovebox uses `/data/artemis/houston/data/groovebox`, inside the
same tree that Launchpad's **Archive** and **Restore** controls manage for
Houston. This applies to Launchpad, `./main.sh run`, the standalone backend,
and the audio/UI/stop scripts. It does not use the USB transfer filesystem as
its working library. Startup refuses to write to `/data` on an Artemis whose
data partition is not mounted.

`GROOVEBOX_DATA_DIR` overrides the location. Otherwise Groovebox follows
`LAUNCHPAD_HOUSTON_DATA_DIR` / `HOUSTON_DATA_DIR`, then the configured Houston
root, and finally the standard Artemis path. Development machines without an
Artemis data partition keep using the checkout's `data` directory.

The first launch copies missing content from the checkout into persistent
storage, including existing kits, songs, scenes, media and settings. Existing
destination files win, and the original files remain intact. A migration marker
prevents later launches from resurrecting content deleted by the user or absent
from a restored backup. You can initialise the layout without launching audio:

```sh
python3 data_paths.py --prepare
```

Groovebox browser downloads (including original sample packs) go into
`downloads/`. Import a downloaded sound through a sequencer pad to copy it into
`samples/`, then **Save kit** to keep its assignments in `kits/`. Importing a
second sample with the same filename gives it a numbered filename, preserving
audio used by existing kits. Downloads made in Launchpad's separate browser
still follow Launchpad's download routing; importing those sounds into
Groovebox also copies them into `samples/`.

The archive contains `downloads/`, the sample and recording libraries, drum/synth MIDI,
patches, kits, songs and their track WAVs, scenes and their track WAVs/MIDI,
performance settings, and the UI profile. Saved objects use paths relative to
the Groovebox data directory; native audio clients receive resolved absolute
paths when an object is recalled. Older checkout-based and standard Artemis
absolute paths remain readable. Launchpad excludes `run/` (PIDs and live
telemetry) from both new archives and restoration of older archives.

Use **Save song**, **Save scene**, or **Export** to persist a recorder take;
unsaved audio held by recorder8 is not an archive. Save the Kit for its samples
and assignments, or a Scene for the complete setup. Return to Launchpad before
creating or restoring an archive, then load the restored Kit, Song or Scene
from Groovebox's Manager.

## recorder8

`recorder8` is an eight-destination stereo recorder. Every track supports
record, play, stop, loop, overdub, delete, trim, and movable-playhead seek,
independently or through all-track transport. Audio can be imported, saved as a
24-bit 48 kHz WAV, or transcoded to 192 kbps MP3 with LAME. The React recorder
page exposes all eight tracks and their shared touch transport, loop, overdub,
direct clip-edge trim, seek, clear, and export controls. Empty tracks stay
visually empty; completed recordings are exported locally to derive independent
left/right waveform previews from their real samples. Commands reach the JUCE
client over local OSC port `17801`.

The JACK callbacks never block behind OSC import/export work: both native
clients use non-blocking engine acquisition, and recorder arms pre-reserve five
minutes of stereo storage outside the render loop. This removes the mutex wait
and repeated allocator pressure which previously caused xruns when sequencer8,
recorder8, and both Surge instances ran together.

A Song stores up to eight labelled recorder tracks, a tag, BPM, bar count, and
time signature. Saving exports its occupied recorder tracks into the Song
hierarchy; loading restores all eight slots and musical timing. The Recorder UI
provides a BPM-accurate moving playhead and an audible accented metronome for
4/4, 3/4, 6/8, 5/4, and 7/8.

Its Program Change and Control Change contract is documented in
[`plugins/recorder8/docs/MIDI.md`](plugins/recorder8/docs/MIDI.md).

## sequencer8

`sequencer8` is an eight-lane sample instrument. Each lane has an assignable
MIDI note, stereo sample, mute state, and trim range, with four overlapping
voices. Its PPQ transport can import, create through live recording, audition,
play, stop, loop, seek, trim, delete, and export Standard MIDI Files. Sequence
playback is also emitted from the MIDI output for downstream instruments.

The sequencer page starts at 150 BPM with a useful drum pattern. It can load one
sample per lane, assign notes and mute lanes, edit up to eight bars at three
velocity levels, import/export Standard MIDI Files, and control record,
playback, looping, and tempo. Commands use local OSC port `17802`.

A Kit stores up to eight labelled sample slots and their MIDI notes. Kits can
be saved from the Sequencer whenever their labels, samples, or notes change,
loaded as one operation, and managed alongside Songs. The Sequencer playhead is
bar-aware and follows BPM, bar count, and time signature; its metronome is
rendered by the native engine rather than the browser.

Its Program Change and Control Change contract is documented in
[`plugins/sequencer8/docs/MIDI.md`](plugins/sequencer8/docs/MIDI.md).

## Control surface

The top navigation and each page-specific bottom control bar use Houston's
80-pixel footprint, 44-pixel minimum touch targets, and the Artemis display's
2.5rem bezel radius. Groovebox launches directly into Recorder. Its four
workspaces are:

- **Sequencer** — the persistent eight-lane sample/MIDI grid, Kit controls,
  recalled MIDI timing, touch tempo/meter steppers, and shared transport.
- **Recorder** — eight real stereo waveform lanes, touch-resizable clips,
  track inspector, Song controls, and export dialog.
- **Synth** — independently browsable factory, third-party, and uploaded patches
  for each Surge XT instance; eight assignable macro pots with useful filter and
  envelope defaults; independent MIDI channel and octave routing; a searchable,
  sectioned surface generated from every parameter and extended option reported
  by Surge; a two-octave keyboard; and a one-octave arbitrary-length piano roll.
  Notes can target either instance or both while patch and parameter edits remain
  isolated to the selected instance.
- **Manager** — separate drum MIDI, synth MIDI, recording, and synth-patch
  libraries with import, rename, duplicate, delete, and audition actions where
  supported, plus Kit, Song, and complete Scene collections. A Scene captures
  shared tempo/bypass state, the sequencer pattern and kit, both Surge patches,
  changed parameters, macro assignments and routing, plus all occupied recorder
  tracks. Loading from Manager or CC 12 restores the complete live setup.

The centre transport is global: play, rewind, and loop operate Sequencer,
Recorder, and Synth together at one tempo. Double-tap the Sequencer, Recorder,
or Synth navigation segment to bypass or re-enable that workspace without
removing it from the saved Scene.

The library is stored in `samples/`, `recordings/`, `midi/`, `synth-midi/`, and
`patches/` below the selected data root. The HTTP service is loopback-only
and validates filenames, file types, command names, and upload sizes before
touching that directory or forwarding OSC.

Surge control is headless OSC rather than GUI automation. The processes listen
on UDP 17901/17902 and report patch and parameter state to 17911/17912. The API
uses Surge's native `/patch/load`, `/q/all_params`, `/param/...`, `/mod/macro_*`, `/mnote`, and
`/allnotesoff` messages; floating-point parameters use Surge's normalised 0..1
representation and integer parameters retain their documented range.

## Tests

Run all fast C++ engine, Python launch/JACK/workflow, and React component tests:

```sh
./main.sh test
```

The native integration check is the audio build itself; it compiles the bridge,
Standalone JACK clients, and both LV2 and VST3 wrappers. `audio_stack.py
--dry-run` prints the clients it would launch without starting processes.

## Licence and acknowledgements

[Licence, credits and third-party terms](COPYING/README.md)
