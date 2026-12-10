import TokenVoiceCore
import SwiftUI

/// The main window (S8b prototype variant A, S9, S16, S17, website Glass): a sidebar with Sessions, Voices,
/// Hotkeys, Integrations and General (`MainSection`), opening on Voices. Sessions keeps its heading and
/// search field in place while the list scrolls. Integrations is the table with the voices download,
/// old hooks and "Uninstall all…" beside it. Every section's scroll bar stays visible (`alwaysShowsScroller`).
struct SettingsView: View {
    @Environment(\.gw) var p
    @ObservedObject var setup: SetupModel
    @ObservedObject var model: Model
    @ObservedObject var prefs: Prefs
    @ObservedObject var shortcuts: Shortcuts
    @State var filter = "All"
    @State var section: MainSection = .opening
    @State var query = ""

    var shown: [IntegrationItem] {
        switch filter {
        case "Agents": return setup.items.filter(\.isHarness)
        case "Shell": return setup.items.filter { !$0.isHarness }
        default: return setup.items
        }
    }

    var body: some View {
        // The website's Glass window: a 228 pt sidebar under the traffic lights, the page beside it.
        HStack(spacing: 0) {
            sidebar.reveal(1)
            page.id(section)
        }
        .foregroundStyle(p.ink)
        .ignoresSafeArea()
        .overlay(alignment: .bottom) {
            if let t = setup.toast {
                Toast(text: t.text, failed: t.failed, removed: t.removed).frame(maxWidth: 520).padding(.bottom, 40)
            }
        }
        .frame(minWidth: 900, maxWidth: .infinity, minHeight: 600, maxHeight: .infinity)
        .onAppear(perform: openShellIntegrations)
        .onChange(of: model.showShellIntegrations) { openShellIntegrations() }
    }

    /// A hint's "Open Integrations" (S27): the shell rows, where the aliases are installed or updated.
    func openShellIntegrations() {
        guard model.showShellIntegrations else { return }
        model.showShellIntegrations = false
        section = .integrations
        filter = "Shell"
    }

    /// The heading scrolls with the page, except in Sessions, where it and the search field stay put.
    var page: some View {
        let pinned = section == .sessions
        let heading = Heading(title: section.title, tail: section.tail, subtitle: section.greeting).reveal(2)
        return VStack(alignment: .leading, spacing: 0) {
            if pinned {
                VStack(alignment: .leading, spacing: 22) {
                    heading
                    SearchField(text: $query).reveal(3)
                }
                .padding(.horizontal, 48).padding(.top, 44).padding(.bottom, 18)
            }
            ScrollView {
                VStack(alignment: .leading, spacing: 22) {
                    if !pinned { heading }
                    Group {
                        switch section {
                        case .sessions: SessionsSection(model: model, query: query)
                        case .voices: VoicesSection(model: model, prefs: prefs, client: setup.client)
                        case .hotkeys: HotkeysSection(shortcuts: shortcuts)
                        case .integrations: integrations
                        case .general: GeneralSection(model: model, prefs: prefs)
                        }
                    }
                    .reveal(3)
                }
                .padding(.horizontal, 48).padding(.top, pinned ? 4 : 44).padding(.bottom, 44)
                .frame(maxWidth: .infinity, alignment: .leading)
                .alwaysShowsScroller()
            }
            .scrollIndicators(.visible)
            // Under the list, as in the panel, so it never covers the last rows.
            UndoButtons(model: model)
                .frame(maxWidth: .infinity)
                .padding(.vertical, model.state?.revoking.isEmpty == false ? 16 : 0)
        }
        .animation(.easeOut(duration: 0.2), value: model.state?.revoking.map(\.id))
    }

    var integrations: some View {
        VStack(alignment: .leading, spacing: 16) {
            table
            HStack(alignment: .top, spacing: 16) {
                VoicesPanel(setup: setup, models: model.state?.models, catalog: model.state?.catalog)
                RemoteHostsPanel(stale: setup.staleAdapters, places: SpeakState.hookPlaces(hosts: model.state?.hosts ?? []))
            }
            HStack { Spacer(); uninstallAll }
        }
    }

