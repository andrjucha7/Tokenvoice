import Foundation

/// Mirror of tokenvoiced's `GET /state`. Rendering only; all rules live in the Python conductor.
public struct SpeakState: Decodable, Equatable {
    public var voice: Bool
    public var speed: Double  // one of `speeds`
    public var volume: Int  // percent, one of `volumes`
    public var focused: String?
    public var nowPlaying: NowPlaying
    public var armed: String?
    public var sessions: [Session]
    /// Registered remote hosts (`tokenvoice remote setup`). Absent from an older tokenvoiced: none.
    public var hosts: [String] { registeredHosts ?? [] }
    private var registeredHosts: [String]?
    /// The menu's "Remote Hosts (n)" item, or nil to leave it out: no host is registered, or
    /// tokenvoiced is a release, which lists none (S19).
    public var remoteHostsMenu: String? { hosts.isEmpty ? nil : "Remote Hosts (\(hosts.count))" }
    /// Where the Integrations section's Old hooks panel says it looked for old hooks.
    public static func hookPlaces(hosts: [String]) -> String {
        hosts.isEmpty ? "On this Mac" : "On this Mac and on remote hosts"
    }
    /// The voices download (S8a). Nil from a tokenvoiced without a downloader.
    public var models: Models?
    /// The last adapter version seen per harness and host (S5). Absent from an older tokenvoiced: none.
    public var adapters: [Adapter] { seenAdapters ?? [] }
    private var seenAdapters: [Adapter]?
    /// The settings from `config.toml` in effect (S9). Nil from an older tokenvoiced.
    public var config: ConfigInEffect?
    /// The languages and voices tokenvoiced speaks (S9). Nil from an older tokenvoiced.
    public var catalog: Catalog?
    /// What tokenvoiced couldn't use in `config.toml`, one line each. Absent: none.
    public var configProblems: [String] { problems ?? [] }
    private var problems: [String]?
    /// Sessions revoked within their undo window (S3). Absent from an older tokenvoiced: none.
    public var revoking: [Revoking] { revokingList ?? [] }
    private var revokingList: [Revoking]?
    /// Dismissed sessions, kept out of `sessions` until their next reply (S17 lists them). Absent: none.
    public var dismissed: [Session] { dismissedList ?? [] }
    private var dismissedList: [Session]?
    /// The last session that ran outside `tokenvoice run`, for the hint (S27). Nil: none, or an older tokenvoiced.
    public var unwrapped: Unwrapped?

    private enum CodingKeys: String, CodingKey {
        case voice, speed, volume, focused, nowPlaying, armed, sessions, models, config, catalog, unwrapped
        case registeredHosts = "hosts"
        case seenAdapters = "adapters"
        case problems = "configProblems"
        case revokingList = "revoking"
        case dismissedList = "dismissed"
    }

    /// A revoked session that Undo can still take back until `until` (epoch seconds).
    public struct Revoking: Decodable, Equatable, Identifiable {
        public var id: String
        public var label: String
        public var until: Double

        public init(id: String, label: String, until: Double) {
            self.id = id
            self.label = label
            self.until = until
        }
    }

    public struct ConfigInEffect: Decodable, Equatable {
        public var pauseOnLeave: Bool
        /// Language code → voice id, for every language in the catalog.
        public var voices: [String: String]
        public var maxMb: Int
        public var idleDays: Int

        public init(pauseOnLeave: Bool, voices: [String: String], maxMb: Int, idleDays: Int) {
            self.pauseOnLeave = pauseOnLeave
            self.voices = voices
            self.maxMb = maxMb
            self.idleDays = idleDays
        }
    }

    public struct Catalog: Decodable, Equatable {
        public var languages: [Language]
        public var voices: [VoiceInfo]
        /// The `[storage]` bounds tokenvoiced accepts and the choices the General pickers offer.
        public var storage: Storage?
        /// The voices and models with their licenses, for the Acknowledgements screen (S10).
        public var acknowledgements: String?

        public init(languages: [Language], voices: [VoiceInfo], storage: Storage? = nil) {
            self.languages = languages
            self.voices = voices
            self.storage = storage
        }

