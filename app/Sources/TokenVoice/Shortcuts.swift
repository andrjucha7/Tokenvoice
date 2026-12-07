import TokenVoiceCore
import Foundation

/// The global hotkeys in effect and the Hotkeys section's state (S16). Only the app reads
/// `[hotkeys]` (tokenvoiced ignores it), so this watches `config.toml` itself: a change from the
/// window or by hand registers the new set at once, without a restart. Recording writes through
/// `ConfigWriter` (D3), in the same text form a hand edit uses.
@MainActor
final class Shortcuts: ObservableObject {
    @Published private(set) var keys: [HotkeyAction: HotkeySpec] = [:]
    /// Per action: why its configured value isn't in effect (a bad hand edit, a duplicate).
    @Published private(set) var problems: [HotkeyAction: String] = [:]
    /// Actions whose shortcut another app already has.
    @Published private(set) var taken: Set<HotkeyAction> = []
    /// Actions whose shortcut macOS also uses as a system shortcut.
    @Published private(set) var usedByMacOS: Set<HotkeyAction> = []
    /// Why the last recording or reset on a row wasn't saved.
    @Published var refusal: (action: HotkeyAction, text: String)?
    @Published var writeError: String?
    /// The row whose field is recording. TokenVoice's own hotkeys are off meanwhile, so pressing
    /// one of them records it instead of acting on it.
    @Published var recording: HotkeyAction? {
        didSet {
            guard (oldValue == nil) != (recording == nil) else { return }
            if recording == nil { register() } else { center.unregisterAll() }
        }
    }

    let keyFor: (Character) -> UInt32? = HotkeyCenter.keyOnCurrentLayout
    private let center = HotkeyCenter()
    private let run: (HotkeyAction) -> Void
    private var applied: [String: String]?
    private var timer: Timer?

    init(run: @escaping (HotkeyAction) -> Void) {
        self.run = run
    }

    /// Lines for the panel's notes: the configured values not in effect. A shortcut another
    /// app has shows on its row only (S16 replaced that launch-time note).
    var notes: [String] {
        HotkeyAction.allCases.compactMap { problems[$0] }
    }

    func start() {
        reload()
        timer = Timer.scheduledTimer(withTimeInterval: 2, repeats: true) { [weak self] _ in
            MainActor.assumeIsolated { self?.reload() }
        }
    }

    /// Reads `[hotkeys]` and registers the set when it changed since the last time.
    func reload(force: Bool = false) {
        let config = Paths.loadConfig()
        let section = config.values["hotkeys"] ?? [:]
        guard force || section != applied else { return }
        applied = section
        let (parsed, bad) = config.hotkeys(keyFor: keyFor)
        let (keys, dupes) = HotkeyAction.droppingDuplicates(parsed)
        self.keys = keys
        problems = bad.merging(dupes) { $1 }
        let system = HotkeyCenter.macOSShortcuts()
        usedByMacOS = Set(keys.filter { system.contains($0.value) }.map(\.key))
        if recording == nil { register() }
    }

    private func register() {
        center.unregisterAll()
        var taken: Set<HotkeyAction> = []
        for a in HotkeyAction.allCases {
            guard let spec = keys[a] else { continue }
            if !center.register(spec, { [weak self] in self?.run(a) }) { taken.insert(a) }
        }
        self.taken = taken
    }

    func isDefault(_ a: HotkeyAction) -> Bool {
        problems[a] == nil && keys[a] == a.defaultKey(keyFor: keyFor)
    }

    /// A key press in `action`'s field. Esc without modifiers is handled by the field (cancel).
    func record(_ action: HotkeyAction, keyCode: UInt16, cocoaFlags: UInt) {
        guard let spec = HotkeySpec(keyCode: UInt32(keyCode), cocoaFlags: cocoaFlags, keyFor: keyFor),
              let text = spec.text(keyFor: keyFor)
        else {
            refusal = HotkeySpec.refusal(keyCode: UInt32(keyCode), cocoaFlags: cocoaFlags, keyFor: keyFor).map { (action, $0) }
            return  // keep recording: the next press may work
        }
        save(action, spec, text)  // before ending the recording, so the set is registered once
        recording = nil
    }

    func reset(_ action: HotkeyAction) {
        save(action, action.defaultKey(keyFor: keyFor), action.defaultSpec)
    }

    func resetAll() {
        writeError = nil
        for a in HotkeyAction.allCases where !isDefault(a) { write(a, a.defaultSpec) }
        refusal = nil
        reload(force: true)
    }

    private func save(_ action: HotkeyAction, _ spec: HotkeySpec, _ text: String) {
        if let other = action.conflict(spec, in: keys) {
            refusal = (action, "Already used by \(other.label)")
            return
        }
        refusal = nil
        writeError = nil
        write(action, text)
        reload(force: true)
    }

    /// Sets `writeError` on failure and never clears it, so one failed write in "Reset all"
    /// stays visible after later ones succeed.
    private func write(_ action: HotkeyAction, _ text: String) {
        do {
            try ConfigWriter.set("hotkeys", action.rawValue, to: .string(text))
        } catch {
            writeError = "Couldn't write config.toml: \(error.localizedDescription)"
        }
    }
}
