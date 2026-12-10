import Foundation

// S8b: the onboarding and the Integrations section, over tokenvoiced's /integrations routes (D17).
// The rules about what is installed live in Python (`integrations.py`); this file only decides
// which request to send next and how to show the answer.

/// One row of `GET /integrations`.
public struct IntegrationItem: Decodable, Equatable, Identifiable {
    public enum State: String, Decodable {
        case installed, missing, updateNeeded = "update needed", edited
    }

    public var item: String
    public var state: State
    public var detected: Bool
    public var version: String?
    public var detail: String

    public var id: String { item }

    public init(item: String, state: State, detected: Bool, version: String? = nil, detail: String = "") {
        self.item = item
        self.state = state
        self.detected = detected
        self.version = version
        self.detail = detail
    }

    /// The fixed order and wording of the rows.
    public static let order = ["claude", "codex", "pi", "aliases", "path"]
    public static let harnesses: Set<String> = ["claude", "codex", "pi"]

    public var isHarness: Bool { Self.harnesses.contains(item) }
    /// A harness that isn't on this Mac. The aliases and the PATH link are always possible.
    public var notFound: Bool { isHarness && !detected && state == .missing }
    /// A harness that is gone while our entries are still in its files: they can only be removed.
    public var leftover: Bool { isHarness && !detected && state != .missing }
    /// Can be ticked for install: here, not leftover, not installed yet.
    public var installable: Bool { !notFound && !leftover && state != .installed }

    public var title: String {
        ["claude": "Claude", "codex": "Codex", "pi": "Pi", "aliases": "Shell aliases",
         "path": "tokenvoice command"][item] ?? item
    }

    /// What the item covers, for the rows.
    public var blurb: String {
        ["claude": "Claude Code and the Claude desktop app",
         "codex": "Codex CLI and the Codex app",
         "pi": "The Pi coding agent",
         "aliases": "claude and codex run through tokenvoice run",
         "path": "Linked into ~/.local/bin"][item] ?? ""
    }

    /// The state shown in the table: the four states of tokenvoiced plus "not found".
    public var stateText: String { notFound ? "not found" : state.rawValue }

    /// The one button in the Integrations table, nil for a harness that isn't here.
    public var action: IntegrationAction? {
        if notFound { return nil }
        if leftover { return .remove(item) }
        switch state {
        case .installed: return .remove(item)
        case .missing: return .install(item)
        case .updateNeeded: return .update(item)
        case .edited: return .repair(item)
        }
    }

    /// Sorted into `order`, unknown items last.
    public static func sorted(_ items: [IntegrationItem]) -> [IntegrationItem] {
        items.sorted { (order.firstIndex(of: $0.item) ?? 99) < (order.firstIndex(of: $1.item) ?? 99) }
    }
}

/// The answer of `POST /integrations/install` and `/uninstall`.
public struct IntegrationsReport: Decodable, Equatable {
    public struct Change: Decodable, Equatable { public var what: String; public var file: String }
    public struct Skip: Decodable, Equatable { public var file: String; public var why: String }

    public var changed: [Change]
    public var skipped: [Skip]
    public var items: [IntegrationItem]
    /// The shell file the alias block went into ("~/.zshrc"), when the aliases were installed (S26).
    public var rc: String?

    public init(changed: [Change] = [], skipped: [Skip] = [], items: [IntegrationItem], rc: String? = nil) {
        self.changed = changed
        self.skipped = skipped
        self.items = items
        self.rc = rc
    }

    /// A file tokenvoiced left alone, as one line, nil when everything was written.
    public var problem: String? {
        guard !skipped.isEmpty else { return nil }
        return skipped.map { "\(Self.tilde($0.file)): \($0.why)" }.joined(separator: "; ")
    }

    static func tilde(_ path: String) -> String {
        let home = NSHomeDirectory()
        return path.hasPrefix(home + "/") ? "~" + path.dropFirst(home.count) : path
    }

    public static func decode(_ data: Data) throws -> IntegrationsReport {
        try JSONDecoder().decode(IntegrationsReport.self, from: data)
    }
}

