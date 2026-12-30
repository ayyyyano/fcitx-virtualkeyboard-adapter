-- Dismiss wvkbd on physical typing using Hyprland's device-filtered bindings.
local hide_command = "/usr/bin/systemctl --user kill --kill-whom=main --signal=SIGUSR1 wvkbd.service"
local bindings = {}
local keyboard_names = ""
local dismissing = false
-- Leave Alt and Super available to start the existing wvkbd toggle shortcuts.
local toggle_modifiers = { [56] = true, [100] = true, [125] = true, [126] = true }

local function dismiss()
    if dismissing then
        return
    end
    local super = hl.is_key_down("Super_L") or hl.is_key_down("Super_R")
    if super and (hl.is_key_down("k") or hl.is_key_down("K")) then
        return
    end
    dismissing = true
    hl.exec_cmd(hide_command)
end

local function set_keyboards(devices)
    table.sort(devices)
    local names = table.concat(devices, "\n")
    if names == keyboard_names then
        return
    end
    keyboard_names = names
    for _, binding in ipairs(bindings) do
        binding:remove()
    end
    bindings = {}
    if #devices == 0 then
        return
    end
    local options = {
        device = { inclusive = true, list = devices },
        ignore_mods = true,
        non_consuming = true,
        transparent = true,
        submap_universal = true,
        dont_inhibit = true,
    }
    -- Use the Linux keyboard codes, skipping the button range; Hyprland uses XKB codes.
    for code = 1, 0x2ff do
        if (code < 0x100 or code >= 0x160) and not toggle_modifiers[code] then
            bindings[#bindings + 1] = hl.bind("code:" .. (code + 8), dismiss, options)
        end
    end
end

local function update_keyboards()
    local physical = {}
    for _, device in ipairs(hl.get_devices()) do
        if device.type == "keyboard" and device.name and not device.name:match("^hl%-virtual%-keyboard") then
            physical[#physical + 1] = device.name
        end
    end
    set_keyboards(physical)
end

local refresh = hl.timer(update_keyboards, { timeout = 350, type = "repeat" })
local function update_visibility(closing_layer)
    for _, layer in ipairs(hl.get_layers({ namespace = "wvkbd" })) do
        if layer.mapped and layer.address ~= closing_layer then
            update_keyboards()
            refresh:set_enabled(true)
            return
        end
    end
    refresh:set_enabled(false)
    set_keyboards({})
    dismissing = false
end

hl.on("layer.opened", function(layer)
    if layer.namespace == "wvkbd" then
        update_visibility()
    end
end)
hl.on("layer.closed", function(layer)
    if layer.namespace == "wvkbd" then
        update_visibility(layer.address)
    end
end)
update_visibility()
