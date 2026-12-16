# Groovebox licence and acknowledgements

[Community code licence and earlier grants](COMMUNITY.md)

## Existing Terms and Credits

SPDX-License-Identifier: GPL-2.0-or-later

Trinity Labs licenses its original code in this repository under the GNU General Public License as published by the Free Software Foundation, either version 2 or (at your option) any later version. It is distributed without warranty. File-specific notices apply to the material they identify. Third-party code, linked libraries, artwork, recordings, models and prebuilt components retain their respective terms. [Full GPL version 2](GPL-2.0.txt)

## Dependencies and credits

Trinity’s recorder8 and sequencer8 engines use JUCE 7.0.12 for the standalone, LV2 and VST3 targets. JACK and ALSA provide device audio and MIDI. [recorder8 credits](../plugins/recorder8/COPYING/README.md) · [sequencer8 credits](../plugins/sequencer8/COPYING/README.md)

Claes Johanson created Surge. The Surge Synth Team, contributors and sound designers developed the instrument, presets and wavetables. Groovebox uses the Artemis OSC fork of Surge XT 1.3.4. Surge grants GPL-3.0-or-later and pins its own JUCE 7.0.12. Its DSP libraries, SDKs and content have additional terms. The register identifies each recursive source dependency and its licence evidence within that checkout. [Surge authors](../third_party/surge-xt/AUTHORS) · [Surge licence](../third_party/surge-xt/LICENSE) · [Dependency register](surge-dependencies.tsv)

The MIDI files under `data/` need source and redistribution records. User recordings, imported kits and third-party libraries retain their respective rights. [Factory data](../data)

## Web interface

The UI uses React, Lucide icons and the shared Artemis on-screen keyboard. It also uses the shared Waveforms components. Creato Display Black is by Anugrah Pasau, with “Creato Display” reserved under the SIL Open Font License 1.1. Vite copies the font and runtime package notices into the production UI. The lockfile also identifies development tools. [UI notices](../ui/public/THIRD-PARTY-NOTICES.txt) · [Dependency versions](../ui/package-lock.json)
