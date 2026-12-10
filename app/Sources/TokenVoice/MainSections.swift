import TokenVoiceCore
import Combine
import ServiceManagement
import SwiftUI

/// The main window's settings (S9, D3). Voices, pause-on-leave and the storage limits go to
/// `config.toml` through `ConfigWriter`; tokenvoiced reads the file on its next tick and `/state`
/// reports the config in effect. Until it does, the value just set is shown (`PendingSettings`).
/// Voice On, speed and volume go through tokenvoiced's API (`Model`).
@MainActor
final class Prefs: ObservableObject {
    let model: Model
    @Published private var pending = PendingSettings()
    @Published var writeError: String?
    @Published var loginStatus = SMAppService.mainApp.status
    @Published var loginError: String?

    private var watch: AnyCancellable?

    init(model: Model) {
        self.model = model
        watch = model.$state.sink { [weak self] s in
            MainActor.assumeIsolated { self?.pending.settle(s?.config, problems: s?.configProblems ?? []) }
        }
    }

    var config: SpeakState.ConfigInEffect? { model.state?.config }

    func voice(for lang: String) -> String? {
        if case let .string(id)? = pending.value("voices.\(lang)") { return id }
        return config?.voices[lang]
    }

    var pauseOnLeave: Bool {
        if case let .bool(b)? = pending.value("playback.pause_on_leave") { return b }
        return config?.pauseOnLeave ?? false
    }

    func limit(_ key: String, _ field: KeyPath<SpeakState.ConfigInEffect, Int>) -> Int? {
        if case let .int(n)? = pending.value("storage.\(key)") { return n }
        return config?[keyPath: field]
    }

    /// Writes one key; the shown value holds until tokenvoiced has read the file, however long that takes.
    func write(_ section: String, _ key: String, _ value: ConfigWriter.Value) {
        let k = "\(section).\(key)"
        do {
            try ConfigWriter.set(section, key, to: value)
            writeError = nil
        } catch {
            writeError = "Couldn't write config.toml: \(error.localizedDescription)"
            return
        }
        pending.wrote(k, value, before: config)
    }

    // MARK: Start at login (macOS keeps this state, not TokenVoice)

    var startsAtLogin: Bool { loginStatus == .enabled || loginStatus == .requiresApproval }

    func refreshLogin() { loginStatus = SMAppService.mainApp.status }

    func setStartAtLogin(_ on: Bool) {
        do {
            if on { try SMAppService.mainApp.register() } else { try SMAppService.mainApp.unregister() }
            loginError = nil
        } catch {
            loginError = error.localizedDescription
        }
        refreshLogin()
    }
}

/// Problems tokenvoiced found in `config.toml`, and a failed write.
struct ConfigProblems: View {
    @Environment(\.gw) var p
    let problems: [String]
    let writeError: String?
    var body: some View {
        let lines = problems + (writeError.map { [$0] } ?? [])
        if !lines.isEmpty {
            VStack(alignment: .leading, spacing: 6) {
                Text("config.toml").font(.system(size: 12, weight: .semibold))
                ForEach(lines, id: \.self) { ErrorLine(text: $0) }
                Text("A value TokenVoice can't use keeps its default until you fix it.")
                    .font(.system(size: 12)).foregroundStyle(p.muted)
            }
            .frame(maxWidth: .infinity, alignment: .leading)
            .glassPanel()
        }
    }
}

// MARK: - Voices

struct VoicesSection: View {
    @Environment(\.gw) var p
    @ObservedObject var model: Model
    @ObservedObject var prefs: Prefs
    let client: DaemonClient
    @State var previewing: String?  // the language whose preview was pressed last
    @State var removing: SpeakState.Catalog.Language?  // asking to confirm its removal

    var body: some View {
        VStack(alignment: .leading, spacing: 16) {
            ConfigProblems(problems: model.state?.configProblems ?? [], writeError: prefs.writeError)
            languages
            playback
        }
        .onDisappear { model.stopPreview() }  // another section was picked
    }

