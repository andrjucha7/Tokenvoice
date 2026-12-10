import TokenVoiceCore
import AppKit
import SwiftUI

/// The floating overview panel in the Glass Panel style. Rendering only: every rule
/// lives in tokenvoiced, and the panel logic (status, progress, summary) in TokenVoiceCore.
struct OverviewView: View {
    @ObservedObject var model: Model
    let close: () -> Void

    var body: some View {
        Themed { Window(model: model, close: close) }
    }

    struct Window: View {
        @ObservedObject var model: Model
        let close: () -> Void
        @Environment(\.theme) var t

        var body: some View {
            VStack(spacing: 0) {
                Header(model: model, close: close)
                    .padding(.horizontal, 16).padding(.top, 16).padding(.bottom, 14)
                ScrollView {
                    VStack(alignment: .leading, spacing: 14) { content }
                        .padding(.horizontal, 16).padding(.bottom, 4)
                        .alwaysShowsScroller()
                }
                .scrollIndicators(.visible)
                // Under the list, not over it, so it never covers the player's controls.
                UndoButtons(model: model).padding(.horizontal, 16).padding(.top, 8)
                    .animation(.easeOut(duration: 0.2), value: model.state?.revoking.map(\.id))
                Footer().padding(.horizontal, 16).padding(.top, 10).padding(.bottom, 14)
            }
            .font(.system(size: 13))
            .foregroundStyle(t.text)
            .glass()
            .frame(minWidth: 340, minHeight: 260)
        }

        @ViewBuilder var content: some View {
            ForEach(model.notes, id: \.self) { WarnLine(text: $0) }
            UnwrappedHintCard(model: model)
            if let e = model.downloadError { WarnLine(text: e) }
            if let problem = model.problem {
                NotRunning(title: "Can't read tokenvoiced", text: problem)
            } else if !model.reachable {
                NotRunning(title: "tokenvoiced isn't running",
                           text: "TokenVoice restarts it on its own. If this message stays, check the log.")
            } else if let state = model.state {
                if state.sessions.isEmpty {
                    VStack(alignment: .leading, spacing: 6) {
                        Text("No wrapped sessions yet").font(.system(size: 13, weight: .semibold))
                        Text("Start one in any terminal:").foregroundStyle(t.muted)
                        Text("tokenvoice run claude").font(.system(size: 12, design: .monospaced))
                            .textSelection(.enabled)
                            .padding(.horizontal, 8).padding(.vertical, 4)
                            .background(RoundedRectangle(cornerRadius: 6, style: .continuous).fill(t.fill2))
                        Text("Unwrapped sessions stay silent.").foregroundStyle(t.muted)
                    }
                    .padding(14)
                    .frame(maxWidth: .infinity, alignment: .leading)
                    .card()
                } else {
                    PlayerCard(model: model, state: state)
                    VStack(alignment: .leading, spacing: 4) {
                        SectionLabel(text: "Sessions", color: t.label).padding(.horizontal, 4).padding(.bottom, 4)
                        ForEach(state.sessions) { SessionGroup(model: model, state: state, session: $0) }
                    }
                }
            }
        }
    }
}

// MARK: - Header and footer

struct Header: View {
    @ObservedObject var model: Model
    let close: () -> Void
    @Environment(\.theme) var t

    var voiceOn: Bool { model.state?.voice ?? false }

    var summary: String {
        if model.problem != nil || !model.reachable { return "tokenvoiced isn't running" }
        return model.state?.panelSummary ?? "Connecting…"
    }