/// What a button in the Integrations table posts: one item each.
public enum IntegrationAction: Equatable {
    case install(String), update(String), repair(String), remove(String)

    public var item: String {
        switch self { case let .install(i), let .update(i), let .repair(i), let .remove(i): return i }
    }

    public var label: String {
        switch self {
        case .install: return "Install"
        case .update: return "Update"
        case .repair: return "Repair"
        case .remove: return "Remove"
        }
    }

    /// Past tense for the toast.
    public var done: String {
        switch self {
        case .install: return "installed"
        case .update: return "updated"
        case .repair: return "repaired"
        case .remove: return "removed"
        }
    }

    public var removes: Bool { if case .remove = self { return true }; return false }

    /// Runs it. Returns the report, or throws tokenvoiced's error.
    public func run(_ client: SetupClient) async throws -> IntegrationsReport {
        removes ? try await client.uninstall([item]) : try await client.install([item])
    }
}

/// The routes the onboarding and the Integrations section use. `DaemonClient` is the real one;
/// the checks use a fake.
public protocol SetupClient: Sendable {
    func integrations() async throws -> [IntegrationItem]
    func install(_ items: [String]) async throws -> IntegrationsReport
    /// `nil` removes everything ("Uninstall all…").
    func uninstall(_ items: [String]?) async throws -> IntegrationsReport
    /// Downloads these languages, one after another.
    func downloadModels(langs: [String]) async throws
    func speakTest() async throws
}

extension DaemonClient: SetupClient {
    public func integrations() async throws -> [IntegrationItem] {
        try IntegrationsReport.decode(try await send("GET", "/integrations")).items
    }

    public func install(_ items: [String]) async throws -> IntegrationsReport {
        try IntegrationsReport.decode(try await send("POST", "/integrations/install", body: ["items": items]))
    }

    public func uninstall(_ items: [String]?) async throws -> IntegrationsReport {
        try IntegrationsReport.decode(
            try await send("POST", "/integrations/uninstall", body: items.map { ["items": $0] } ?? [:]))
    }

    /// Downloads these languages, one after another; none named, the ones tokenvoiced requires.
    public func downloadModels(langs: [String]) async throws {
        _ = try await send("POST", "/models/download", body: langs.isEmpty ? [:] : ["langs": langs])
    }

    /// Deletes one language's files. tokenvoiced refuses a required language and a running download.
    public func removeModels(lang: String) async throws {
        _ = try await send("POST", "/models/remove", body: ["lang": lang])
    }

    public func speakTest() async throws {
        _ = try await send("POST", "/speak/test")
    }

    /// The Voices section's preview: the test sentence in `lang`, spoken by `voice`.
    public func speakTest(lang: String, voice: String) async throws {
        _ = try await send("POST", "/speak/test", body: ["lang": lang, "voice": voice])
    }
}

extension IntegrationsReport {
    /// `GET /integrations` answers only `items`.
    private enum CodingKeys: String, CodingKey { case changed, skipped, items, rc }

    public init(from decoder: Decoder) throws {
        let c = try decoder.container(keyedBy: CodingKeys.self)
        changed = try c.decodeIfPresent([Change].self, forKey: .changed) ?? []
        skipped = try c.decodeIfPresent([Skip].self, forKey: .skipped) ?? []
        items = try c.decode([IntegrationItem].self, forKey: .items)
        rc = try c.decodeIfPresent(String.self, forKey: .rc)
    }
}

// MARK: - Onboarding

/// The step-by-step onboarding (S8b, variant B): Welcome, Agents, Shell, Voices, Listen, Done.
///
/// A value type: `next()` moves on, or hands back the request to send; the window runs it with
/// `Onboarding.perform` and gives the result to `finished(_:error:)`. A failed step stays on its
/// page with its error, and `next()` again is "Retry". Earlier steps are kept (Fairy Tale).
public struct Onboarding: Equatable {
    public enum Page: Int, CaseIterable {
        case welcome, agents, shell, voices, listen, done