    var languages: some View {
        VStack(alignment: .leading, spacing: 0) {
            PanelTitle(title: "Voice per language") { Text("Used for every reply in that language") }
            if let catalog = model.state?.catalog {
                ForEach(Array(catalog.languages.enumerated()), id: \.element.code) { i, lang in
                    Row(first: i == 0) { languageRow(lang, catalog) }
                }
            } else {
                Text(model.reachable ? "This tokenvoiced doesn't report its voices yet." : "tokenvoiced isn't running.")
                    .font(.system(size: 12)).foregroundStyle(p.muted)
            }
        }
        .glassPanel()
        .confirmationDialog("Remove \(removing?.name ?? "")?", isPresented: Binding(
            get: { removing != nil }, set: { if !$0 { removing = nil } }), presenting: removing
        ) { lang in
            Button("Remove", role: .destructive) { remove(lang.code) }
        } message: { lang in
            Text("Frees \(lang.megabytes) MB. Until you download it again, replies in \(lang.name) are read by the English voice.")
        }
    }

    @ViewBuilder
    func languageRow(_ lang: SpeakState.Catalog.Language, _ catalog: SpeakState.Catalog) -> some View {
        let chosen = prefs.voice(for: lang.code)
        let control = model.state?.models?.control(for: lang)
        Tile(icon: "character.bubble")
        VStack(alignment: .leading, spacing: 2) {
            Text(lang.name).font(.system(size: 15, weight: .semibold))
            if let note = note(control) {
                Text(note.text).font(.system(size: 12)).foregroundStyle(note.error ? p.err : p.muted).lineLimit(2)
            }
        }
        Spacer()
        if let control { install(control, lang) }
        // A language that isn't on this Mac shows only its size and Download (or its progress).
        if control?.isInstalled ?? true {
            voicePicker(lang, catalog, chosen: chosen)
            previewButton(lang, voice: chosen)
        }
    }

    func voicePicker(_ lang: SpeakState.Catalog.Language, _ catalog: SpeakState.Catalog, chosen: String?) -> some View {
        Picker("Voice for \(lang.name)", selection: Binding(
            get: { chosen ?? "" },
            set: {
                // A preview keeps the voice it started with, so a new choice stops it; play starts the new voice.
                if previewing == lang.code { model.stopPreview() }
                prefs.write("voices", lang.code, .string($0))
            })
        ) {
            ForEach(catalog.groups, id: \.label) { g in
                Section(g.label) {
                    ForEach(g.voices) { v in
                        Text(v.name).tag(v.id)
                    }
                }
            }
        }
        .labelsHidden()
        .pickerStyle(.menu)
        .frame(width: 140)
        .disabled(chosen == nil)
    }

    /// The line under a language's name: its size, the download's progress or its error.
    func note(_ control: SpeakState.Models.Control?) -> (text: String, error: Bool)? {
        switch control {
        case let .download(mb)?: return ("\(mb) MB, not downloaded", false)
        case let .progress(_, label)?: return ("Downloading · \(label)", false)
        case let .retry(error)?: return (error, true)
        case .remove?, .required?, nil: return nil
        }
    }

    @ViewBuilder
    func install(_ control: SpeakState.Models.Control, _ lang: SpeakState.Catalog.Language) -> some View {
        switch control {
        case .download:
            Button("Download") { download(lang.code) }.buttonStyle(GlassButtonStyle(primary: false))
        case let .progress(fraction, _):
            ProgressTrack(fraction: fraction, height: 4).frame(width: 80)
        case .retry:
            Button("Retry") { download(lang.code) }.buttonStyle(GlassButtonStyle(primary: false))
        case .remove:
            Button("Remove") { removing = lang }.buttonStyle(GlassButtonStyle(primary: false))
                .help("Delete \(lang.name)'s voices from this Mac")
        case .required:
            EmptyView()
        }
    }

    func download(_ lang: String) {
        Task {
            do { try await client.downloadModels(langs: [lang]); prefs.writeError = nil }
            catch { prefs.writeError = "Download failed: \(error.localizedDescription)" }
            model.refresh()
        }
    }

    func remove(_ lang: String) {
        if previewing == lang { model.stopPreview() }
        Task {
            do { try await client.removeModels(lang: lang); prefs.writeError = nil }
            catch { prefs.writeError = "Couldn't remove it: \(error.localizedDescription)" }
            model.refresh()
        }
    }