    var body: some View {
        HStack(spacing: 8) {
            Text(summary).font(.system(size: 12)).foregroundStyle(t.muted).lineLimit(1)
                .frame(maxWidth: .infinity, alignment: .leading)
            if model.reachable, let label = model.state?.settingsLabel {
                Pill(text: label, mono: true).help("Speed · volume")
            }
            GlassSwitch(isOn: voiceOn, off: t.wave) { model.setVoice(!voiceOn) }
                .disabled(!model.reachable || model.state == nil)
                .opacity(model.reachable ? 1 : 0.4)
                .help("Voice on/off  ⌃⌥M")
                .accessibilityLabel("Voice")
            StyleButton()
            CloseButton(action: close)
        }
        .background(WindowDragArea())
    }
}

/// Switches the panel between Glass and Parchment; the choice is remembered.
struct StyleButton: View {
    @AppStorage(PanelStyle.key) var style: PanelStyle = .glass

    var body: some View {
        SquareButton(icon: style == .glass ? "sun.max.fill" : "moon.fill", size: 11) { style = style.other }
            .help("Switch to \(style.other.name)")
            .accessibilityLabel("Switch to the \(style.other.name) style")
    }
}

struct CloseButton: View {
    let action: () -> Void

    var body: some View {
        SquareButton(icon: "xmark", size: 10, action: action)
            .help("Hide  ⌃⌥V")
            .accessibilityLabel("Hide the overview")
    }
}

struct Footer: View {
    @Environment(\.theme) var t

    var body: some View {
        Grid(alignment: .leading, horizontalSpacing: 12, verticalSpacing: 8) {
            GridRow { hint("⌃⌥V", "Panel"); hint("⌃⌥Space", "Pause") }
            GridRow { hint("⌃⌥R", "Replay"); hint("⌃⌥M", "Voice") }
        }
        .font(.system(size: 12))
        .foregroundStyle(t.muted)
        .frame(maxWidth: .infinity, alignment: .leading)
        .padding(.top, 10)
        .overlay(alignment: .top) { Rectangle().fill(t.sep).frame(height: 1) }
    }

    func hint(_ keys: String, _ what: String) -> some View {
        HStack(spacing: 6) { Kbd(keys: keys); Text(what).lineLimit(1).fixedSize() }
            .frame(maxWidth: .infinity, alignment: .leading)
    }
}

// MARK: - Player

struct PlayerCard: View {
    @ObservedObject var model: Model
    let state: SpeakState
    @Environment(\.theme) var t

    var body: some View {
        let playback = state.playback
        let now = playback.loadedReply, playing = playback.playing == true
        let np = state.nowPlaying
        VStack(spacing: 14) {
            VStack(alignment: .leading, spacing: 10) {
                HStack(spacing: 6) {
                    Text(title(now)).font(.system(size: 13, weight: .semibold)).lineLimit(1)
                        .help(now?.session.path ?? "")
                    if let now { Badge(text: now.reply.lang) }
                    Spacer(minLength: 0)
                    if now != nil {
                        Text(playing ? "Speaking" : "Paused")
                            .font(.system(size: 12, weight: .medium)).foregroundStyle(t.accentText)
                    }
                }
                Text(sentence(now))
                    .font(.system(size: 15))
                    .lineSpacing(4)
                    .foregroundStyle(now == nil ? t.muted : t.text)
                    .fixedSize(horizontal: false, vertical: true)
                    .frame(maxWidth: .infinity, alignment: .leading)
                if !state.voice {
                    Button("Turn voice on") { model.setVoice(true) }
                        .buttonStyle(CapsuleButtonStyle(primary: true))
                }
                if let now, let err = np.error { WarnLine(text: err).id(now.reply.id) }
                if let note = state.cardLanguageNote { LanguageNoteLine(model: model, note: note) }
                VStack(spacing: 4) {
                    Waveform(seed: now?.reply.id, played: now == nil ? 0 : played(np))
                    HStack {
                        Text(SpeakState.clock(now == nil ? 0 : np.positionS))
                        Spacer()
                        Text(now == nil ? "0:00" : np.lengthText)
                    }
                    .font(.system(size: 11, design: .monospaced))
                    .foregroundStyle(t.label)
                }
            }
            .padding(14)
            .card()
            .accessibilityElement(children: .contain)
            .accessibilityLabel("Player")
            transport(enabled: now != nil, playing: playing)
            SpeedRow(model: model, speed: state.speed)
            VolumeRow(model: model, volume: state.volume)
        }
    }

