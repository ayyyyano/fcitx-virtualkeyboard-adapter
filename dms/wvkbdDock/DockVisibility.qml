import QtQuick
import Quickshell.Hyprland
import Quickshell.Io
import qs.Common
import qs.Services

Item {
    id: root
    visible: false
    property string pluginId
    property var pluginService
    property var keyboardOutputs: []

    function updateDock(outputs) {
        for (const output of keyboardOutputs) {
            if (!outputs.includes(output))
                ConnectedModeState.releaseDockRetract(pluginId + ":" + output);
        }
        for (const output of outputs) {
            if (!keyboardOutputs.includes(output))
                ConnectedModeState.requestDockRetract(pluginId + ":" + output, output, "bottom");
        }
        keyboardOutputs = outputs;
    }

    Component.onCompleted: refresh.restart()
    Component.onDestruction: updateDock([])

    Connections {
        target: CompositorService.isHyprland ? Hyprland : null
        function onRawEvent(event) {
            if ((event.name === "openlayer" || event.name === "closelayer") && event.data === "wvkbd")
                refresh.restart();
            else if (event.name === "monitorremoved" || event.name === "monitoraddedv2")
                refresh.restart();
        }
    }

    Timer {
        id: refresh
        interval: 40
        onTriggered: {
            if (!CompositorService.isHyprland)
                return;
            if (query.running)
                restart();
            else
                query.running = true;
        }
    }

    // Reconcile while holding a claim in case the layer's close event was missed.
    Timer {
        interval: 2000
        running: root.keyboardOutputs.length > 0
        repeat: true
        onTriggered: refresh.restart()
    }

    Process {
        id: query
        command: ["/usr/bin/hyprctl", "-j", "layers"]
        stdout: StdioCollector {
            onStreamFinished: {
                let outputs = [];
                try {
                    const layers = JSON.parse(text);
                    outputs = Object.keys(layers).filter(output =>
                        Object.values(layers[output].levels).some(level =>
                            level.some(surface => surface.namespace === "wvkbd" && surface.w > 0 && surface.h > 0)));
                } catch (error) {
                    console.warn("wvkbdDock could not read Hyprland layers:", error.message);
                }
                root.updateDock(outputs);
            }
        }
    }
}