    var sidebar: some View {
        VStack(alignment: .leading, spacing: 4) {
            ForEach(MainSection.allCases) { s in
                let on = section == s
                Button { section = s } label: {
                    HStack(spacing: 10) {
                        Circle().fill(on ? p.button : p.ink.opacity(0.2)).frame(width: 6, height: 6)
                        Text(s.title).font(.system(size: 14, weight: on ? .medium : .regular))
                        Spacer()
                    }
                    .foregroundStyle(on ? p.navActiveInk : p.muted)
                    .padding(.horizontal, 12).frame(height: 36)
                    .background(RoundedRectangle(cornerRadius: 10, style: .continuous).fill(on ? p.navActive : .clear))
                    .contentShape(Rectangle())
                }
                .buttonStyle(.plain)
                .accessibilityLabel(s.title)
                .accessibilityAddTraits(on ? .isSelected : [])
            }
            Spacer()
            if !model.reachable {
                Text("tokenvoiced not running").font(.system(size: 12)).foregroundStyle(p.err).padding(.horizontal, 12)
            }
            Text("TokenVoice \(Bundle.main.object(forInfoDictionaryKey: "CFBundleShortVersionString") as? String ?? "")")
                .font(.system(size: 12)).foregroundStyle(p.label).padding(12)
        }
        .padding(.horizontal, 12).padding(.top, 52).padding(.bottom, 16)
        .frame(width: 228)
        .frame(maxHeight: .infinity)
        .background(WindowDragArea())
        .background(p.sidebar)
        .overlay(alignment: .trailing) { Rectangle().fill(p.ink.opacity(0.08)).frame(width: 1) }
    }

    var table: some View {
        VStack(alignment: .leading, spacing: 0) {
            PanelTitle(title: "Hooks and shell") {
                Segment(options: ["All", "Agents", "Shell"], label: { $0 }, selection: $filter)
            }
            if let e = setup.itemsError, setup.items.isEmpty {
                ErrorLine(text: e)
                Button("Retry") { setup.loadItems() }.buttonStyle(GlassButtonStyle(primary: false)).padding(.top, 10)
            }
            ForEach(Array(shown.enumerated()), id: \.element.id) { i, it in
                ItemRow(setup: setup, it: it, first: i == 0)
            }
        }
        .glassPanel()
    }

    var uninstallAll: some View {
        Button { setup.confirmUninstall = true } label: { Label("Uninstall all…", systemImage: "trash") }
            .buttonStyle(TextLinkStyle())
            .disabled(!setup.busy.isEmpty)
            .confirmationDialog(UninstallText.title, isPresented: $setup.confirmUninstall) {
                Button("Uninstall all", role: .destructive) { setup.uninstallAll() }
            } message: {
                Text(UninstallText.message)
            }
    }
}

enum UninstallText {
    static let title = "Remove every TokenVoice hook, alias and link?"
    static let message = "Your agents stop speaking. The voices stay downloaded. You can set up again from the menu."
}

extension MainSection {
    /// The italic tail of the page heading, after the section's name.
    var tail: String {
        switch self {
        case .sessions: return "Your replies."
        case .voices: return "Try listening."
        case .hotkeys: return "Your keys."
        case .integrations: return "Wired in."
        case .general: return "Your way."
        }
    }
}

/// One row: tile, name with detail, status, and the one button.
struct ItemRow: View {
    @Environment(\.gw) var p
    @ObservedObject var setup: SetupModel
    let it: IntegrationItem
    var first = false

    var body: some View {
        Row(first: first) {
            Tile(icon: icon(for: it.item), positive: it.state == .installed && !it.notFound, logo: BrandLogo(rawValue: it.item))
            VStack(alignment: .leading, spacing: 2) {
                Text(it.title).font(.system(size: 14, weight: .medium))
                Text(it.detail.isEmpty ? it.blurb : it.detail).font(.system(size: 12)).foregroundStyle(p.muted).lineLimit(1)
            }
            Spacer(minLength: 12)
            StatusTag(it: it).frame(width: 104, alignment: .leading)
            Group {
                if setup.busy.contains(it.item) { ProgressView().controlSize(.small).frame(width: 60) }
                else if let a = it.action {
                    Button(a.label) { setup.run(a, title: it.title) }
                        .buttonStyle(GlassButtonStyle(primary: !a.removes && it.state != .missing))
                }
            }
            .frame(minWidth: 70, alignment: .trailing)
        }
        .opacity(it.notFound ? 0.55 : 1)
    }
}

/// The small status line: Installed, Not installed, Older version, Changed by hand, Not on this Mac.
struct StatusTag: View {
    @Environment(\.gw) var p
    let it: IntegrationItem
    var body: some View {
        StatusLabel(icon: parts.icon, text: parts.text, color: parts.color).help(it.stateText)
    }
    var parts: (icon: String, text: String, color: Color) {
        if it.notFound { return ("minus", "Not on this Mac", p.muted) }
        switch it.state {
        case .installed: return ("checkmark", "Installed", p.accent)
        case .missing: return ("circle.dashed", "Not installed", p.muted)
        case .updateNeeded: return ("arrow.up", "Older version", p.pending)
        case .edited: return ("pencil", "Changed by hand", p.pending)
        }
    }
}

