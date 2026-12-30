#pragma once

#include <filesystem>
#include <memory>

#include <fcitx/event.h>
#include <fcitx/instance.h>

class TouchFocusObserver {
public:
    explicit TouchFocusObserver(fcitx::Instance* instance);
    ~TouchFocusObserver();

private:
    void select(fcitx::InputContext* context);
    void publish() const;

    fcitx::InputContext* focused_ = nullptr;
    unsigned long long contextId_ = 0;
    std::filesystem::path path_;
    std::filesystem::path temporary_;
    std::unique_ptr<fcitx::HandlerTableEntry<fcitx::EventHandler>> focusIn_, focusOut_, destroyed_, capability_, cursor_;
};