        public var title: String {
            ["Welcome", "Agents", "Shell", "Voices", "Listen", "Done"][rawValue]
        }
    }

    public enum Step: Equatable {
        /// Installs and removes in one go: what was ticked and what was unticked.
        case apply(install: [String], remove: [String]), download(langs: [String]), speakTest
    }

    public static let testSentence = "Hi, I'm TokenVoice. Your agents' replies will sound like this."

    public private(set) var page: Page = .welcome
    public private(set) var items: [IntegrationItem]
    public private(set) var ticks: Set<String>
    public var downloadTicked = true
    public var testTicked = true
    /// From `/state.models`, kept up to date by the window while it is open.
    public var models: SpeakState.Models?
    /// The languages TokenVoice speaks, from `/state.catalog`; nil from a tokenvoiced that sends none.
    public private(set) var catalog: SpeakState.Catalog?
    private let preferred: [String]
    /// The languages to download (S24). The required ones are always in.
    public private(set) var languages: Set<String>
    /// The step being sent, if any.
    public private(set) var running: Step?
    public private(set) var error: String?
    /// The test sentence was played at least once.
    public private(set) var played = false
    /// The rc file setup just wrote the aliases to: Terminal windows already open lack them (S26).
    public private(set) var shellRC: String?
    /// `/state` polls are numbered when sent; those before this one predate the last download step.
    private var freshPoll = 0

    /// `preferred` is the Mac's preferred languages ("fr-CH"): the first one TokenVoice speaks
    /// starts ticked next to the required ones.
    public init(items: [IntegrationItem], models: SpeakState.Models?, catalog: SpeakState.Catalog? = nil,
                preferred: [String] = []) {
        self.items = IntegrationItem.sorted(items)
        self.models = models
        self.catalog = catalog
        self.preferred = preferred
        ticks = Set(items.filter(Self.changeable).map(\.item))
        languages = Self.initialLanguages(catalog, preferred)
    }

    /// The required languages, plus the first preferred language in the catalog.
    private static func initialLanguages(_ catalog: SpeakState.Catalog?, _ preferred: [String]) -> Set<String> {
        guard let catalog else { return [] }
        let codes = catalog.languages.map(\.code)
        let first = preferred.lazy.map { String($0.prefix { $0 != "-" && $0 != "_" }).lowercased() }
            .first { codes.contains($0) }
        return Set(catalog.languages.filter(\.required).map(\.code) + (first.map { [$0] } ?? []))
    }

    /// The catalog from a later `/state`: on a fresh launch the window opens before the first
    /// poll. The first one sets the ticks; later ones leave the user's choice alone.
    public mutating func update(catalog new: SpeakState.Catalog?) {
        guard catalog == nil, let new else { return }
        catalog = new
        languages = Self.initialLanguages(new, preferred)
    }

    /// A language can be ticked or unticked: not a required one, and not while the download runs.
    public func canTickLanguage(_ code: String) -> Bool {
        catalog?.language(code)?.required == false && running == nil && !downloading
    }

    public mutating func toggleLanguage(_ code: String) {
        guard canTickLanguage(code) else { return }
        if languages.contains(code) { languages.remove(code) } else { languages.insert(code) }
    }

    /// What Download posts: the ticked languages, in the catalog's order. None before the first
    /// `/state` brings the catalog: tokenvoiced then fetches the languages it requires.
    public var downloadLangs: [String] { ticked.map(\.code) }

    /// The size of the ticked languages.
    public var downloadMegabytes: Int { ticked.reduce(0) { $0 + $1.sizeBytes } / 1_000_000 }

    /// The ticked languages, in the catalog's order.
    private var ticked: [SpeakState.Catalog.Language] { (catalog?.languages ?? []).filter { languages.contains($0.code) } }

    public func items(on page: Page) -> [IntegrationItem] {
        switch page {
        case .agents: return items.filter(\.isHarness)
        case .shell: return items.filter { !$0.isHarness }
        default: return []
        }
    }

