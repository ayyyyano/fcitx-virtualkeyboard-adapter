#include <errno.h>
#include <fcntl.h>
#include <libinput.h>
#include <poll.h>
#include <stdint.h>
#include <stdio.h>
#include <systemd/sd-device.h>
#include <unistd.h>

static int open_touchscreen(const char *path, int flags, void *unused) {
    sd_device *device = NULL;
    const char *screen = NULL;
    const char *keyboard = NULL;
    int result = sd_device_new_from_devname(&device, path);
    if (result < 0)
        return result;
    sd_device_get_property_value(device, "ID_INPUT_TOUCHSCREEN", &screen);
    sd_device_get_property_value(device, "ID_INPUT_KEYBOARD", &keyboard);
    int touch_only = screen && *screen == '1' && (!keyboard || *keyboard != '1');
    sd_device_unref(device);
    if (!touch_only)
        return -EACCES;

    int fd = open(path, (flags & ~O_ACCMODE) | O_RDONLY | O_CLOEXEC);
    return fd < 0 ? -errno : fd;
}

static void close_touchscreen(int fd, void *unused) {
    close(fd);
}

static void publish_touch(struct libinput_event *event) {
    const enum libinput_event_type type = libinput_event_get_type(event);
    if (type == LIBINPUT_EVENT_DEVICE_REMOVED) {
        printf("reset %s\n", libinput_device_get_sysname(libinput_event_get_device(event)));
        return;
    }
    if (type < LIBINPUT_EVENT_TOUCH_DOWN || type > LIBINPUT_EVENT_TOUCH_CANCEL)
        return;
    const char *device = libinput_device_get_sysname(libinput_event_get_device(event));
    struct libinput_event_touch *touch = libinput_event_get_touch_event(event);
    if (type == LIBINPUT_EVENT_TOUCH_CANCEL) {
        printf("reset %s\n", device);
        return;
    }
    const char *kind = type == LIBINPUT_EVENT_TOUCH_DOWN ? "down" : type == LIBINPUT_EVENT_TOUCH_UP ? "up" : "move";
    const int32_t slot = libinput_event_touch_get_seat_slot(touch);
    const double x = type == LIBINPUT_EVENT_TOUCH_UP ? 0 : libinput_event_touch_get_x_transformed(touch, 1000000) / 1000000;
    const double y = type == LIBINPUT_EVENT_TOUCH_UP ? 0 : libinput_event_touch_get_y_transformed(touch, 1000000) / 1000000;
    printf("%s %s %d %.6f %.6f\n", kind, device, slot, x, y);
}

int main(int argc, char **argv) {
    const struct libinput_interface callbacks = {
        .open_restricted = open_touchscreen,
        .close_restricted = close_touchscreen,
    };
    struct libinput *input = libinput_path_create_context(&callbacks, NULL);
    if (!input)
        return 1;

    int usable = 0;
    for (int i = 1; i < argc; ++i) {
        struct libinput_device *device = libinput_path_add_device(input, argv[i]);
        if (device && libinput_device_has_capability(device, LIBINPUT_DEVICE_CAP_TOUCH)) {
            const float identity[6] = {1, 0, 0, 0, 1, 0};
            if (libinput_device_config_calibration_has_matrix(device))
                libinput_device_config_calibration_set_matrix(device, identity);
            ++usable;
        }
    }
    if (!usable) {
        fputs("No accessible touchscreen event device\n", stderr);
        libinput_unref(input);
        return 1;
    }

    setvbuf(stdout, NULL, _IOLBF, 0);
    puts("ready");
    struct pollfd fd = {.fd = libinput_get_fd(input), .events = POLLIN};
    while (libinput_dispatch(input) == 0) {
        struct libinput_event *event;
        while ((event = libinput_get_event(input))) {
            publish_touch(event);
            libinput_event_destroy(event);
        }
        int result;
        do {
            result = poll(&fd, 1, -1);
        } while (result < 0 && errno == EINTR);
        if (result < 0 || (fd.revents & (POLLERR | POLLHUP)))
            break;
    }
    libinput_unref(input);
    return 1;
}