struct VoicesPanel: View {
    @Environment(\.gw) var p
    @ObservedObject var setup: SetupModel
    let models: SpeakState.Models?
    let catalog: SpeakState.Catalog?

    /// "English · German": the languages on this Mac, in the catalog's order.
    var installed: String {
        (catalog?.languages ?? []).filter { models?.installed($0.code) ?? false }.map(\.name).joined(separator: " · ")
    }

    var body: some View {
        let m = models ?? .init(state: .missing)
        VStack(alignment: .leading, spacing: 0) {
            PanelTitle(title: "Voices") { Text(installed) }
            HStack(alignment: .firstTextBaseline, spacing: 6) {
                Text("\((m.present ? m.installedBytes : m.doneBytes) / 1_000_000)")
                    .font(.system(size: 27, weight: .medium)).tracking(-1).monospacedDigit()
                Text("MB").font(.system(size: 12)).foregroundStyle(p.muted)
                Spacer()
                status(m)
            }
            ProgressTrack(fraction: m.present ? 1 : m.fraction).padding(.top, 12)
            HStack {
                Text(sub(m)).font(.system(size: 12)).foregroundStyle(failed(m) ? p.err : p.muted).lineLimit(2)
                Spacer()
                if models != nil && m.state != .downloading && (!m.present || m.failedLanguage != nil) {
                    Button(m.state == .missing ? "Download" : "Retry") { setup.download() }.buttonStyle(GlassButtonStyle())
                }
            }
            .padding(.top, 10)
        }
        .glassPanel()
    }

    func failed(_ m: SpeakState.Models) -> Bool { m.state == .failed || m.failedLanguage != nil || setup.downloadError != nil }

    func sub(_ m: SpeakState.Models) -> String {
        if let e = setup.downloadError { return e }
        if models == nil { return "tokenvoiced doesn't report the voices" }
        if let f = m.failedLanguage { return "\(catalog?.name(of: f.code) ?? f.code) didn't download: \(f.error)" }
        switch m.state {
        case .present: return "Downloaded and checked"
        case .missing: return "\(m.totalBytes / 1_000_000) MB from Hugging Face, once"
        case .failed: return m.error ?? "The download failed"
        case .downloading: return "of \(m.totalBytes / 1_000_000) MB"
        }
    }

    func status(_ m: SpeakState.Models) -> some View {
        let (icon, text, color): (String, String, Color) = {
            switch m.state {
            case .present: return ("checkmark", "Ready", p.accent)
            case .downloading: return ("arrow.down", "Downloading", p.pending)
            case .failed: return ("exclamationmark", "Failed", p.err)
            case .missing: return ("circle.dashed", "Missing", p.muted)
            }
        }()
        return StatusLabel(icon: icon, text: text, color: color)
    }
}

/// A small tinted status: a bold glyph and a word, like "✓ Installed".
struct StatusLabel: View {
    let icon: String
    let text: String
    let color: Color
    var body: some View {
        HStack(spacing: 4) { Icon(name: icon, size: 8.5, weight: .bold); Text(text).font(.system(size: 12)) }
            .foregroundStyle(color)
    }
}

/// Adapters tokenvoiced saw with an older version than it ships, per host.
struct RemoteHostsPanel: View {
    @Environment(\.gw) var p
    let stale: [SpeakState.Adapter]
    let places: String  // a release names no remote hosts (S19)
    var body: some View {
        VStack(alignment: .leading, spacing: 0) {
            PanelTitle(title: "Old hooks") { Text(stale.isEmpty ? "up to date" : "\(stale.count) old") }
            if stale.isEmpty {
                Row(first: true) {
                    Tile(icon: "network", positive: true)
                    VStack(alignment: .leading, spacing: 2) {
                        Text("Every hook is current").font(.system(size: 14, weight: .medium))
                        Text(places).font(.system(size: 12)).foregroundStyle(p.muted)
                    }
                }
            }
            ForEach(Array(stale.enumerated()), id: \.offset) { i, a in
                Row(first: i == 0) {
                    Tile(icon: "arrow.triangle.2.circlepath")
                    VStack(alignment: .leading, spacing: 2) {
                        Text(a.title).font(.system(size: 14, weight: .medium))
                        Text(a.fix).font(.system(size: 11, design: .monospaced)).foregroundStyle(p.pending)
                            .textSelection(.enabled).fixedSize(horizontal: false, vertical: true)
                    }
                }
            }
        }
        .glassPanel()
    }
}