        public struct Language: Decodable, Equatable, Identifiable {
            public var code: String
            public var name: String
            public var sizeBytes: Int
            /// Always installed: ticked at onboarding, never removed. tokenvoiced decides which.
            public var required: Bool
            public var id: String { code }

            public init(code: String, name: String, sizeBytes: Int, required: Bool = false) {
                self.code = code
                self.name = name
                self.sizeBytes = sizeBytes
                self.required = required
            }

            public var megabytes: Int { sizeBytes / 1_000_000 }
        }

        public struct Storage: Decodable, Equatable {
            public var maxMb: Limit
            public var idleDays: Limit
        }

        public struct Limit: Decodable, Equatable {
            public var min: Int
            public var max: Int
            public var choices: [Int]

            public init(min: Int, max: Int, choices: [Int]) {
                self.min = min
                self.max = max
                self.choices = choices
            }

            /// The picker's choices with `current` added in order when a hand edit set another value.
            public func choices(with current: Int) -> [Int] {
                choices.contains(current) ? choices : (choices + [current]).sorted()
            }
        }

        public func language(_ code: String) -> Language? {
            languages.first { $0.code == code }
        }

        /// "German"; the code itself for a language this catalog doesn't list.
        public func name(of code: String) -> String {
            language(code)?.name ?? code
        }

        public struct VoiceInfo: Decodable, Equatable, Identifiable {
            public var id: String
            public var name: String
            public var gender: String
        }

        /// What a session's voice menu shows: its own voice's name, or "Language voice" when it has
        /// none (or one this catalog doesn't list). Every voice is for everyone (D24).
        public func sessionVoiceName(_ id: String?) -> String {
            id.flatMap { id in voices.first { $0.id == id }?.name } ?? "Language voice"
        }

        /// The picker's groups, female first: ("Female", [Sarah, Nancy]), ("Male", [James, Steven, David]).
        public var groups: [(label: String, voices: [VoiceInfo])] {
            ["female", "male"].compactMap { g in
                let vs = voices.filter { $0.gender == g }
                return vs.isEmpty ? nil : (g.capitalized, vs)
            }
        }
    }

    /// The voice models: the top-level fields sum up the required languages and every language that
    /// isn't missing, and `state` is tokenvoiced's verdict on them; `languages` has each on its own.
    public struct Models: Decodable, Equatable {
        public enum Phase: String, Decodable { case missing, downloading, present, failed }
        public var state: Phase
        /// Every required language is here, so speech works, though an optional one may still come.
        /// tokenvoiced sends it at the top level; a language's own entry is ready when present.
        public var ready: Bool
        public var doneBytes: Int
        public var totalBytes: Int
        public var error: String?
        public var languages: [String: Models]

        public init(state: Phase, ready: Bool? = nil, doneBytes: Int = 0, totalBytes: Int = 0, error: String? = nil,
                    languages: [String: Models] = [:]) {
            self.state = state
            self.ready = ready ?? (state == .present)
            self.doneBytes = doneBytes
            self.totalBytes = totalBytes
            self.error = error
            self.languages = languages
        }

        private enum CodingKeys: String, CodingKey { case state, ready, doneBytes, totalBytes, error, languages }

        public init(from decoder: Decoder) throws {
            let c = try decoder.container(keyedBy: CodingKeys.self)
            state = try c.decode(Phase.self, forKey: .state)
            ready = try c.decodeIfPresent(Bool.self, forKey: .ready) ?? (state == .present)
            doneBytes = try c.decode(Int.self, forKey: .doneBytes)
            totalBytes = try c.decode(Int.self, forKey: .totalBytes)
            error = try c.decodeIfPresent(String.self, forKey: .error)
            languages = try c.decodeIfPresent([String: Models].self, forKey: .languages) ?? [:]
        }

        /// What a language's row in the Voices section offers.
        public enum Control: Equatable {
            /// Not on this Mac: a Download button with the language's size.
            case download(megabytes: Int)
            /// Downloading, or waiting its turn: a progress bar.
            case progress(fraction: Double, label: String)
            /// The download failed: its error and a Retry button.
            case retry(error: String)
            /// Downloaded and removable.
            case remove
            /// A required language: always needed, so it can't be removed.
            case required