    func title(_ now: SpeakState.Playback.Loaded?) -> String {
        if !state.voice { return "Voice off" }
        return now?.session.shortLabel ?? "Nothing playing"
    }

    func sentence(_ now: SpeakState.Playback.Loaded?) -> String {
        if !state.voice { return "Replies are still saved below. Turning the voice back on stays quiet until the next new reply." }
        if let now { return state.nowPlaying.sentence ?? now.reply.title }
        return state.armed != nil
            ? "The reply plays as soon as its session gets focus."
            : "The next reply in the focused session plays here."
    }

    /// Share heard so far, unrounded so the waveform fills bar by bar.
    func played(_ np: SpeakState.NowPlaying) -> Double {
        np.bufferedS > 0 ? min(1, np.positionS / np.bufferedS) : 0
    }

    func transport(enabled: Bool, playing: Bool) -> some View {
        HStack(spacing: 12) {
            Button { model.command("replay") } label: { Icon(name: "arrow.counterclockwise", size: 15) }
                .buttonStyle(ChipButtonStyle(height: 42, circle: true))
                .help("Replay the reply  ⌃⌥R").accessibilityLabel("Replay the reply")
            Button("−5s") { model.command("back") }
                .buttonStyle(ChipButtonStyle())
                .help("Back 5 seconds  ⌃⌥←").accessibilityLabel("Back 5 seconds")
            Button { model.command("toggle") } label: {
                Icon(name: playing ? "pause.fill" : "play.fill", size: 20, weight: .bold)
                    .offset(x: playing ? 0 : 1.5)
            }
            .buttonStyle(RoundButtonStyle(size: 58, primary: true))
            .help((playing ? "Pause" : "Continue") + "  ⌃⌥Space")
            .accessibilityLabel(playing ? "Pause" : "Continue")
            Button("+5s") { model.command("forward") }
                .buttonStyle(ChipButtonStyle())
                .help("Forward 5 seconds  ⌃⌥→").accessibilityLabel("Forward 5 seconds")
            Color.clear.frame(width: 42, height: 42)
        }
        .frame(maxWidth: .infinity)
        .disabled(!enabled)
    }
}

/// 44 rounded bars shaped like speech; the part already heard turns blue.
struct Waveform: View {
    @Environment(\.theme) var t
    let seed: String?
    let played: Double

    static let count = 44

    /// Bar heights in points, the same for a reply every time it's shown.
    static func heights(_ seed: String?) -> [CGFloat] {
        guard let seed else { return Array(repeating: 3, count: count) }
        var h: UInt32 = 0
        for u in seed.unicodeScalars { h = h &* 31 &+ u.value }
        return (0..<count).map { k in
            h = h &* 1_103_515_245 &+ 12345
            let r = Double(h) / 4_294_967_296
            let env = pow(sin(.pi * (Double(k) + 0.5) / Double(count)), 0.6)
            return CGFloat((8 + env * (6 + r * 22)).rounded())
        }
    }

    var body: some View {
        let hs = Self.heights(seed)
        let lit = Int((played * Double(Self.count)).rounded(.down))
        HStack(alignment: .center, spacing: 2) {
            ForEach(0..<Self.count, id: \.self) { k in
                RoundedRectangle(cornerRadius: 2, style: .continuous)
                    .fill(k < lit ? AnyShapeStyle(t.heardFill) : AnyShapeStyle(t.wave))
                    .frame(maxWidth: .infinity)
                    .frame(height: hs[k])
            }
        }
        .frame(height: 36)
        .animation(.easeOut(duration: 0.25), value: lit)
        .accessibilityElement()
        .accessibilityLabel("Speech position")
        .accessibilityValue("\(Int(played * 100)) percent")
    }
}

