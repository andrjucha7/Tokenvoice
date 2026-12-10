import TokenVoiceCore
import SwiftUI

/// The main window's Sessions section (S17): every session, the ones the panel shows and then the
/// dismissed ones, each folded to its header until its chevron opens its stored replies, newest first.
/// The search above (`SessionSearch`) filters them and opens every match.
/// The rows are the panel's (`SessionGroup` in history mode), so a click plays a reply and the hover
/// controls work as there; they take the panel's `Theme` for the window's appearance.
struct SessionsSection: View {
    @Environment(\.gw) var p
    @Environment(\.colorScheme) var scheme
    @ObservedObject var model: Model
    let query: String

    var body: some View {
        VStack(alignment: .leading, spacing: 14) {
            UnwrappedHintCard(model: model)
            if let state = model.state {
                let shown = SessionSearch.filter(state.sessions, query: query)
                let dismissed = SessionSearch.filter(state.dismissed, query: query)
                if shown.isEmpty && dismissed.isEmpty {
                    note(state.sessions.isEmpty && state.dismissed.isEmpty
                         ? "No sessions yet. An agent's replies show up here once it speaks."
                         : "No sessions match")
                }
                let searching = !query.trimmingCharacters(in: .whitespacesAndNewlines).isEmpty
                ForEach(shown) { SessionGroup(model: model, state: state, session: $0, history: true, open: searching) }
                ForEach(dismissed) {
                    SessionGroup(model: model, state: state, session: $0, history: true, dismissed: true, open: searching)
                }
            } else {
                note(model.reachable ? "Loading…" : "tokenvoiced isn't running.")
            }
        }
        .font(.system(size: 13))
        .environment(\.theme, Theme.of(scheme))
    }

    func note(_ text: String) -> some View {
        Text(text).font(.system(size: 14)).foregroundStyle(p.muted).padding(.vertical, 8)
    }
}

/// The search field above the list: a magnifier, the prompt, and ✕ to clear while it holds text.
struct SearchField: View {
    @Environment(\.gw) var p
    @Binding var text: String
    @FocusState var focused: Bool

    var body: some View {
        HStack(spacing: 8) {
            Icon(name: "magnifyingglass", size: 12).foregroundStyle(p.muted)
            TextField("Search sessions and replies", text: $text)
                .textFieldStyle(.plain).font(.system(size: 14)).focused($focused)
            if !text.isEmpty {
                Button { text = "" } label: { Icon(name: "xmark.circle.fill", size: 12) }
                    .buttonStyle(.plain).foregroundStyle(p.muted)
                    .help("Clear the search")
                    .accessibilityLabel("Clear search")
            }
        }
        .padding(.horizontal, 12).frame(height: 36)
        .background(RoundedRectangle(cornerRadius: 10, style: .continuous).fill(p.field))
        .overlay(RoundedRectangle(cornerRadius: 10, style: .continuous)
            .strokeBorder(focused ? p.button : p.cardEdge, lineWidth: 1))
        .onExitCommand { text = "" }
    }
}