    func previewButton(_ lang: SpeakState.Catalog.Language, voice: String?) -> some View {
        let playing = previewing == lang.code && model.state?.previewPlaying == true
        return Button {
            if playing { model.command("toggle"); return }
            guard let voice else { return }
            previewing = lang.code
            Task {
                do { try await client.speakTest(lang: lang.code, voice: voice) }
                catch { prefs.writeError = "Preview failed: \(error.localizedDescription)" }
                model.refresh()
            }
        } label: {
            Icon(name: playing ? "pause.fill" : "play.fill", size: 11)
        }
        .buttonStyle(GlassButtonStyle(primary: false))
        .disabled(voice == nil || !(model.state?.models?.installed(lang.code) ?? false))
        .help(playing ? "Pause" : "Hear this voice")
        .accessibilityLabel(playing ? "Pause preview" : "Preview \(lang.name)")
    }

    var playback: some View {
        VStack(alignment: .leading, spacing: 0) {
            PanelTitle(title: "Playback") { Text("For every reply") }
            Row(first: true) {
                Tile(icon: "speedometer")
                Text("Speed").font(.system(size: 14, weight: .medium))
                Spacer()
                Segment(options: SpeakState.speeds, label: SpeakState.speedText, selection: Binding(
                    get: { model.state?.speed ?? 1 }, set: { model.set("speed", value: $0) }), fill: true, mono: true)
                    .frame(width: 380)
            }
            Row {
                Tile(icon: "speaker.wave.2")
                Text("Volume").font(.system(size: 14, weight: .medium))
                Spacer()
                // 10 to 100 % in steps of 10; sent when the drag ends, so one change is one request.
                StepSlider(value: model.state?.volume ?? 100, track: p.line, ink: p.muted) { model.set("volume", value: Double($0)) }
                    .frame(width: 380)
            }
        }
        .glassPanel()
        .disabled(!model.reachable)
    }
}

// MARK: - General

struct GeneralSection: View {
    @Environment(\.gw) var p
    @ObservedObject var model: Model
    @ObservedObject var prefs: Prefs
    @State var acknowledging = false
    var voiceOn: Bool { model.state?.voice ?? true }

    var body: some View {
        VStack(alignment: .leading, spacing: 16) {
            ConfigProblems(problems: model.state?.configProblems ?? [], writeError: prefs.writeError)
            look
            behaviour
            storage
            about
        }
        .onAppear { prefs.refreshLogin() }
        .sheet(isPresented: $acknowledging) {
            Acknowledgements(text: model.state?.catalog?.acknowledgements) { acknowledging = false }
        }
    }

    @AppStorage(WindowAppearance.key) var appearance: WindowAppearance = .system
    @AppStorage(UnwrappedHintCard.enabledKey) var unwrappedHint = true

    var look: some View {
        VStack(alignment: .leading, spacing: 0) {
            PanelTitle(title: "Appearance") { EmptyView() }
            Row(first: true) {
                labelled("Window", "Light or Dark for this window, or the same as macOS. Setup is always light.")
                Segment(options: WindowAppearance.allCases, label: \.name, selection: $appearance)
            }
        }
        .glassPanel()
    }

    var behaviour: some View {
        VStack(alignment: .leading, spacing: 0) {
            PanelTitle(title: "Behaviour") { EmptyView() }
            Row(first: true) {
                labelled("Voice On", "Replies are read aloud. ⌃⌥M turns it off and on.")
                GlassSwitch(isOn: voiceOn, off: p.line, edge: false, enabled: model.reachable) { model.setVoice(!voiceOn) }
            }
            Row {
                labelled("Pause when I leave the terminal", "Playback pauses when you switch to another app and goes on when you come back.")
                GlassSwitch(isOn: prefs.pauseOnLeave, off: p.line, edge: false, enabled: prefs.config != nil) {
                    prefs.write("playback", "pause_on_leave", .bool(!prefs.pauseOnLeave))
                }
            }
            Row {
                labelled("Tell me when a session can't be read aloud",
                         "A note in the panel when Claude Code or Codex ran without TokenVoice, with what to do about it.")
                GlassSwitch(isOn: unwrappedHint, off: p.line, edge: false) { unwrappedHint.toggle() }
            }
            Row {
                VStack(alignment: .leading, spacing: 2) {
                    Text("Start at login").font(.system(size: 14, weight: .medium))
                    if let e = prefs.loginError {
                        Text(e).font(.system(size: 12)).foregroundStyle(p.err).fixedSize(horizontal: false, vertical: true)
                    } else if prefs.loginStatus == .requiresApproval {
                        HStack(spacing: 6) {
                            Text("Waiting for your approval in Login Items.").font(.system(size: 12)).foregroundStyle(p.pending)
                            Button("Open Login Items") { SMAppService.openSystemSettingsLoginItems() }.buttonStyle(TextLinkStyle())
                        }
                    } else {
                        Text("TokenVoice opens in the menu bar when you log in.").font(.system(size: 12)).foregroundStyle(p.muted)
                    }
                }
                Spacer()
                GlassSwitch(isOn: prefs.startsAtLogin, off: p.line, edge: false) { prefs.setStartAtLogin(!prefs.startsAtLogin) }
            }
        }
        .glassPanel()
    }