/// Speed as a segmented control with every step tokenvoiced accepts.
struct SpeedRow: View {
    @ObservedObject var model: Model
    let speed: Double
    @Environment(\.theme) var t

    var body: some View {
        HStack(spacing: 4) {
            ForEach(SpeakState.speeds, id: \.self) { v in
                let on = v == speed
                Button { model.set("speed", value: v) } label: {
                    Text(SpeakState.speedText(v))
                        .font(.system(size: 12, weight: on ? .medium : .regular, design: .monospaced))
                        .foregroundStyle(on ? t.onAccent : t.muted)
                        .frame(maxWidth: .infinity).frame(height: 32)
                        .background {
                            if on {
                                RoundedRectangle(cornerRadius: 9, style: .continuous).fill(t.accentFill)
                                    .shadow(color: t.accent.opacity(0.3), radius: 7, y: 6)
                            }
                        }
                        .contentShape(Rectangle())
                }
                .buttonStyle(.plain)
                .accessibilityLabel("Speed \(SpeakState.speedText(v))")
                .accessibilityAddTraits(on ? .isSelected : [])
            }
        }
        .padding(4)
        .background(RoundedRectangle(cornerRadius: 12, style: .continuous).fill(t.fill2))
        .help("Speed: faster ⌃⌥+ · slower ⌃⌥-")
    }
}

/// Volume as a slider that snaps to the 10% steps tokenvoiced accepts.
struct VolumeRow: View {
    @ObservedObject var model: Model
    let volume: Int
    @Environment(\.theme) var t

    var body: some View {
        HStack(spacing: 10) {
            Text("Volume").font(.system(size: 12)).foregroundStyle(t.muted)
            StepSlider(value: volume, track: t.sep, ink: t.muted) { v in
                model.set("volume", value: Double(v))
            }
        }
        .padding(.horizontal, 4)
        .help("Louder ⌃⌥↑ · quieter ⌃⌥↓")
        .accessibilityElement()
        .accessibilityLabel("Volume")
        .accessibilityValue("\(volume) percent")
        .accessibilityAdjustableAction { dir in
            let i = SpeakState.volumes.firstIndex(of: volume) ?? SpeakState.volumes.count - 1
            let j = dir == .increment ? min(i + 1, SpeakState.volumes.count - 1) : max(i - 1, 0)
            model.set("volume", value: Double(SpeakState.volumes[j]))
        }
    }

}

// MARK: - Sessions

/// A session as an inset group: a small header, then its replies, newest last.
/// `history` is the main window's Sessions section (S17): the path under the label and a chevron that
/// opens every stored reply, newest first; `open` holds it open while a search runs.
/// `dismissed` marks a session the panel hides, with "Show in panel".
struct SessionGroup: View {
    @ObservedObject var model: Model
    let state: SpeakState
    let session: SpeakState.Session
    var history = false
    var dismissed = false
    var open = false
    @Environment(\.theme) var t
    @State var hover = false
    @State var unfolded = false

    /// The replies show: always in the panel, in history once unfolded or while searching.
    var showsReplies: Bool { !history || unfolded || open }

