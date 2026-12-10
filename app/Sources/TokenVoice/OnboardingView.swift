import TokenVoiceCore
import SwiftUI

/// The step-by-step onboarding (S8b, prototype variant B): one glass card, one page per step.
struct OnboardingView: View {
    @Environment(\.gw) var p
    @ObservedObject var setup: SetupModel
    @ObservedObject var model: Model

    var body: some View {
        VStack(alignment: .leading, spacing: 0) {
            HStack(spacing: 10) {
                AppIcon(size: 24)
                Text("TokenVoice").font(.system(size: 13, weight: .semibold)).tracking(-0.3)
                Rectangle().fill(p.line).frame(width: 1, height: 14)
                Text("Setup").font(.system(size: 12)).foregroundStyle(p.muted)
                Spacer()
            }
            .padding(.leading, 78).padding(.trailing, 22).frame(height: 52)
            .overlay(alignment: .bottom) { Rectangle().fill(p.line).frame(height: 1) }

            if let o = setup.onboarding { pages(o) }
            else { loading }
        }
        .frame(width: 500, height: 500)
        .foregroundStyle(p.ink)
        .glassCard(27)
        .clipShape(RoundedRectangle(cornerRadius: 27, style: .continuous))
        .padding(30)
    }

    var loading: some View {
        VStack(spacing: 14) {
            Spacer()
            if let e = setup.loadError {
                Icon(name: "exclamationmark.triangle", size: 28).foregroundStyle(p.err)
                Text("Can't reach tokenvoiced").font(.system(size: 20, weight: .medium))
                Text(e).font(.system(size: 12)).foregroundStyle(p.muted).multilineTextAlignment(.center)
                Button("Retry") { setup.startOnboarding() }.buttonStyle(GlassButtonStyle())
            } else {
                ProgressView()
            }
            Spacer()
            HStack {
                Button("Skip setup") { setup.skip() }.buttonStyle(GlassButtonStyle(primary: false))
                Spacer()
            }
            .padding(22)
        }
        .frame(maxWidth: .infinity)
        .padding(.horizontal, 36)
    }

    func pages(_ o: Onboarding) -> some View {
        VStack(spacing: 0) {
            Segment(options: Onboarding.Page.allCases, label: \.title, selection: .constant(o.page))
                .allowsHitTesting(false)
                .padding(.top, 18)

            Group {
                switch o.page {
                case .welcome: welcome
                case .agents: picks(o, title: "Which agents should speak?")
                case .shell: picks(o, title: "Shell and command line")
                case .voices: voices(o)
                case .listen: listen(o)
                case .done: done(o)
                }
            }
            .id(o.page)
            .reveal(0)
            .frame(maxWidth: .infinity, maxHeight: .infinity)
            .padding(.horizontal, 36)

            HStack {
                if o.page == .welcome {
                    Button("Skip setup") { setup.skip() }.buttonStyle(GlassButtonStyle(primary: false))
                } else if o.page != .done {
                    Button("Back") { setup.back() }.buttonStyle(GlassButtonStyle(primary: false)).disabled(!o.canGoBack)
                }
                Spacer()
                Button(o.nextLabel) { setup.next() }
                    .buttonStyle(GlassButtonStyle())
                    .disabled(!o.canGoNext)
                    .keyboardShortcut(.defaultAction)
                    .confirmationDialog(Onboarding.removalTitle(setup.confirmRemoval ?? []), isPresented: Binding(
                        get: { setup.confirmRemoval != nil }, set: { if !$0 { setup.confirmRemoval = nil } }
                    )) {
                        Button("Remove", role: .destructive) { setup.confirmRemoval = nil; setup.next(confirmed: true) }
                        Button("Cancel", role: .cancel) { setup.confirmRemoval = nil }
                    } message: {
                        Text(RemoveText.message)
                    }
            }
            .padding(22)
        }
    }

