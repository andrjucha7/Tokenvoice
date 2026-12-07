import Foundation

/// The main window's sections, in sidebar order (`mvp.md` §6). It opens on `opening`.
public enum MainSection: String, CaseIterable, Identifiable {
    case sessions, voices, hotkeys, integrations, general

    public static let opening = MainSection.voices

    public var id: String { rawValue }
    public var title: String { rawValue.capitalized }
    public var greeting: String {
        switch self {
        case .sessions: return "Every reply, by session"
        case .voices: return "How your agents sound"
        case .hotkeys: return "Shortcuts that work in every app"
        case .integrations: return "Where TokenVoice listens for replies"
        case .general: return "How TokenVoice behaves"
        }
    }
}

extension SpeakState.ConfigInEffect {
    /// The value in effect for a `section.key` the main window writes, nil for any other key.
    public func value(of key: String) -> ConfigWriter.Value? {
        switch key {
        case "playback.pause_on_leave": return .bool(pauseOnLeave)
        case "storage.max_mb": return .int(maxMb)
        case "storage.idle_days": return .int(idleDays)
        default:
            guard key.hasPrefix("voices.") else { return nil }
            return voices[String(key.dropFirst("voices.".count))].map { .string($0) }
        }
    }
}

/// Values the main window wrote to `config.toml` that tokenvoiced hasn't read yet. Each shows in
/// place of the config in effect until tokenvoiced reports it, reports another value than it had
/// before the write (the file changed again, say by hand), or reports a problem with that key.
/// No timer: a slow or stopped tokenvoiced doesn't make a setting seem to flip back.
public struct PendingSettings {
    struct Entry { let value: ConfigWriter.Value; let before: ConfigWriter.Value? }
    var entries: [String: Entry] = [:]

    public init() {}

    public func value(_ key: String) -> ConfigWriter.Value? { entries[key]?.value }

    public mutating func wrote(_ key: String, _ value: ConfigWriter.Value, before: SpeakState.ConfigInEffect?) {
        entries[key] = Entry(value: value, before: before?.value(of: key))
    }

    /// Drops the keys tokenvoiced has caught up on, given what one `/state` reported.
    public mutating func settle(_ config: SpeakState.ConfigInEffect?, problems: [String]) {
        guard let config else { return }
        entries = entries.filter { key, e in
            let now = config.value(of: key)
            // Without a value from before the write (no /state yet), the first report is after it.
            let read = now == e.value || now != e.before || e.before == nil || problems.contains { $0.hasPrefix(key + " ") }
            return !read
        }
    }
}

/// Whether TokenVoice is a regular app (its name and menus in the menu bar, a Dock icon) or
/// menu-bar-only: regular while any of its windows is open, minimized included, so a
/// minimized window keeps its Dock tile.
public enum AppPresence {
    public enum Window { case closed, visible, minimized }

    public static func regular(_ windows: [Window]) -> Bool { windows.contains { $0 != .closed } }
    /// Whether a window is on screen, so the state is polled fast; a minimized one isn't.
    public static func onScreen(_ windows: [Window]) -> Bool { windows.contains(.visible) }
}

/// The Sessions section's search (S17), over what `/state` already has: labels, paths and
/// reply titles. A session whose label or path matches keeps all its replies; otherwise only
/// the replies whose title matches stay, and a session with none left is dropped. Case and
/// accents don't count; an empty query keeps everything.
public enum SessionSearch {
    public static func filter(_ sessions: [SpeakState.Session], query: String) -> [SpeakState.Session] {
        let q = query.trimmingCharacters(in: .whitespacesAndNewlines)
        guard !q.isEmpty else { return sessions }
        func has(_ text: String) -> Bool { text.range(of: q, options: [.caseInsensitive, .diacriticInsensitive]) != nil }
        return sessions.compactMap { s in
            if has(s.label) || has(s.path) { return s }
            var kept = s
            kept.replies = s.replies.filter { has($0.title) }
            return kept.replies.isEmpty ? nil : kept
        }
    }
}