    var body: some View {
        let status = session.status
        let playing = state.pulses(session)
        VStack(alignment: .leading, spacing: 4) {
            HStack(spacing: 10) {
                if history {
                    Icon(name: "chevron.right", size: 10).foregroundStyle(t.muted)
                        .rotationEffect(.degrees(showsReplies ? 90 : 0))
                        .frame(width: 12)
                }
                StatusDot(status: status, pulsing: model.panelVisible && playing)
                VStack(alignment: .leading, spacing: 1) {
                    Text(session.shortLabel).font(.system(size: 13, weight: .medium)).foregroundStyle(t.text)
                    Text(session.subtitle(playing: playing)).font(.system(size: 11)).foregroundStyle(t.muted)
                    if history {
                        Text(session.path).font(.system(size: 11, design: .monospaced)).foregroundStyle(t.label)
                            .truncationMode(.middle)
                    }
                }
                .lineLimit(1).truncationMode(.tail)
                .help(session.path)
                .frame(maxWidth: .infinity, alignment: .leading)
                if session.pending != nil { Pill(text: "New", fill: t.ok, ink: .white) }
                if dismissed { Pill(text: "Dismissed") }
                if history && !dismissed, let catalog = state.catalog { voiceMenu(catalog) }
                if session.live && (hover || session.muted) { muteButton }
                if hover {
                    if !dismissed {
                        HeaderButton(icon: "minus") { model.dismiss(session.id) }
                            .help("Hide until its next reply")
                            .accessibilityLabel("Dismiss \(session.shortLabel)")
                    }
                    HeaderButton(icon: "xmark") { model.revoke(session.id) }
                        .help("Remove this session and delete its replies")
                        .accessibilityLabel("Remove \(session.shortLabel)")
                } else if history {
                    Text(session.replies.count == 1 ? "1 reply" : "\(session.replies.count) replies")
                        .font(.system(size: 11)).foregroundStyle(t.label).monospacedDigit()
                } else if let last = session.replies.last {
                    TimelineView(.everyMinute) { _ in
                        Text(ReplyRow.ago(last.date)).font(.system(size: 11, design: .monospaced)).foregroundStyle(t.label)
                    }
                }
                if dismissed {
                    Button("Show in panel") { model.show(session.id) }
                        .buttonStyle(.plain).font(.system(size: 12, weight: .semibold)).foregroundStyle(t.accentText)
                        .help("Show this session in the panel again")
                        .accessibilityLabel("Show \(session.shortLabel) in panel")
                }
            }
            .padding(.horizontal, 12)
            .frame(minHeight: 50)
            .contentShape(Rectangle())
            .onHover { hover = $0 }
            .onTapGesture { if history && !open { withAnimation(.easeOut(duration: 0.15)) { unfolded.toggle() } } }
            .accessibilityAction(named: showsReplies ? "Collapse" : "Expand") {
                if history && !open { withAnimation(.easeOut(duration: 0.15)) { unfolded.toggle() } }
            }
            if showsReplies { replies(status: status) }
        }
        .accessibilityElement(children: .contain)
        .accessibilityLabel("\(session.label), \(status.rawValue)\(session.muted ? ", muted" : "")")
    }

    func replies(status: SpeakState.Session.Status) -> some View {
        VStack(spacing: 0) {
            if session.replies.isEmpty {
                Text("No replies yet").foregroundStyle(t.muted)
                    .frame(maxWidth: .infinity, minHeight: 30, alignment: .leading)
                    .padding(.horizontal, 10)
            }
            let expanded = model.expanded.contains(session.id)
            let toggle = history ? nil : session.toggleText(expanded: expanded)
            if let toggle {
                MoreRow(text: toggle, expanded: expanded) { model.toggleExpanded(session.id) }
            }
            let replies = history ? session.replies : session.shownReplies(expanded: expanded)
            ForEach(Array(replies.enumerated()), id: \.element.id) { i, r in
                ReplyRow(reply: r, state: state, ended: status == .ended,
                         pending: session.pending == r.id, open: { model.open(r.id) },
                         download: { model.download(lang: $0) })
                    .overlay(alignment: .top) {
                        if i > 0 || toggle != nil { Rectangle().fill(t.sep).frame(height: 0.5).padding(.leading, 33) }
                    }
            }
        }
        .card(12, clip: true)  // the rows' hover and playing highlight stay inside the rounded corners
        .opacity(session.muted ? 0.5 : 1)
        .padding(.bottom, 6)
    }

