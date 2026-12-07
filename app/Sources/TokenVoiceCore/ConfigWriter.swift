import Foundation

/// The one writer of `config.toml` (D3, fitness #14): the main window sets one key at a time.
/// Every other byte stays as the user wrote it: comments, order, spacing and sections the app
/// doesn't know. tokenvoiced only reads the file and notices the change on its next tick.
public enum ConfigWriter {
    public enum Value: Equatable {
        case string(String), int(Int), bool(Bool)

        var literal: String {
            switch self {
            case let .string(s):
                return "\"" + s.replacingOccurrences(of: "\\", with: "\\\\").replacingOccurrences(of: "\"", with: "\\\"") + "\""
            case let .int(n): return String(n)
            case let .bool(b): return b ? "true" : "false"
            }
        }
    }

    public static var url: URL { Paths.configURL }

    /// Sets `key` in `[section]` in the file, creating the file and its folder when missing.
    /// The file is replaced whole (a reader never sees half of it). An unreadable file is left alone.
    public static func set(_ section: String, _ key: String, to value: Value, at url: URL = url) throws {
        let target = url.resolvingSymlinksInPath()
        let fm = FileManager.default
        var text = ""
        if fm.fileExists(atPath: target.path) {
            text = try String(contentsOf: target, encoding: .utf8)
        } else {
            try fm.createDirectory(at: target.deletingLastPathComponent(), withIntermediateDirectories: true)
        }
        try Data(setting(section, key, to: value, in: text).utf8).write(to: target, options: .atomic)
    }

    /// `text` with `key` in `[section]` set to `value`: the value replaced in place when the key
    /// is there, else a line added after the section's last line, else the section added at the end.
    public static func setting(_ section: String, _ key: String, to value: Value, in text: String) -> String {
        var lines = text.components(separatedBy: "\n")
        let entry = "\(key) = \(value.literal)"
        var current: String?
        var header: Int?  // the section's header line
        var last: Int?  // the section's last non-blank line
        for (i, line) in lines.enumerated() {
            let bare = Config.stripComment(line).trimmingCharacters(in: .whitespacesAndNewlines)
            if bare.hasPrefix("["), bare.hasSuffix("]") {
                if current == section, let start = header {
                    last = lastLine(of: lines, from: start, before: i)
                    break
                }
                current = String(bare.dropFirst().dropLast()).trimmingCharacters(in: .whitespaces)
                if current == section { header = i }
                continue
            }
            guard current == section else { continue }
            if !line.trimmingCharacters(in: .whitespacesAndNewlines).isEmpty { last = i }
            if let replaced = replacingValue(of: key, in: line, with: value.literal) {
                lines[i] = replaced
                return lines.joined(separator: "\n")
            }
        }
        if let last = last ?? header {
            lines.insert(entry, at: last + 1)
            return lines.joined(separator: "\n")
        }
        var out = text
        if !out.isEmpty {
            if !out.hasSuffix("\n") { out += "\n" }
            if !out.hasSuffix("\n\n") { out += "\n" }
        }
        return out + "[\(section)]\n\(entry)\n"
    }

    /// The last non-blank line of the section from `start` up to the next header at `end`. Comment
    /// lines directly above that header (no blank line between) belong to it, not to the section.
    static func lastLine(of lines: [String], from start: Int, before end: Int) -> Int {
        func blank(_ i: Int) -> Bool { lines[i].trimmingCharacters(in: .whitespaces).isEmpty }
        func comment(_ i: Int) -> Bool { lines[i].trimmingCharacters(in: .whitespaces).hasPrefix("#") }
        var j = end - 1
        while j > start, comment(j) { j -= 1 }
        if j == end - 1 || blank(j) {
            while j > start, blank(j) { j -= 1 }
            return j
        }
        return end - 1  // the comments follow a key with no blank line: they're the section's
    }

    /// The line with its value swapped, when the line sets `key`; spacing and comment kept.
    static func replacingValue(of key: String, in line: String, with literal: String) -> String? {
        let chars = Array(line)
        var i = 0
        while i < chars.count, chars[i] == " " || chars[i] == "\t" { i += 1 }
        guard String(chars[i...]).hasPrefix(key) else { return nil }
        i += key.count
        while i < chars.count, chars[i] == " " || chars[i] == "\t" { i += 1 }
        guard i < chars.count, chars[i] == "=" else { return nil }
        i += 1
        while i < chars.count, chars[i] == " " || chars[i] == "\t" { i += 1 }
        let start = i
        if i < chars.count, chars[i] == "\"" {
            i += 1
            while i < chars.count, chars[i] != "\"" { i += chars[i] == "\\" ? 2 : 1 }
            i = min(i + 1, chars.count)
        } else {
            while i < chars.count, !chars[i].isWhitespace, chars[i] != "#" { i += 1 }
        }
        return String(chars[..<start]) + literal + String(chars[i...])
    }
}
