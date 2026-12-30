#include "TouchFocusObserver.hpp"

#include <cstdlib>
#include <fstream>
#include <string>
#include <unistd.h>

#include <fcitx/inputcontext.h>
#include <fcitx/inputcontextmanager.h>

TouchFocusObserver::TouchFocusObserver(fcitx::Instance* instance) {
    const char* runtime = std::getenv("XDG_RUNTIME_DIR");
    const char* display = std::getenv("WAYLAND_DISPLAY");
    if (!runtime || !*runtime || !display || !*display || std::string_view(display).find('/') != std::string_view::npos)
        return;

    path_ = std::filesystem::path(runtime) / (std::string("touch-osk-") + display + ".focus");
    temporary_ = path_.string() + '.' + std::to_string(getpid());

    using fcitx::EventType;
    constexpr auto phase = fcitx::EventWatcherPhase::Default;
    focusIn_ = instance->watchEvent(EventType::InputContextFocusIn, phase, [this](fcitx::Event& event) {
        select(static_cast<fcitx::InputContextEvent&>(event).inputContext());
    });
    const auto clear = [this](fcitx::Event& event) {
        if (static_cast<fcitx::InputContextEvent&>(event).inputContext() == focused_)
            select(nullptr);
    };
    focusOut_ = instance->watchEvent(EventType::InputContextFocusOut, phase, clear);
    destroyed_ = instance->watchEvent(EventType::InputContextDestroyed, phase, clear);
    const auto refresh = [this](fcitx::Event& event) {
        if (static_cast<fcitx::InputContextEvent&>(event).inputContext() == focused_)
            publish();
    };
    capability_ = instance->watchEvent(EventType::InputContextCapabilityChanged, phase, refresh);
    cursor_ = instance->watchEvent(EventType::InputContextCursorRectChanged, phase, refresh);

    const auto current = instance->inputContextManager().lastFocusedInputContext();
    select(current && current->hasFocus() ? current : nullptr);
}

TouchFocusObserver::~TouchFocusObserver() {
    select(nullptr);
}

void TouchFocusObserver::select(fcitx::InputContext* context) {
    if (focused_ != context)
        ++contextId_;
    focused_ = context;
    publish();
}

void TouchFocusObserver::publish() const {
    if (path_.empty())
        return;
    std::error_code error;
    if (!focused_ || focused_->capabilityFlags().test(fcitx::CapabilityFlag::Disable)) {
        std::ifstream existing(path_);
        int owner;
        if (existing >> owner && owner == getpid())
            std::filesystem::remove(path_, error);
        return;
    }

    // Keystrokes, surrounding text and candidate content never enter this file.
    const auto rect = focused_->cursorRect();
    const auto backend = focused_->display();
    const auto frontend = focused_->frontendName();
    std::ofstream out(temporary_);
    out << getpid() << ' ' << contextId_ << ' '
        << (backend.rfind("x11:", 0) == 0 || frontend == "xim") << ' '
        << rect.left() << ' ' << rect.top() << ' ' << rect.width() << ' ' << rect.height() << '\n';
    out.close();
    if (out)
        std::filesystem::rename(temporary_, path_, error);
    if (!out || error)
        std::filesystem::remove(temporary_, error);
}