    var welcome: some View {
        VStack(spacing: 14) {
            AppIcon(size: 84)
            Text("Welcome to TokenVoice").font(.system(size: 27, weight: .medium)).tracking(-1)
            Text("TokenVoice reads your coding agents' replies aloud. Setting up takes about a minute: hooks for your agents, a shell alias, and the voices.")
                .font(.system(size: 12.5)).foregroundStyle(p.muted).multilineTextAlignment(.center)
        }
    }

    func picks(_ o: Onboarding, title: String) -> some View {
        VStack(alignment: .leading, spacing: 14) {
            Text(title).font(.system(size: 23, weight: .medium)).tracking(-0.8)
            VStack(spacing: 0) {
                ForEach(Array(o.items(on: o.page).enumerated()), id: \.element.id) { i, it in
                    Row(first: i == 0) {
                        Checkbox(on: o.isTicked(it), enabled: o.canTick(it)) { setup.toggle(it.item) }
                        Tile(icon: icon(for: it.item), positive: it.state == .installed, logo: BrandLogo(rawValue: it.item))
                        VStack(alignment: .leading, spacing: 2) {
                            Text(it.title).font(.system(size: 14, weight: .medium))
                            Text(it.notFound ? "Not found on this Mac" : o.toRemove.contains(it.item) ? "Will be removed"
                                 : it.state == .installed ? "Already set up" : it.blurb)
                                .font(.system(size: 12)).foregroundStyle(p.muted)
                        }
                        Spacer()
                        if o.running != nil && o.pending(it) {
                            ProgressView().controlSize(.small)
                        }
                    }
                    .opacity(it.notFound ? 0.55 : 1)
                }
            }
            .glassPanel(16)
            if let e = o.error { ErrorLine(text: e) }
        }
    }

    func voices(_ o: Onboarding) -> some View {
        let m = o.models
        let total = m?.totalBytes ?? 0
        let mb = o.downloading && total > 0 ? total / 1_000_000 : o.downloadMegabytes
        return VStack(spacing: 14) {
            Tile(icon: "waveform", positive: true, size: 54)
            Text(o.downloading ? "Downloading the voices" : "Download the voices").font(.system(size: 23, weight: .medium)).tracking(-0.8)
            Text("\(mb > 0 ? "\(mb) MB, once" : "Downloaded once"). Everything runs on this Mac afterwards.")
                .font(.system(size: 12)).foregroundStyle(p.muted)
            if let langs = o.catalog?.languages, !o.downloading && !o.modelsPresent {
                HStack(spacing: 14) {
                    ForEach(langs) { lang in
                        HStack(spacing: 6) {
                            Checkbox(on: o.languages.contains(lang.code), enabled: o.canTickLanguage(lang.code)) {
                                setup.onboarding?.toggleLanguage(lang.code)
                            }
                            Text(lang.name).font(.system(size: 12))
                        }
                        .help(lang.required ? "\(lang.name) is always downloaded" : "\(lang.megabytes) MB")
                    }
                }
                .padding(.top, 4)
            }
            ProgressTrack(fraction: m?.fraction ?? 0, height: 6).padding(.top, 6)
            Text(m?.label ?? "Not downloaded yet").font(.system(size: 11)).monospacedDigit()
                .foregroundStyle(p.muted)
            if let e = o.error { ErrorLine(text: e) }
            if !o.downloading && !o.modelsPresent {
                HStack(spacing: 8) {
                    Checkbox(on: o.downloadTicked) { setup.onboarding?.downloadTicked.toggle() }
                    Text("Download now").font(.system(size: 12))
                }
                .padding(.top, 4)
            }
        }
    }