    /// The session's own voice (S10): "Language voice" follows Voices. Every voice is for everyone (D24).
    func voiceMenu(_ catalog: SpeakState.Catalog) -> some View {
        let name = catalog.sessionVoiceName(session.voiceId)
        return Menu {
            Button("Language voice") { model.setVoice(session: session.id, voiceId: nil) }
            ForEach(catalog.groups, id: \.label) { g in
                Section(g.label) {
                    ForEach(g.voices) { v in
                        Button(v.name) { model.setVoice(session: session.id, voiceId: v.id) }
                    }
                }
            }
        } label: {
            Text(name).font(.system(size: 11))
        }
        .menuStyle(.borderlessButton)
        .fixedSize()
        .help("This session's own voice")
        .accessibilityLabel("Voice for \(session.shortLabel): \(name)")
    }

    var muteButton: some View {
        MuteButton(muted: session.muted) { model.mute(session: session.id, muted: !session.muted) }
            .help(session.muted ? "Unmute this session  ⌃⌥⇧M" : "Mute this session  ⌃⌥⇧M")
            .accessibilityLabel(session.muted ? "Unmute \(session.shortLabel)" : "Mute \(session.shortLabel)")
    }
}

/// A small icon button for the session header, like the mute button.
struct HeaderButton: View {
    @Environment(\.theme) var t
    let icon: String
    let action: () -> Void
    @State var hover = false

    var body: some View {
        Button(action: action) {
            Icon(name: icon, size: 10)
                .foregroundStyle(hover ? t.text : t.muted)
                .frame(width: 22, height: 22)
                .background(RoundedRectangle(cornerRadius: 6, style: .continuous).fill(hover ? t.fill2 : .clear))
                .contentShape(Rectangle())
        }
        .buttonStyle(.plain)
        .onHover { hover = $0 }
    }
}

/// The red undo buttons at the bottom of the panel and the main window, one per revoke still in
/// its 5 s: the undo symbol, "Undo" and the seconds left. The tooltip names the session.
struct UndoButtons: View {
    @ObservedObject var model: Model

    var body: some View {
        VStack(spacing: 6) {
            ForEach(model.state?.revoking ?? []) { UndoButton(model: model, revoking: $0) }
        }
    }
}

struct UndoButton: View {
    @ObservedObject var model: Model
    let revoking: SpeakState.Revoking
    @State var hover = false

    var body: some View {
        TimelineView(.periodic(from: .now, by: 0.5)) { ctx in
            let left = revoking.secondsLeft(now: ctx.date)
            Button { model.undo(revoking.id) } label: {
                HStack(spacing: 8) {
                    Icon(name: "arrow.uturn.backward", size: 11)
                    Text("Undo").font(.system(size: 12, weight: .semibold))
                    Text("\(left) s").font(.system(size: 11)).monospacedDigit().opacity(0.8)
                }
                .foregroundStyle(.white)
                .padding(.horizontal, 12).frame(height: 30)
                .background(Capsule().fill(Color(nsColor: .systemRed).opacity(hover ? 1 : 0.92)))
                .shadow(color: .black.opacity(0.18), radius: 6, y: 2)
                .contentShape(Capsule())
            }
            .buttonStyle(.plain)
            .onHover { hover = $0 }
            .disabled(left == 0)
            .help("\(revoking.toastText). Click to undo.")
            .accessibilityLabel("Undo removing \(revoking.label)")
        }
        .transition(.move(edge: .bottom).combined(with: .opacity))
    }
}

struct MuteButton: View {
    @Environment(\.theme) var t
    let muted: Bool
    let action: () -> Void
    @State var hover = false

    var body: some View {
        Button(action: action) {
            Icon(name: muted ? "speaker.slash.fill" : "speaker.wave.2.fill", size: 11)
                .foregroundStyle(muted ? t.err : hover ? t.text : t.muted)
                .frame(width: 22, height: 22)
                .background(RoundedRectangle(cornerRadius: 6, style: .continuous).fill(hover ? t.fill2 : .clear))
                .contentShape(Rectangle())
        }
        .buttonStyle(.plain)
        .onHover { hover = $0 }
    }
}