    /// A tick means "wanted": ticked items are installed, unticked installed ones removed.
    /// A harness that isn't here, or a leftover of one, can't be changed from the onboarding.
    static func changeable(_ item: IntegrationItem) -> Bool { !item.notFound && !item.leftover }
    public func isTicked(_ item: IntegrationItem) -> Bool { ticks.contains(item.item) }
    public func canTick(_ item: IntegrationItem) -> Bool { Self.changeable(item) && running == nil }

    public mutating func toggle(_ id: String) {
        guard let it = items.first(where: { $0.item == id }), canTick(it) else { return }
        if ticks.contains(id) { ticks.remove(id) } else { ticks.insert(id) }
    }

    /// Install posts this item: it is ticked and not installed yet.
    func installs(_ it: IntegrationItem) -> Bool { ticks.contains(it.item) && it.state != .installed }
    /// Apply removes this item: it is unticked and has something of ours.
    func removes(_ it: IntegrationItem) -> Bool { Self.changeable(it) && !ticks.contains(it.item) && it.state != .missing }
    /// What Install posts: every ticked item, in the table's order.
    public var toInstall: [String] { items.filter(installs).map(\.item) }
    /// What Apply removes: every unticked item that has something of ours, in the table's order.
    public var toRemove: [String] { items.filter(removes).map(\.item) }
    /// The row changes when the shell page is applied.
    public func pending(_ item: IntegrationItem) -> Bool { installs(item) || removes(item) }
    /// The voices are ready: every required language is here (an optional one may still download).
    public var modelsPresent: Bool { models?.ready ?? false }
    public var downloading: Bool {
        if models?.state == .downloading { return true }
        if case .download = running { return true }
        return false
    }
    func isInstalled(_ id: String) -> Bool { items.first { $0.item == id }?.state == .installed }
    public var codexInstalled: Bool { isInstalled("codex") }

    /// What the Done page says. After setup added the aliases, a window that was already open
    /// has no `tokenvoice` command, so it asks for a new one.
    public var doneMessage: String {
        let start = shellRC != nil ? "Open a new Terminal window and start claude or codex there."
                                   : "Start claude or codex in a terminal."
        return start + (modelsPresent ? " Replies are read when they arrive."
                                      : " Replies are read once the voices are downloaded (Settings…).")
    }
    /// What a Terminal window open before setup runs to get the aliases.
    public var sourceCommand: String? { shellRC.map(Onboarding.sourceCommand) }
    /// The one way a window open before the aliases picks them up; the S27 hint offers it too.
    public static func sourceCommand(_ rc: String) -> String { "source " + rc }

    /// "Next" on the current page: either the page that follows, or the step to send first.
    /// `confirm` sends nothing: the window asks first, and only `next(confirmed: true)` goes ahead.
    public enum Move: Equatable { case moved, send(Step), finish, confirm(removing: [String]) }

    /// Apply on the shell page removes something, so it asks first, like "Uninstall all…".
    public var needsConfirmation: Bool { page == .shell && !toRemove.isEmpty }
    /// The names the confirmation lists.
    public var removalTitles: [String] {
        guard needsConfirmation else { return [] }
        return items.filter(removes).map(\.title)
    }

    /// "Remove Codex and tokenvoice command from TokenVoice?"
    public static func removalTitle(_ names: [String]) -> String {
        let list = names.count < 2 ? names.joined() : names.dropLast().joined(separator: ", ") + " and " + names.last!
        return "Remove \(list) from TokenVoice?"
    }

    public var nextLabel: String {
        if error != nil { return "Retry" }
        switch page {
        case .welcome: return "Get started"
        case .shell:
            if running != nil { return toRemove.isEmpty ? "Installing…" : "Applying…" }
            return !toRemove.isEmpty ? "Apply" : toInstall.isEmpty ? "Next" : "Install"
        case .voices:
            if downloading { return "Downloading…" }
            return downloadTicked && !modelsPresent ? "Download" : "Next"
        case .listen: return played ? "Next" : running != nil ? "Playing…" : testTicked ? "Play" : "Next"
        case .done: return "Close"
        default: return "Next"
        }
    }

