import TokenVoiceCore
import SwiftUI

struct MenuContent: View {
    @ObservedObject var model: Model
    @AppStorage(PanelStyle.key) var style: PanelStyle = .glass
    let showPanel: () -> Void
    let showSetup: () -> Void
    let showSettings: () -> Void
    let uninstall: () -> Void
    let checkForUpdates: () -> Void

    var voiceOn: Binding<Bool> {
        Binding(get: { model.state?.voice ?? true }, set: { model.setVoice($0) })
    }

    var speed: Binding<Double> {
        Binding(get: { model.state?.speed ?? 1 }, set: { model.set("speed", value: $0) })
    }

    var volume: Binding<Int> {
        Binding(get: { model.state?.volume ?? 100 }, set: { model.set("volume", value: Double($0)) })
    }

    var body: some View {
        Toggle("Voice On  ⌃⌥M", isOn: voiceOn).disabled(!model.reachable)
        Divider()
        Text(model.summary)
        ForEach(model.notes, id: \.self) { Text($0) }
        Divider()
        Button("Play / Pause  ⌃⌥Space") { model.command("toggle") }
        Button("Back 5 s  ⌃⌥←") { model.command("back") }
        Button("Forward 5 s  ⌃⌥→") { model.command("forward") }
        Button("Replay  ⌃⌥R") { model.command("replay") }
        Divider()
        Menu("Speed  ⌃⌥+ ⌃⌥-") {
            Picker("Speed", selection: speed) {
                ForEach(SpeakState.speeds, id: \.self) { Text(SpeakState.speedText($0)).tag($0) }
            }
            .pickerStyle(.inline)
            .labelsHidden()
        }
        .disabled(!model.reachable)
        Menu("Volume  ⌃⌥↑ ⌃⌥↓") {
            Picker("Volume", selection: volume) {
                ForEach(SpeakState.volumes, id: \.self) { Text("\($0)%").tag($0) }
            }
            .pickerStyle(.inline)
            .labelsHidden()
        }
        .disabled(!model.reachable)
        Divider()
        Button("Show Overview  ⌃⌥V", action: showPanel)
        Picker("Overview Style", selection: $style) {
            ForEach(PanelStyle.allCases, id: \.self) { Text($0.name).tag($0) }
        }
        if let hosts = model.state?.hosts, let title = model.state?.remoteHostsMenu {
            Menu(title) {
                ForEach(hosts, id: \.self) { Text($0) }
                Divider()
                Text("Remove one: tokenvoice remote forget <host>")
            }
        }
        Divider()
        Button("Set Up TokenVoice…") { showSetup() }
        Button("Settings…") { showSettings() }
        Button("Check for Updates…") { checkForUpdates() }
        Button("Uninstall Integrations…") { uninstall() }
        Divider()
        Button("Quit TokenVoice") { NSApp.terminate(nil) }
    }
}

/// The menu bar icon: the logo, dimmed and slashed while the voice is off.
struct MenuBarLabel: View {
    @ObservedObject var model: Model

    var body: some View {
        Image(nsImage: model.state?.voice == false ? Logo.menuBarOff : Logo.menuBarOn)
    }
}