            /// On this Mac, so its voices can be picked and previewed.
            public var isInstalled: Bool { self == .remove || self == .required }
        }

        public func control(for lang: SpeakState.Catalog.Language) -> Control {
            guard let m = languages[lang.code], m.state != .missing else { return .download(megabytes: lang.megabytes) }
            switch m.state {
            case .present: return lang.required ? .required : .remove
            case .downloading: return .progress(fraction: m.fraction, label: m.megabytes)
            case .failed: return .retry(error: m.error ?? "The download failed")
            case .missing: return .download(megabytes: lang.megabytes)
            }
        }

        public func installed(_ code: String) -> Bool { languages[code]?.present ?? false }

        /// An optional language whose download failed while the voices are ready: its code and error.
        /// Until the required languages are in place, their state (progress, missing, failed) shows.
        public var failedLanguage: (code: String, error: String)? {
            guard state == .present else { return nil }
            return languages.filter { $0.value.state == .failed }.sorted { $0.key < $1.key }.first
                .map { ($0.key, $0.value.error ?? "The download failed") }
        }

        /// What is on this Mac: the installed languages' sizes, or the total where none are reported.
        public var installedBytes: Int {
            languages.isEmpty ? totalBytes : languages.values.filter(\.present).reduce(0) { $0 + $1.totalBytes }
        }

        public var present: Bool { state == .present }
        public var fraction: Double { totalBytes > 0 ? min(1, Double(doneBytes) / Double(totalBytes)) : 0 }
        /// "120 / 508 MB"
        public var megabytes: String { "\(doneBytes / 1_000_000) / \(totalBytes / 1_000_000) MB" }
        public var label: String {
            switch state {
            case .missing: return doneBytes > 0 ? "Not downloaded yet · \(megabytes)" : "Not downloaded yet"
            case .downloading: return "Downloading · \(megabytes)"
            case .present: return "Downloaded · \(installedBytes / 1_000_000) MB"
            case .failed: return "Failed · \(error ?? "unknown error")"
            }
        }
    }

    public struct Adapter: Decodable, Equatable {
        public var harness: String
        public var adapter: String
        public var version: Int
        public var updateNeeded: Bool
        public var host: String

        /// What to do about an old adapter: the local one is updated in Settings, a remote one over ssh.
        public var fix: String {
            host == "local" ? "Update \(harness.capitalized) in the table"
                : "Run tokenvoice remote setup \(host)"
        }
        public var title: String { "\(harness.capitalized) \(adapter)/\(version)" + (host == "local" ? "" : " on \(host)") }
    }

    public struct NowPlaying: Decodable, Equatable {
        public var replyId: String?
        public var sessionId: String?
        public var playing: Bool
        public var positionS: Double
        public var bufferedS: Double
        public var done: Bool
        /// Played to the end. Optional: tokenvoiced before S8b doesn't send it.
        public var finished: Bool?
        public var sentence: String?  // text of the sentence being spoken
        public var error: String?
    }

    public struct Session: Decodable, Equatable, Identifiable {
        public var id: String
        public var label: String
        public var path: String
        public var live: Bool
        public var focused: Bool
        public var pending: String?
        public var muted: Bool
        public var replies: [Reply]
        /// This session's own voice (S10); nil speaks the language's configured voice.
        public var voiceId: String?

        public init(id: String, label: String, path: String, live: Bool, focused: Bool, pending: String?,
                    muted: Bool, replies: [Reply], voiceId: String? = nil) {
            (self.id, self.label, self.path, self.live, self.focused) = (id, label, path, live, focused)
            (self.pending, self.muted, self.replies, self.voiceId) = (pending, muted, replies, voiceId)
        }
    }

    public struct Reply: Decodable, Equatable, Identifiable {
        public var id: String
        public var title: String
        public var created: Double
        public var lang: String

        public init(id: String, title: String, created: Double, lang: String) {
            (self.id, self.title, self.created, self.lang) = (id, title, created, lang)
        }

        public var date: Date { Date(timeIntervalSince1970: created) }
    }

    public static func decode(_ data: Data) throws -> SpeakState {
        let d = JSONDecoder()
        d.keyDecodingStrategy = .convertFromSnakeCase
        return try d.decode(SpeakState.self, from: data)
    }