    public var canGoNext: Bool { running == nil && !(page == .voices && downloading && !modelsPresent) }
    public var canGoBack: Bool { running == nil && page != .welcome && page != .done }

    public mutating func next(confirmed: Bool = false) -> Move {
        guard canGoNext else { return .moved }
        if needsConfirmation && !confirmed { return .confirm(removing: removalTitles) }
        switch page {
        case .welcome, .agents: break
        case .shell:
            if !toInstall.isEmpty || !toRemove.isEmpty { return start(.apply(install: toInstall, remove: toRemove)) }
        case .voices:
            if downloadTicked && !modelsPresent { return start(.download(langs: downloadLangs)) }
        case .listen:
            if testTicked && !played && modelsPresent { return start(.speakTest) }
        case .done:
            return .finish
        }
        error = nil
        advance()
        return .moved
    }

    public mutating func back() {
        guard canGoBack else { return }
        error = nil
        page = Page(rawValue: page.rawValue - 1)!
        if page == .voices && modelsPresent { page = .shell }
    }

    private mutating func start(_ step: Step) -> Move {
        running = step
        error = nil
        return .send(step)
    }

    /// The pages with nothing to do are passed over: Voices when the voices are here,
    /// Listen when they aren't (there is nothing to play).
    private mutating func advance() {
        page = Page(rawValue: page.rawValue + 1)!
        if page == .voices && modelsPresent { page = .listen }
        if page == .listen && !modelsPresent { page = .done }
    }

    /// The answer to a step: on success the page moves on (the download waits for `/state` to
    /// say present), on failure it stays with the error.
    /// `pollsSent` is the number of `/state` polls sent so far: their answers can't speak for
    /// the download just started.
    public mutating func finished(_ step: Step, error: String?, report: IntegrationsReport? = nil, pollsSent: Int = 0) {
        running = nil
        if let report {
            items = IntegrationItem.sorted(report.items)
            if let rc = report.rc { shellRC = rc }
            // Removed again after Back: there is nothing to source.
            if !isInstalled("aliases") { shellRC = nil }
        }
        let problem = error ?? report?.problem
        if let problem { self.error = problem; return }
        switch step {
        case .apply: advance()
        case .download:
            self.error = nil  // a /state poll sent before the retry may have brought back the old failure
            freshPoll = pollsSent + 1
            if !modelsPresent { models = .init(state: .downloading) }
        case .speakTest: played = true
        }
    }

    /// New `/state.models` from the poll numbered `poll`. A failed download shows its error; one
    /// that finishes moves on to Listen. Polls sent before the last download step are dropped.
    public mutating func update(models new: SpeakState.Models?, poll: Int = .max) {
        guard poll >= freshPoll else { return }
        let wasReady = modelsPresent
        models = new
        guard page == .voices, let new else { return }
        if new.state == .failed { error = new.error ?? "the download failed" }
        if new.ready && !wasReady && running == nil { error = nil; advance() }
    }

    /// Sends one step.
    /// A failure after a removal went through still returns that removal's report, so the rows
    /// show it and Retry doesn't remove again.
    public static func perform(_ step: Step, with client: SetupClient) async -> (error: String?, report: IntegrationsReport?) {
        var report: IntegrationsReport?
        do {
            switch step {
            case let .apply(install, remove):
                if !remove.isEmpty {
                    report = try await client.uninstall(remove)
                    if report?.problem != nil { return (nil, report) }
                }
                if !install.isEmpty { report = try await client.install(install) }
                return (nil, report)
            case let .download(langs): try await client.downloadModels(langs: langs)
            case .speakTest: try await client.speakTest()
            }
            return (nil, nil)
        } catch {
            return (error.localizedDescription, report)
        }
    }
}

/// Whether the onboarding opens at launch: only while `onboarded` is unset in the app's defaults.
public enum OnboardingGate {
    public static let key = "onboarded"

    public static func shouldOpen(_ defaults: UserDefaults) -> Bool { !defaults.bool(forKey: key) }
    /// Finishing and "Skip" both call this.
    public static func markDone(_ defaults: UserDefaults) { defaults.set(true, forKey: key) }
}
