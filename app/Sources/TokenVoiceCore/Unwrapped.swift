import Foundation

extension SpeakState {
    /// The last Claude Code or Codex session that ran outside `tokenvoice run`, and why (S27).
    /// tokenvoiced works out `cause` from the shell aliases when the hook reports the prompt.
    public struct Unwrapped: Decodable, Equatable {
        public var harness: String  // claude | codex
        public var place: String  // terminal | ide
        public var cause: String  // old-window | no-aliases | aliases-outdated | ide
        public var rc: String  // the shell file the aliases go into, e.g. ~/.zshrc
        public var at: Double

        public init(harness: String, place: String, cause: String, rc: String, at: Double) {
            (self.harness, self.place, self.cause, self.rc, self.at) = (harness, place, cause, rc, at)
        }

        private enum CodingKeys: String, CodingKey {
            case harness, cause, rc, at
            case place = "where"
        }
    }
}

/// What the panel and the Sessions section say about an unwrapped session, and the one thing to do
/// about it (S27). A dismissed hint stays away for its cause and harness; another cause shows again.
public struct UnwrappedHint: Equatable {
    public enum Action: Equatable {
        case copy(String)  // a command to run in that window
        case openIntegrations  // the Integrations section, on the Shell filter
    }

    public var key: String  // "cause/harness", what a dismissal remembers
    public var title: String
    public var text: String
    public var action: Action?

    public init?(_ u: SpeakState.Unwrapped) {
        let name = u.harness == "codex" ? "Codex" : "Claude Code"
        key = "\(u.cause)/\(u.harness)"
        switch u.cause {
        case "old-window":
            title = "\(name) isn't read aloud in this window"
            text = "This window was open before setup added the aliases, so `\(u.harness)` ran without TokenVoice. "
                + "Run this in it once, then start \(u.harness) again:"
            action = .copy(Onboarding.sourceCommand(u.rc))
        case "no-aliases":
            title = "\(name) isn't read aloud"
            text = "`\(u.harness)` ran without `tokenvoice run`. The shell aliases add it for you, and they aren't installed."
            action = .openIntegrations
        case "aliases-outdated":
            title = "\(name) isn't read aloud"
            text = "`\(u.harness)` ran without `tokenvoice run`: the shell aliases need an update."
            action = .openIntegrations
        case "ide":
            title = "\(name) in your editor isn't read aloud"
            text = "Replies in the editor extension aren't read aloud yet. Start \(u.harness) in a terminal to hear them."
            action = nil
        default:
            return nil  // a cause this app doesn't know yet: say nothing rather than something wrong
        }
    }

    /// Dismissed keys are kept as one comma-separated string (an `@AppStorage` value).
    public static func shown(_ u: SpeakState.Unwrapped?, enabled: Bool, dismissed: String) -> UnwrappedHint? {
        guard enabled, let u, let hint = UnwrappedHint(u) else { return nil }
        return keys(dismissed).contains(hint.key) ? nil : hint
    }

    public static func dismissing(_ key: String, in dismissed: String) -> String {
        let all = keys(dismissed)
        return all.contains(key) ? dismissed : (all + [key]).joined(separator: ",")
    }

    private static func keys(_ dismissed: String) -> [String] {
        dismissed.split(separator: ",").map(String.init)
    }
}
