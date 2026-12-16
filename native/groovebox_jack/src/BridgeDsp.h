#pragma once

#include <algorithm>
#include <array>
#include <atomic>
#include <cstddef>
#include <cstdint>

namespace groovebox {

inline void copyAudio(const float* input, float* output, std::size_t frames) noexcept
{
    if (input == nullptr || output == nullptr)
        return;
    std::copy_n(input, frames, output);
}

struct MidiPacket {
    std::array<std::uint8_t, 3> bytes{};
    std::uint8_t size = 0;
};

template <std::size_t Capacity = 256>
class MidiQueue {
public:
    bool push(const std::uint8_t* data, std::size_t size) noexcept
    {
        if (data == nullptr || size == 0 || size > 3)
            return false;
        const auto write = writeIndex_.load(std::memory_order_relaxed);
        const auto next = (write + 1) % Capacity;
        if (next == readIndex_.load(std::memory_order_acquire))
            return false;
        MidiPacket packet;
        packet.size = static_cast<std::uint8_t>(size);
        std::copy_n(data, size, packet.bytes.begin());
        packets_[write] = packet;
        writeIndex_.store(next, std::memory_order_release);
        return true;
    }

    bool pop(MidiPacket& packet) noexcept
    {
        const auto read = readIndex_.load(std::memory_order_relaxed);
        if (read == writeIndex_.load(std::memory_order_acquire))
            return false;
        packet = packets_[read];
        readIndex_.store((read + 1) % Capacity, std::memory_order_release);
        return true;
    }

private:
    static_assert(Capacity > 1);
    std::array<MidiPacket, Capacity> packets_{};
    std::atomic_size_t readIndex_{0};
    std::atomic_size_t writeIndex_{0};
};

} // namespace groovebox