    /// The steps tokenvoiced accepts (conductor.SPEEDS and VOLUMES).
    public static let speeds: [Double] = [0.75, 1, 1.25, 1.5, 1.75, 2]
    public static let volumes: [Int] = Array(stride(from: 10, through: 100, by: 10))

    /// The step in `volumes` nearest to a percentage, clamped to the ends.
    public static func nearestVolume(percent: Double) -> Int {
        volumes.min { abs(Double($0) - percent) < abs(Double($1) - percent) } ?? 100
    }

    public static func speedText(_ v: Double) -> String { String(format: "%g×", v) }

    /// "1.25× · 70%" for the overview; only the values that aren't the default, nil if none.
    public var settingsLabel: String? {
        if speed == 1 && volume == 100 { return nil }
        if volume == 100 { return Self.speedText(speed) }
        return "\(Self.speedText(speed)) · \(volume)%"
    }

    /// Short status for the menu bar: what is playing, or why it's quiet.
    public var summary: String {
        if !voice { return "Voice off" }
        guard case let .loaded(reply, _, playing) = playback
        else { return focused == nil ? "No agent session focused" : "Quiet" }
        if let err = nowPlaying.error { return "Error: \(err)" }
        return (playing ? "▶ " : "⏸ ") + reply.title
    }
}

// MARK: - Overview panel

extension SpeakState.Session {
    public enum Status: String { case focused, open, ended }

    /// The color the status dot and the title share (`mvp.md` §5).
    public enum Tone { case green, yellow, grey }

    /// Focused: the terminal you clicked into. Open: wrapped and running. Ended: gone.
    public var status: Status { !live ? .ended : focused ? .focused : .open }

    /// "PA · main" from "PA · main · Claude · Pane".
    public var shortLabel: String {
        label.components(separatedBy: " · ").prefix(2).joined(separator: " · ")
    }

    /// "Claude · Pane · now playing": the label after folder and branch, then what the session is doing.
    public func subtitle(playing: Bool) -> String {
        let rest = label.components(separatedBy: " · ").dropFirst(2)
        let word = playing ? "now playing"
            : muted ? "muted"
            : pending != nil ? "new reply"
            : status == .focused ? "current" : status == .open ? "waiting" : "ended"
        return (rest + [word]).joined(separator: " · ")
    }

    /// Replies a compact session shows (`mvp.md` §5).
    public static let compactCount = 3

    /// The replies to draw, oldest on top: the `compactCount` newest when compact, all when expanded.
    /// tokenvoiced sends them newest first.
    public func shownReplies(expanded: Bool) -> [SpeakState.Reply] {
        Array((expanded ? replies[...] : replies.prefix(Self.compactCount)).reversed())
    }

    /// "Show 7 more" when compact hides replies, nil when it hides none.
    public var moreText: String? {
        let hidden = replies.count - Self.compactCount
        return hidden > 0 ? "Show \(hidden) more" : nil
    }

    /// The row above the replies: "Show 7 more" opens them, "Show fewer" folds them back.
    /// nil when there are no more than `compactCount`.
    public func toggleText(expanded: Bool) -> String? {
        guard let more = moreText else { return nil }
        return expanded ? "Show fewer" : more
    }
}

extension SpeakState.NowPlaying {
    /// Share played, floored to the 20 segments of the progress bar.
    public var progress: Double {
        guard bufferedS > 0 else { return 0 }
        return (min(1, positionS / bufferedS) * 20).rounded(.down) / 20
    }

    /// The length so far; "…" while the reply is still being rendered.
    public var lengthText: String { SpeakState.clock(bufferedS) + (done ? "" : "…") }
}

extension SpeakState {
    /// "1:05" from 65.9 s.
    public static func clock(_ seconds: Double) -> String {
        let t = Int(max(0, seconds))
        return String(format: "%d:%02d", t / 60, t % 60)
    }

    /// A voice preview (the test sentence) is playing. It belongs to the page that started it:
    /// leaving that page or closing its window pauses it. A reply playing is never a preview.
    public var previewPlaying: Bool {
        nowPlaying.replyId == SpeakTimeline.testReplyId && nowPlaying.playing
    }