/// Current: green with a soft ring, pulsing while its reply plays (still under Reduce Motion).
/// Live: blue (the accent). Ended: a grey ring. The word is in the tooltip.
struct StatusDot: View {
    @Environment(\.theme) var t
    let status: SpeakState.Session.Status
    var pulsing = false
    @Environment(\.accessibilityReduceMotion) var still
    @State var beat = false

    var body: some View {
        let c = t.color(status.tone)
        Group {
            if status.hollow { Circle().strokeBorder(c, lineWidth: 1) } else { Circle().fill(c) }
        }
        .frame(width: 9, height: 9)
        .background { if status == .focused { Circle().fill(c.opacity(0.18)).padding(-4) } }
        .background {
            if pulsing && !still {
                Circle().fill(c)
                    .scaleEffect(beat ? 2.4 : 1).opacity(beat ? 0 : 0.6)
                    .onAppear {
                        beat = false
                        withAnimation(.easeOut(duration: 1.1).repeatForever(autoreverses: false)) { beat = true }
                    }
                    .onDisappear { beat = false }
            }
        }
        .help(status.rawValue.capitalized)
    }
}

/// "Show 7 more ⌄" opens a compact session's older replies above the newest few;
/// "Show fewer ⌃" in the same spot folds them back.
struct MoreRow: View {
    @Environment(\.theme) var t
    let text: String
    let expanded: Bool
    let action: () -> Void
    @State var hover = false

    var body: some View {
        Button(action: action) {
            HStack(spacing: 5) {
                Text(text)
                Icon(name: expanded ? "chevron.up" : "chevron.down", size: 8, weight: .semibold)
                Spacer()
            }
            .font(.system(size: 11, weight: .medium))
            .foregroundStyle(hover ? t.text : t.muted)
            .padding(.horizontal, 10)
            .frame(height: 24)
            .contentShape(Rectangle())
        }
        .buttonStyle(.plain)
        .onHover { hover = $0 }
        .accessibilityLabel(text)
    }
}

struct ReplyRow: View {
    @Environment(\.theme) var t
    let reply: SpeakState.Reply
    let state: SpeakState
    let ended: Bool
    let pending: Bool
    let open: () -> Void
    let download: (String) -> Void
    @State var hover = false

    var mark: SpeakState.ReplyMark? { state.mark(of: reply) }
    var isArmed: Bool { state.armed == reply.id }

    var body: some View {
        Button(action: open) {
            HStack(spacing: 9) {
                icon.frame(width: 14, height: 14).foregroundStyle(t.accentText)
                Text(reply.title)
                    .foregroundStyle(ended ? t.muted : t.text)
                    .lineLimit(1).truncationMode(.tail)
                    .frame(maxWidth: .infinity, alignment: .leading)
                if reply.lang != "en" { Badge(text: reply.lang) }
                trailing
            }
            .padding(.horizontal, 10)
            .frame(height: 30)
            .background(mark != nil ? t.accent.opacity(0.12) : hover ? t.fill2 : .clear)
            .contentShape(Rectangle())
        }
        .buttonStyle(.plain)
        .onHover { hover = $0 }
        .help(ended ? "This session has ended" : reply.title)
        .accessibilityLabel(reply.title)
    }