    var storage: some View {
        VStack(alignment: .leading, spacing: 0) {
            PanelTitle(title: "History") { Text("Replies kept for replay, on this Mac only") }
            Row(first: true) {
                Tile(icon: "internaldrive")
                labelled("History size", "The oldest replies go first when it's full.")
                limitPicker("max_mb", \.maxMb, \.maxMb, unit: "MB")
            }
            Row {
                Tile(icon: "clock")
                labelled("Forget idle sessions after", "A session nobody used for this long is removed.")
                limitPicker("idle_days", \.idleDays, \.idleDays, unit: "days")
            }
        }
        .glassPanel()
    }

    /// The voice and model credits (fitness #9, screen side), here since S32 removed the Account section.
    var about: some View {
        VStack(alignment: .leading, spacing: 0) {
            PanelTitle(title: "About") { EmptyView() }
            Row(first: true) {
                labelled("Acknowledgements", "The voices and models TokenVoice uses, with their licenses.")
                Button("Show") { acknowledging = true }.buttonStyle(GlassButtonStyle(primary: false))
            }
        }
        .glassPanel()
    }

    func labelled(_ title: String, _ detail: String) -> some View {
        VStack(alignment: .leading, spacing: 2) {
            Text(title).font(.system(size: 14, weight: .medium))
            Text(detail).font(.system(size: 12)).foregroundStyle(p.muted).fixedSize(horizontal: false, vertical: true)
        }
        .frame(maxWidth: .infinity, alignment: .leading)
    }

    /// A storage limit's picker, offering the choices `/state` sends.
    func limitPicker(_ key: String, _ field: KeyPath<SpeakState.ConfigInEffect, Int>,
                     _ limit: KeyPath<SpeakState.Catalog.Storage, SpeakState.Catalog.Limit>, unit: String) -> some View {
        let current = prefs.limit(key, field)
        let choices = model.state?.catalog?.storage?[keyPath: limit].choices(with: current ?? 0) ?? []
        return Picker(key, selection: Binding(get: { current ?? 0 }, set: { prefs.write("storage", key, .int($0)) })) {
            ForEach(choices, id: \.self) { n in
                Text(n == 1 && unit == "days" ? "1 day" : "\(n) \(unit)").tag(n)
            }
        }
        .labelsHidden()
        .pickerStyle(.menu)
        .frame(width: 110)
        .disabled(current == nil || choices.isEmpty)
    }
}

/// The acknowledgements text tokenvoiced sends with the catalog (fitness #9, screen side).
struct Acknowledgements: View {
    let text: String?
    let done: () -> Void

    var body: some View {
        VStack(alignment: .leading, spacing: 16) {
            Text("Acknowledgements").font(.system(size: 17, weight: .semibold))
            ScrollView {
                Text(text ?? "This tokenvoiced doesn't send its acknowledgements.")
                    .font(.system(size: 12))
                    .textSelection(.enabled)
                    .frame(maxWidth: .infinity, alignment: .leading)
            }
            HStack { Spacer(); Button("Done", action: done).keyboardShortcut(.defaultAction) }
        }
        .padding(24)
        .frame(width: 520, height: 460)
    }
}
