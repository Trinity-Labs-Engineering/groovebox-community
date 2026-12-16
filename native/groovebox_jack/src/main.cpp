#include "BridgeDsp.h"

#include <jack/jack.h>
#include <jack/midiport.h>

#include <arpa/inet.h>
#include <sys/socket.h>
#include <unistd.h>

#include <array>
#include <atomic>
#include <chrono>
#include <csignal>
#include <cstdlib>
#include <cstdint>
#include <iostream>
#include <string_view>
#include <thread>
#include <vector>

namespace {

std::atomic_bool running{true};

class OscMidiSender {
public:
    OscMidiSender()
    {
        socket_ = ::socket(AF_INET, SOCK_DGRAM | SOCK_CLOEXEC, 0);
        destination_.sin_family = AF_INET;
        destination_.sin_addr.s_addr = htonl(INADDR_LOOPBACK);
        const char* configured = std::getenv("GROOVEBOX_MIDI_DISPATCH_OSC_PORT");
        const auto port = configured == nullptr ? 17800 : std::strtol(configured, nullptr, 10);
        destination_.sin_port = htons(static_cast<std::uint16_t>(port > 0 && port <= 65535 ? port : 17800));
    }

    ~OscMidiSender()
    {
        if (socket_ >= 0)
            ::close(socket_);
    }

    void send(const groovebox::MidiPacket& packet) const noexcept
    {
        if (socket_ < 0)
            return;
        std::vector<std::uint8_t> message;
        appendString(message, "/groovebox/midi");
        appendString(message, ",iiii");
        appendInt(message, packet.size);
        for (std::size_t index = 0; index < 3; ++index)
            appendInt(message, packet.bytes[index]);
        ::sendto(socket_, message.data(), message.size(), MSG_DONTWAIT,
                 reinterpret_cast<const sockaddr*>(&destination_), sizeof(destination_));
    }

private:
    static void appendString(std::vector<std::uint8_t>& output, std::string_view value)
    {
        output.insert(output.end(), value.begin(), value.end());
        output.push_back(0);
        while (output.size() % 4 != 0)
            output.push_back(0);
    }

    static void appendInt(std::vector<std::uint8_t>& output, std::uint32_t value)
    {
        value = htonl(value);
        const auto* bytes = reinterpret_cast<const std::uint8_t*>(&value);
        output.insert(output.end(), bytes, bytes + sizeof(value));
    }

    int socket_ = -1;
    sockaddr_in destination_{};
};

struct BridgeClient {
    jack_client_t* client = nullptr;
    jack_port_t* inputLeft = nullptr;
    jack_port_t* inputRight = nullptr;
    jack_port_t* midiInput = nullptr;
    jack_port_t* outputLeft = nullptr;
    jack_port_t* outputRight = nullptr;
    jack_port_t* midiOutput = nullptr;

    static int process(jack_nframes_t frames, void* context) noexcept
    {
        auto& bridge = *static_cast<BridgeClient*>(context);
        auto* inputLeft = static_cast<const float*>(jack_port_get_buffer(bridge.inputLeft, frames));
        auto* inputRight = static_cast<const float*>(jack_port_get_buffer(bridge.inputRight, frames));
        auto* outputLeft = static_cast<float*>(jack_port_get_buffer(bridge.outputLeft, frames));
        auto* outputRight = static_cast<float*>(jack_port_get_buffer(bridge.outputRight, frames));
        groovebox::copyAudio(inputLeft, outputLeft, frames);
        groovebox::copyAudio(inputRight, outputRight, frames);

        void* midiInput = jack_port_get_buffer(bridge.midiInput, frames);
        void* midiOutput = jack_port_get_buffer(bridge.midiOutput, frames);
        jack_midi_clear_buffer(midiOutput);
        const auto events = jack_midi_get_event_count(midiInput);
        for (std::uint32_t index = 0; index < events; ++index) {
            jack_midi_event_t event{};
            if (jack_midi_event_get(&event, midiInput, index) == 0) {
                jack_midi_event_write(midiOutput, event.time, event.buffer, event.size);
                bridge.midiQueue.push(event.buffer, event.size);
            }
        }
        return 0;
    }

    void forwardPendingMidi() noexcept
    {
        groovebox::MidiPacket packet;
        while (midiQueue.pop(packet))
            midiSender.send(packet);
    }

    static void shutdown(void*) noexcept
    {
        running.store(false);
    }

    bool open()
    {
        jack_status_t status{};
        const auto options = static_cast<jack_options_t>(JackNoStartServer | JackUseExactName);
        client = jack_client_open("groovebox", options, &status);
        if (client == nullptr) {
            std::cerr << "Could not open the exact JACK client name 'groovebox' (status " << status << ").\n";
            return false;
        }

        inputLeft = registerPort("in_L", JACK_DEFAULT_AUDIO_TYPE, JackPortIsInput);
        inputRight = registerPort("in_R", JACK_DEFAULT_AUDIO_TYPE, JackPortIsInput);
        midiInput = registerPort("in_M", JACK_DEFAULT_MIDI_TYPE, JackPortIsInput);
        outputLeft = registerPort("out_L", JACK_DEFAULT_AUDIO_TYPE, JackPortIsOutput);
        outputRight = registerPort("out_R", JACK_DEFAULT_AUDIO_TYPE, JackPortIsOutput);
        midiOutput = registerPort("out_M", JACK_DEFAULT_MIDI_TYPE, JackPortIsOutput);
        if (inputLeft == nullptr || inputRight == nullptr || midiInput == nullptr
            || outputLeft == nullptr || outputRight == nullptr || midiOutput == nullptr) {
            std::cerr << "Could not register all Groovebox JACK ports.\n";
            return false;
        }

        jack_set_process_callback(client, &BridgeClient::process, this);
        jack_on_shutdown(client, &BridgeClient::shutdown, this);
        if (jack_activate(client) != 0) {
            std::cerr << "Could not activate the Groovebox JACK client.\n";
            return false;
        }
        return true;
    }

    void close() noexcept
    {
        if (client != nullptr) {
            jack_deactivate(client);
            jack_client_close(client);
            client = nullptr;
        }
    }

    ~BridgeClient()
    {
        close();
    }

private:
    jack_port_t* registerPort(const char* name, const char* type, unsigned long flags) noexcept
    {
        return jack_port_register(client, name, type, flags, 0);
    }

    groovebox::MidiQueue<> midiQueue;
    OscMidiSender midiSender;
};

void stop(int) noexcept
{
    running.store(false);
}

} // namespace

int main()
{
    std::signal(SIGINT, stop);
    std::signal(SIGTERM, stop);

    BridgeClient bridge;
    if (!bridge.open())
        return 1;

    std::cout << "Groovebox JACK bridge ready: in_L in_R in_M -> out_L out_R out_M\n";
    std::cout.flush();
    while (running.load()) {
        bridge.forwardPendingMidi();
        std::this_thread::sleep_for(std::chrono::milliseconds(2));
    }
    return 0;
}
