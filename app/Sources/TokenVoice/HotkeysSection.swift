import TokenVoiceCore
import AppKit
import SwiftUI

// MARK: - Hotkeys (S16)

/// One row per action: its shortcut, a field that records a new one, warnings and reset.
struct HotkeysSection: View {
    @Environment(\.gw) var p
    @ObservedObject var shortcuts: Shortcuts

    var body: some View {
        VStack(alignment: .leading, spacing: 16) {
            if let e = shortcuts.writeError { ErrorLine(text: e) }
            VStack(alignment: .leading, spacing: 0) {
                PanelTitle(title: "Global hotkeys") { Text("Click a shortcut, then press the new keys") }
                ForEach(Array(HotkeyAction.allCases.enumerated()), id: \.element) { i, a in
                    Row(first: i == 0) { row(a) }
                }
            }
            .glassPanel()
            HStack {
                Spacer()
                Button("Reset all") { shortcuts.resetAll() }
                    .buttonStyle(GlassButtonStyle(primary: false))
                    .disabled(HotkeyAction.allCases.allSatisfy(shortcuts.isDefault))
            }
        }
        .onDisappear { shortcuts.recording = nil }
    }

    @ViewBuilder
    func row(_ a: HotkeyAction) -> some View {
        VStack(alignment: .leading, spacing: 2) {
            Text(a.label).font(.system(size: 14, weight: .medium))
            if let note = note(a) {
                Text(note.text).font(.system(size: 12)).foregroundStyle(note.error ? p.err : p.pending)
                    .fixedSize(horizontal: false, vertical: true)
            }
        }
        .frame(maxWidth: .infinity, alignment: .leading)
        field(a)
        Button { shortcuts.reset(a) } label: { Icon(name: "arrow.counterclockwise", size: 11) }
            .buttonStyle(GlassButtonStyle(primary: false))
            .help("Reset to default (\(a.defaultKey(keyFor: shortcuts.keyFor).symbols(keyFor: shortcuts.keyFor)))")
            .accessibilityLabel("Reset \(a.label) to default")
            .opacity(shortcuts.isDefault(a) ? 0 : 1)
            .disabled(shortcuts.isDefault(a))
    }

    /// The line under a row's label: a refused recording, a problem, or a clash elsewhere.
    func note(_ a: HotkeyAction) -> (text: String, error: Bool)? {
        if let r = shortcuts.refusal, r.action == a { return (r.text, true) }
        if let problem = shortcuts.problems[a] {
            // A bad value falls back to the default; a lost duplicate has no shortcut at all.
            return (problem + (shortcuts.keys[a] == nil ? ". This action has no shortcut." : ". The default is used."), true)
        }
        if shortcuts.taken.contains(a) { return ("Taken by another app: this shortcut does nothing.", true) }
        if shortcuts.usedByMacOS.contains(a) { return ("macOS uses this shortcut too: both will act on it.", false) }
        return nil
    }

    func field(_ a: HotkeyAction) -> some View {
        let recording = shortcuts.recording == a
        let text = recording ? "Press keys…" : shortcuts.keys[a]?.symbols(keyFor: shortcuts.keyFor) ?? "None"
        return Button {
            shortcuts.refusal = nil
            shortcuts.recording = recording ? nil : a
        } label: {
            Text(text)
                .font(.system(size: 12, weight: .medium)).monospacedDigit()
                .foregroundStyle(recording ? p.muted : p.ink)
                .frame(width: 120, height: 26)
                .background(RoundedRectangle(cornerRadius: 8, style: .continuous)
                    .strokeBorder(recording ? p.accent : p.line, lineWidth: recording ? 1.5 : 1))
                .contentShape(Rectangle())
        }
        .buttonStyle(.plain)
        .background {
            if recording {
                ShortcutRecorder(
                    onKey: { code, flags in shortcuts.record(a, keyCode: code, cocoaFlags: flags) },
                    onCancel: { if shortcuts.recording == a { shortcuts.recording = nil } })
            }
        }
        .help(recording ? "Press the new shortcut, or Esc to cancel" : "Click to record a new shortcut")
        .accessibilityLabel("\(a.label) shortcut: \(text)")
    }
}

/// Takes the keyboard while a field records: every key press, ⌘ combinations included, goes to
/// `onKey`; Esc alone or clicking elsewhere calls `onCancel`.
struct ShortcutRecorder: NSViewRepresentable {
    let onKey: (UInt16, UInt) -> Void
    let onCancel: () -> Void

    func makeNSView(context: Context) -> RecorderView {
        RecorderView()  // the callbacks are set in updateNSView, which runs right after
    }

    func updateNSView(_ v: RecorderView, context: Context) {
        v.onKey = onKey
        v.onCancel = onCancel
    }

    static func dismantleNSView(_ v: RecorderView, coordinator: ()) {
        v.onCancel = nil  // removed after a recording: nothing to cancel
    }

    final class RecorderView: NSView {
        var onKey: ((UInt16, UInt) -> Void)?
        var onCancel: (() -> Void)?

        /// Leaving the window (another app, closing it) cancels too: it keeps its first responder
        /// then, and TokenVoice's hotkeys would stay off until you came back.
        private var windowObservers: [NSObjectProtocol] = []

        override var acceptsFirstResponder: Bool { true }

        override func viewDidMoveToWindow() {
            super.viewDidMoveToWindow()
            windowObservers.forEach(NotificationCenter.default.removeObserver)
            windowObservers = []
            guard let window else { return }
            windowObservers = [NSWindow.didResignKeyNotification, NSWindow.willCloseNotification].map { name in
                NotificationCenter.default.addObserver(forName: name, object: window, queue: .main) { [weak self] _ in
                    MainActor.assumeIsolated { self?.onCancel?() }
                }
            }
            DispatchQueue.main.async { [weak self] in
                guard let self, let w = self.window else { return }
                w.makeKeyAndOrderFront(nil)
                w.makeFirstResponder(self)
            }
        }

        override func keyDown(with event: NSEvent) { handle(event) }

        override func performKeyEquivalent(with event: NSEvent) -> Bool {
            guard window?.firstResponder === self, event.type == .keyDown else { return false }
            handle(event)
            return true
        }

        override func resignFirstResponder() -> Bool {
            onCancel?()
            return true
        }

        private func handle(_ event: NSEvent) {
            let mods = event.modifierFlags.intersection([.control, .option, .command, .shift])
            if event.keyCode == 53, mods.isEmpty { onCancel?(); return }
            onKey?(event.keyCode, event.modifierFlags.rawValue)
        }
    }
}
