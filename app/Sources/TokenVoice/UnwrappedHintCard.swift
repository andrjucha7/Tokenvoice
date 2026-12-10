import AppKit
import SwiftUI
import TokenVoiceCore

/// Why the last Claude Code or Codex session wasn't read aloud, and the one thing to do about it (S27).
/// At the top of the panel and of Settings → Sessions; ✕ hides it for that cause and harness,
/// General → Behaviour turns it off.
struct UnwrappedHintCard: View {
    /// The General switch's key; the card and the switch must share it.
    static let enabledKey = "unwrappedHint"

    @Environment(\.theme) var t
    @ObservedObject var model: Model
    @AppStorage(enabledKey) var enabled = true
    @AppStorage("unwrappedHintsDismissed") var dismissed = ""
    @State private var copied = false

    var body: some View {
        if let hint = UnwrappedHint.shown(model.state?.unwrapped, enabled: enabled, dismissed: dismissed) {
            VStack(alignment: .leading, spacing: 8) {
                HStack(alignment: .firstTextBaseline, spacing: 6) {
                    Icon(name: "speaker.slash.fill", size: 11).foregroundStyle(t.accentText)
                    Text(hint.title).font(.system(size: 13, weight: .semibold))
                    Spacer(minLength: 8)
                    Button { dismissed = UnwrappedHint.dismissing(hint.key, in: dismissed) } label: {
                        Icon(name: "xmark", size: 10)
                    }
                    .buttonStyle(.borderless)
                    .foregroundStyle(t.muted)
                    .help("Don't show this again")
                }
                // Markdown, for the commands in backticks.
                Text(LocalizedStringKey(hint.text)).foregroundStyle(t.muted).fixedSize(horizontal: false, vertical: true)
                switch hint.action {
                case .copy(let command): copyRow(command)
                case .openIntegrations: Button("Open Integrations") { model.openShellIntegrations() }.buttonStyle(.borderless)
                case nil: EmptyView()
                }
            }
            .font(.system(size: 12))
            .padding(14)
            .frame(maxWidth: .infinity, alignment: .leading)
            .card()
            .onChange(of: hint.key) { copied = false }
        }
    }

    func copyRow(_ command: String) -> some View {
        HStack(spacing: 8) {
            Text(command).font(.system(size: 12, design: .monospaced)).textSelection(.enabled)
                .padding(.horizontal, 8).padding(.vertical, 4)
                .background(RoundedRectangle(cornerRadius: 6, style: .continuous).fill(t.fill2))
            Spacer(minLength: 8)
            Button {
                NSPasteboard.general.clearContents()
                NSPasteboard.general.setString(command, forType: .string)
                copied = true
            } label: {
                Label(copied ? "Copied" : "Copy", systemImage: copied ? "checkmark" : "doc.on.doc").font(.system(size: 11))
            }
            .buttonStyle(.borderless)
            .help("Copy \(command)")
        }
    }
}
