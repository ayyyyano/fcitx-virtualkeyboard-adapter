BUILD_DIR ?= build
PKG_CONFIG ?= pkg-config

.PHONY: all check
all: $(BUILD_DIR)/libvirtualkeyboardadapter.so $(BUILD_DIR)/touch-reader

$(BUILD_DIR):
	mkdir -p $@

$(BUILD_DIR)/libvirtualkeyboardadapter.so: src/VirtualKeyboardAdapter.cpp src/VirtualKeyboardAdapter.hpp src/TouchFocusObserver.cpp src/TouchFocusObserver.hpp | $(BUILD_DIR)
	$(CXX) $(CPPFLAGS) $(CXXFLAGS) -std=c++20 -fPIC -shared $$( $(PKG_CONFIG) --cflags Fcitx5Core ) \
		src/VirtualKeyboardAdapter.cpp src/TouchFocusObserver.cpp -o $@ $(LDFLAGS) $$( $(PKG_CONFIG) --libs Fcitx5Core )

$(BUILD_DIR)/touch-reader: src/touch-reader.c | $(BUILD_DIR)
	$(CC) $(CPPFLAGS) $(CFLAGS) $$( $(PKG_CONFIG) --cflags libinput libsystemd ) $< -o $@ $(LDFLAGS) $$( $(PKG_CONFIG) --libs libinput libsystemd )

check: all
	python3 -m unittest discover -s tests