    /// What the player holds, as the panel shows it (S21): the one rule the status dot, the reply
    /// row and the now-playing card all read. Voice off, the test sentence and a reply in no listed
    /// session (dismissed, revoked, gone) are `nothing`.
    public enum Playback: Equatable {
        case nothing
        case loaded(reply: Reply, session: Session, playing: Bool)

        public typealias Loaded = (reply: Reply, session: Session)
        /// The loaded reply with its session; nil for nothing.
        public var loadedReply: Loaded? { if case let .loaded(r, s, _) = self { return (r, s) }; return nil }
        /// Playing or paused while a reply is loaded; nil for nothing.
        public var playing: Bool? { if case let .loaded(_, _, p) = self { return p }; return nil }
    }

    /// A reply row's mark: the loaded reply shows playing or paused, every other row nothing.
    public enum ReplyMark: Equatable { case playing, paused }

    public var playback: Playback {
        guard voice, let rid = nowPlaying.replyId else { return .nothing }
        for s in sessions {
            if let r = s.replies.first(where: { $0.id == rid }) {
                return .loaded(reply: r, session: s, playing: nowPlaying.playing)
            }
        }
        return .nothing
    }

    /// The session's dot pulses while one of its replies plays.
    public func pulses(_ session: Session) -> Bool {
        if case let .loaded(_, s, playing) = playback { return playing && s.id == session.id }
        return false
    }

    public func mark(of reply: Reply) -> ReplyMark? {
        guard case let .loaded(r, _, playing) = playback, r.id == reply.id else { return nil }
        return playing ? .playing : .paused
    }

    /// The status line under the panel title.
    public var panelSummary: String {
        if !voice { return "Voice off · replies still saved" }
        if sessions.isEmpty { return "No sessions" }
        if armed != nil { return "Waiting for focus…" }
        if case let .loaded(_, session, playing) = playback {
            return (playing ? "Playing · " : "Paused · ") + session.shortLabel
        }
        return "Idle · waiting for a reply"
    }
}

extension SpeakState {
    /// What a reply's row and the now-playing card say when the reply's language isn't on this
    /// Mac (S24): tokenvoiced keeps such a reply without speaking it.
    public struct LanguageNote: Equatable {
        public var lang: String
        public var text: String
        /// Download (or Retry) is offered; not while the language downloads.
        public var canDownload: Bool

        public init(lang: String, text: String, canDownload: Bool) {
            (self.lang, self.text, self.canDownload) = (lang, text, canDownload)
        }
    }

    /// The note for a reply whose language isn't installed; nil when it is, or when tokenvoiced
    /// reports no languages (before S20).
    public func languageNote(for reply: Reply) -> LanguageNote? {
        guard let models, !models.languages.isEmpty else { return nil }
        let name = catalog?.name(of: reply.lang) ?? reply.lang
        switch models.languages[reply.lang]?.state ?? .missing {
        case .present: return nil
        case .downloading: return .init(lang: reply.lang, text: "Downloading \(name)…", canDownload: false)
        case .failed: return .init(lang: reply.lang, text: "\(name) didn't download", canDownload: true)
        case .missing: return .init(lang: reply.lang, text: "\(name) isn't downloaded", canDownload: true)
        }
    }

    /// The card's note while nothing is loaded: the focused session's newest reply, when its
    /// language isn't here (that reply wasn't spoken).
    public var cardLanguageNote: LanguageNote? {
        guard voice, playback == .nothing, let r = sessions.first(where: \.focused)?.replies.first else { return nil }
        return languageNote(for: r)
    }
}

extension SpeakState.Revoking {
    /// "TV · main removed", the undo toast's text.
    public var toastText: String { "\(label) removed" }

    /// Whole seconds left to undo, rounded up; 0 once the window is over.
    public func secondsLeft(now: Date) -> Int {
        max(0, Int((until - now.timeIntervalSince1970).rounded(.up)))
    }
}

extension SpeakState.Session.Status {
    /// Current: green. Live but not current: yellow. Ended: grey.
    public var tone: SpeakState.Session.Tone {
        switch self {
        case .focused: .green
        case .open: .yellow
        case .ended: .grey
        }
    }

    /// An ended session's dot is an empty ring.
    public var hollow: Bool { self == .ended }
}