    @ViewBuilder var trailing: some View {
        if let note = state.languageNote(for: reply) {
            HStack(spacing: 6) {
                Text(note.text).font(.system(size: 11, weight: .medium)).foregroundStyle(t.muted).lineLimit(1)
                if note.canDownload {
                    Button("Download") { download(note.lang) }.buttonStyle(ChipButtonStyle(height: 22))
                        .help("Download this language's voices, then press play")
                }
            }
        } else if let mark {
            Text(mark == .playing ? "Playing" : "Paused")
                .font(.system(size: 11, weight: .semibold)).foregroundStyle(t.accentText)
        } else if isArmed || pending {
            HStack(spacing: 3) { Icon(name: "hourglass", size: 9); Text("Waiting") }
                .font(.system(size: 11, weight: .medium)).foregroundStyle(t.muted)
        } else {
            TimelineView(.everyMinute) { _ in
                Text(Self.ago(reply.date)).font(.system(size: 11)).monospacedDigit().foregroundStyle(t.muted)
            }
        }
    }

    @ViewBuilder var icon: some View {
        if mark == .playing { Equalizer() }
        else if mark == .paused { Icon(name: "pause.fill", size: 10) }
        else if isArmed { Icon(name: "hourglass", size: 10) }
        else { Icon(name: "play.fill", size: 10) }
    }

    /// "now", "12m", "3h", "2d".
    static func ago(_ date: Date) -> String {
        let s = Int(Date().timeIntervalSince(date))
        if s < 60 { return "now" }
        if s < 3600 { return "\(s / 60)m" }
        if s < 86400 { return "\(s / 3600)h" }
        return "\(s / 86400)d"
    }
}

/// Three rounded bars rising and falling while a reply plays.
struct Equalizer: View {
    @Environment(\.accessibilityReduceMotion) var still

    var body: some View {
        TimelineView(.periodic(from: .now, by: 0.3)) { tl in
            let frame = still ? 1 : Int(tl.date.timeIntervalSinceReferenceDate / 0.3)
            let steps: [CGFloat] = [0.35, 1, 0.6]
            HStack(alignment: .center, spacing: 1.5) {
                ForEach(0..<3, id: \.self) { i in
                    Capsule().fill(.foreground).frame(width: 2.5, height: 12 * steps[(frame + i) % 3])
                }
            }
            .frame(height: 12)
            .animation(.easeInOut(duration: 0.25), value: frame)
        }
        .accessibilityHidden(true)
    }
}

// MARK: - Alerts

/// "Spanish isn't downloaded" with Download, under the card's text (S24).
struct LanguageNoteLine: View {
    @Environment(\.theme) var t
    let model: Model  // only for Download; the note itself comes from the card
    let note: SpeakState.LanguageNote

    var body: some View {
        HStack(spacing: 8) {
            Icon(name: "arrow.down.circle", size: 11)
            Text(note.text).font(.system(size: 12, weight: .medium))
            if note.canDownload {
                Button("Download") { model.download(lang: note.lang) }.buttonStyle(CapsuleButtonStyle(primary: true))
            }
        }
        .foregroundStyle(t.muted)
    }
}

struct WarnLine: View {
    @Environment(\.theme) var t
    let text: String

    var body: some View {
        HStack(alignment: .firstTextBaseline, spacing: 6) {
            Icon(name: "exclamationmark.triangle.fill", size: 11)
            Text(text).fixedSize(horizontal: false, vertical: true)
        }
        .font(.system(size: 12, weight: .medium))
        .foregroundStyle(t.err)
    }
}

struct NotRunning: View {
    @Environment(\.theme) var t
    let title: String
    let text: String

    var body: some View {
        VStack(alignment: .leading, spacing: 6) {
            HStack(spacing: 8) {
                Icon(name: "exclamationmark.triangle.fill", size: 15).foregroundStyle(t.err)
                Text(title).font(.system(size: 13, weight: .semibold))
            }
            Text(text).foregroundStyle(t.muted).fixedSize(horizontal: false, vertical: true)
            Button("Open log") {
                NSWorkspace.shared.open(Paths.dataDir.appendingPathComponent("tokenvoiced.log"))
            }
            .buttonStyle(CapsuleButtonStyle()).padding(.top, 4)
        }
        .padding(14)
        .frame(maxWidth: .infinity, alignment: .leading)
        .card()
    }
}