    func listen(_ o: Onboarding) -> some View {
        let playing = setup.testPlaying || (o.running == .speakTest && !setup.testLoaded)
        return VStack(spacing: 18) {
            Text("Hear it").font(.system(size: 23, weight: .medium)).tracking(-0.8)
            TimelineView(.animation(paused: !setup.testPlaying)) { ctx in
                let t = setup.clock?.position(at: ctx.date)
                Wave(levels: setup.testLoaded ? setup.timeline.flatMap { tl in t.map { Wave.levels(tl, at: $0, bars: 32) } } : nil)
            }
            Button { setup.playPause() } label: {
                Icon(name: playing ? "pause.fill" : "play.fill", size: 17).foregroundStyle(p.buttonInk)
                    .offset(x: playing ? 0 : 1.5)
                    .frame(width: 52, height: 52).background(Circle().fill(p.button))
                    .shadow(color: rgba(Brand.shadow, 0x30), radius: 12, y: 8)
                    .contentShape(Circle())
            }
            .buttonStyle(.plain)
            .help(playing ? "Pause" : "Play the test sentence")
            .accessibilityLabel(playing ? "Pause" : "Play")
            TimelineView(.animation(paused: !setup.testPlaying)) { ctx in
                spoken(o, at: setup.clock?.position(at: ctx.date))
                    .font(.system(size: 13)).multilineTextAlignment(.center)
                    .frame(maxWidth: 340, minHeight: 36)
            }
            if let e = o.error { ErrorLine(text: e) }
        }
    }

    /// The test sentence, written out as it is spoken. The part still to come is drawn clear,
    /// so the lines don't move. Before the first play it shows muted; after it, whole.
    func spoken(_ o: Onboarding, at t: Double?) -> Text {
        if setup.testLoaded, let tl = setup.timeline, let t {
            let chars = Array(tl.text)
            let n = min(chars.count, tl.spokenCount(at: t))
            return Text(String(chars[..<n])).foregroundStyle(p.ink) + Text(String(chars[n...])).foregroundStyle(.clear)
        }
        return Text(setup.timeline?.text ?? Onboarding.testSentence).foregroundStyle(o.played ? p.ink : p.muted)
    }

    func done(_ o: Onboarding) -> some View {
        VStack(spacing: 14) {
            Tile(icon: "checkmark", positive: true, size: 54)
            Text("You're set").font(.system(size: 27, weight: .medium)).tracking(-1)
            Text(o.doneMessage)
                .font(.system(size: 12)).foregroundStyle(p.muted).multilineTextAlignment(.center)
            if let command = o.sourceCommand { SourceNote(command: command) }
            if o.codexInstalled { CodexTrustNote() }
        }
    }
}

/// A Terminal window open before setup lacks the aliases until it reads the rc file again (S26).
struct SourceNote: View {
    @Environment(\.gw) var p
    let command: String
    @State private var copied = false

    var body: some View {
        VStack(alignment: .leading, spacing: 6) {
            Text("In a window that was already open, run:")
                .font(.system(size: 11)).foregroundStyle(p.muted)
            HStack(spacing: 8) {
                Text(command).font(.system(size: 12, design: .monospaced)).textSelection(.enabled)
                Spacer(minLength: 8)
                Button {
                    NSPasteboard.general.clearContents()
                    NSPasteboard.general.setString(command, forType: .string)
                    copied = true
                } label: {
                    Label(copied ? "Copied" : "Copy", systemImage: copied ? "checkmark" : "doc.on.doc")
                        .font(.system(size: 11))
                }
                .buttonStyle(.borderless)
                .help("Copy \(command)")
            }
        }
        .frame(maxWidth: 340, alignment: .leading)
        .glassPanel(14)
    }
}

/// Codex runs hooks only after you trust them once (S5 finding).
struct CodexTrustNote: View {
    @Environment(\.gw) var p
    var body: some View {
        HStack(alignment: .top, spacing: 11) {
            Tile(icon: "hand.raised", size: 30)
            VStack(alignment: .leading, spacing: 3) {
                Text("One more step for Codex").font(.system(size: 12, weight: .semibold))
                Text("Codex runs a new hook only after you trust it. Start Codex, type /hooks and trust the TokenVoice hook.")
                    .font(.system(size: 11)).foregroundStyle(p.muted).fixedSize(horizontal: false, vertical: true)
            }
        }
        .glassPanel(14)
    }
}

/// The confirmation before Apply removes what was unticked.
enum RemoveText {
    static let message = "Their TokenVoice hooks, aliases or links are taken out. You can add them again in Integrations."
}
