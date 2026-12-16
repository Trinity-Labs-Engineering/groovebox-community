#include "BridgeDsp.h"

#include <array>
int main()
{
    constexpr std::array<float, 5> input{-0.75f, -0.25f, 0.0f, 0.5f, 1.0f};
    std::array<float, input.size()> output{};
    groovebox::copyAudio(input.data(), output.data(), input.size());
    if (output != input) return 1;

    groovebox::copyAudio(nullptr, output.data(), output.size());
    if (output != input) return 2;

    groovebox::MidiQueue<3> queue;
    constexpr std::array<std::uint8_t, 3> noteOn{0x90, 60, 110};
    constexpr std::array<std::uint8_t, 3> control{0xb0, 20, 127};
    if (!queue.push(noteOn.data(), noteOn.size())) return 3;
    if (!queue.push(control.data(), control.size())) return 4;
    if (queue.push(noteOn.data(), noteOn.size())) return 5;
    groovebox::MidiPacket packet;
    if (!queue.pop(packet) || packet.bytes != noteOn) return 6;
    if (!queue.pop(packet) || packet.bytes != control) return 7;
    if (queue.pop(packet)) return 8;
    return 0;
}
