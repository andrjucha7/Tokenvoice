import Foundation

/// `config.toml` in the data dir. Only the subset we need: `[section]` headers and
/// `key = "string"` lines; comments with `#`. Unknown keys are ignored.
///
///     [hotkeys]
///     toggle = "ctrl+alt+space"
///     [tokenvoiced]
///     python = "/Users/me/.local/share/tokenvoice/venv/bin/python"
public struct Config: Equatable {
    public var values: [String: [String: String]] = [:]

    public init(values: [String: [String: String]] = [:]) {
        self.values = values
    }

    public init(parsing text: String) {
        var section = ""
        for raw in text.split(whereSeparator: \.isNewline) {
            let line = Self.stripComment(String(raw)).trimmingCharacters(in: .whitespaces)
            if line.isEmpty { continue }
            if line.hasPrefix("["), line.hasSuffix("]") {
                section = String(line.dropFirst().dropLast()).trimmingCharacters(in: .whitespaces)
                continue
            }
            guard let eq = line.firstIndex(of: "=") else { continue }
            let key = line[..<eq].trimmingCharacters(in: .whitespaces)
            var value = line[line.index(after: eq)...].trimmingCharacters(in: .whitespaces)
            if value.count >= 2, value.hasPrefix("\""), value.hasSuffix("\"") {
                value = String(value.dropFirst().dropLast())
            }
            values[section, default: [:]][key] = value
        }
    }

    static func stripComment(_ line: String) -> String {
        var inQuotes = false
        for (i, ch) in line.enumerated() {
            if ch == "\"" { inQuotes.toggle() }
            if ch == "#", !inQuotes { return String(line.prefix(i)) }
        }
        return line
    }

    public subscript(section: String, key: String) -> String? { values[section]?[key] }

    /// Hotkeys with defaults; an invalid entry falls back to the default and is reported.
    /// `keyFor` is passed to `HotkeySpec`: which key types a character on this layout.
    public func hotkeys(keyFor: (Character) -> UInt32? = { _ in nil })
        -> (keys: [HotkeyAction: HotkeySpec], problems: [HotkeyAction: String]) {
        var keys: [HotkeyAction: HotkeySpec] = [:]
        var problems: [HotkeyAction: String] = [:]
        for action in HotkeyAction.allCases {
            let text = self["hotkeys", action.rawValue] ?? action.defaultSpec
            if let spec = HotkeySpec(text, keyFor: keyFor) {
                keys[action] = spec
            } else {
                problems[action] = "hotkeys.\(action.rawValue): can't use \"\(text)\""
                keys[action] = action.defaultKey(keyFor: keyFor)
            }
        }
        return (keys, problems)
    }
}

public enum Paths {
    public static var dataDir: URL {
        if let o = ProcessInfo.processInfo.environment["TOKENVOICE_HOME"], !o.isEmpty {
            return URL(fileURLWithPath: o)
        }
        return FileManager.default.homeDirectoryForCurrentUser
            .appendingPathComponent("Library/Application Support/TokenVoice")
    }

    /// Moves the old AgentVoice folder to `dataDir` once and leaves a symlink at the old
    /// path, so hook commands installed under the old name keep working. Same rule as
    /// `migrate_legacy_data` in the Python client; whichever runs first wins.
    @discardableResult
    public static func migrateLegacyData(to new: URL = dataDir) -> Bool {
        let fm = FileManager.default
        let old = new.deletingLastPathComponent().appendingPathComponent("AgentVoice")
        var isDir: ObjCBool = false
        let oldIsLink = (try? fm.destinationOfSymbolicLink(atPath: old.path)) != nil
        guard !fm.fileExists(atPath: new.path), !oldIsLink,
              fm.fileExists(atPath: old.path, isDirectory: &isDir), isDir.boolValue
        else { return false }
        do {
            try fm.moveItem(at: old, to: new)
            try fm.createSymbolicLink(at: old, withDestinationURL: new)
            return true
        } catch {
            return false
        }
    }

    public static var port: Int {
        Int(ProcessInfo.processInfo.environment["TOKENVOICE_PORT"] ?? "") ?? 8765
    }

    /// The Python that runs tokenvoiced: `[tokenvoiced] python` from config.toml, else the runtime
    /// the release bundles (Resources/runtime), else the dev venv that `scripts/dev.sh` keeps.
    public static func daemonPython(configured: String?, resources: URL?, home: URL,
                                    exists: (String) -> Bool = FileManager.default.isExecutableFile(atPath:)) -> String {
        if let configured { return configured }
        if let bundled = resources?.appendingPathComponent("runtime/bin/python3").path, exists(bundled) {
            return bundled
        }
        return home.appendingPathComponent(".local/share/tokenvoice/venv/bin/python").path
    }

    /// The app runs off the installer disk (the DMG window) or a copy Gatekeeper translocated.
    /// Set up from there, the `tokenvoice` link and the hooks would point into a disk that goes
    /// away on eject, so the app asks to be moved to Applications first (S13 try-it). The DMG is
    /// told apart by its read-only volume, so an app kept on a writable external disk still runs.
    public static func runsFromInstaller(bundlePath: String,
                                         readOnly: (String) -> Bool = volumeIsReadOnly) -> Bool {
        bundlePath.contains("/AppTranslocation/") || readOnly(bundlePath)
    }

    public static func volumeIsReadOnly(_ path: String) -> Bool {
        let values = try? URL(fileURLWithPath: path).resourceValues(forKeys: [.volumeIsReadOnlyKey])
        return values?.volumeIsReadOnly ?? false
    }

    public static var configURL: URL { dataDir.appendingPathComponent("config.toml") }

    public static func loadConfig() -> Config {
        guard let text = try? String(contentsOf: configURL, encoding: .utf8) else { return Config() }
        return Config(parsing: text)
    }
}
