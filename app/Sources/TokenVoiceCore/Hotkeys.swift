import Foundation

/// A global hotkey like "ctrl+alt+space", as Carbon key code and modifier mask.
public struct HotkeySpec: Equatable {
    public var keyCode: UInt32
    public var modifiers: UInt32

    // Carbon modifier bits (Events.h); spelled out so this target needs no Carbon import.
    public static let cmd: UInt32 = 0x0100, shift: UInt32 = 0x0200, option: UInt32 = 0x0800, control: UInt32 = 0x1000
    public static let allModifiers = control | option | shift | cmd

    /// Each modifier in the order the config text, the defaults and macOS's symbols use, with its
    /// config name, its `NSEvent.ModifierFlags` bit and its symbol.
    static let modifierTable: [(name: String, bit: UInt32, cocoa: UInt, symbol: String)] = [
        ("ctrl", control, 1 << 18, "⌃"), ("alt", option, 1 << 19, "⌥"),
        ("shift", shift, 1 << 17, "⇧"), ("cmd", cmd, 1 << 20, "⌘"),
    ]

    static let modifierNames: [String: UInt32] = [
        "cmd": cmd, "command": cmd, "shift": shift,
        "alt": option, "opt": option, "option": option,
        "ctrl": control, "control": control,
    ]

    // ANSI virtual key codes (HIToolbox/Events.h).
    static let keyCodes: [String: UInt32] = [
        "a": 0, "s": 1, "d": 2, "f": 3, "h": 4, "g": 5, "z": 6, "x": 7, "c": 8, "v": 9,
        "b": 11, "q": 12, "w": 13, "e": 14, "r": 15, "y": 16, "t": 17,
        "1": 18, "2": 19, "3": 20, "4": 21, "6": 22, "5": 23, "9": 25, "7": 26, "8": 28, "0": 29,
        "o": 31, "u": 32, "i": 34, "p": 35, "l": 37, "j": 38, "k": 40, "n": 45, "m": 46,
        "return": 36, "tab": 48, "space": 49, "escape": 53,
        "left": 123, "right": 124, "down": 125, "up": 126,
    ]

    /// Keys named by the character they type. Which key that is depends on the keyboard
    /// layout, so the app asks the layout; the fallback is the US key (= carries +).
    static let characterKeys: [String: (char: Character, fallback: UInt32)] = [
        "plus": ("+", 24), "minus": ("-", 27),
    ]

    public init(keyCode: UInt32, modifiers: UInt32) {
        self.keyCode = keyCode
        self.modifiers = modifiers
    }

    /// Nil for an unknown key, an unknown modifier, or no modifier at all
    /// (a bare key would swallow normal typing system-wide).
    /// `keyFor` maps a character to the key that types it on the current layout.
    public init?(_ text: String, keyFor: (Character) -> UInt32? = { _ in nil }) {
        let parts = text.lowercased().split(separator: "+").map { $0.trimmingCharacters(in: .whitespaces) }
        guard let key = parts.last, parts.count >= 2 else { return nil }
        let code: UInt32
        if let named = Self.characterKeys[key] {
            code = keyFor(named.char) ?? named.fallback
        } else if let known = Self.keyCodes[key] {
            code = known
        } else {
            return nil
        }
        var mods: UInt32 = 0
        for name in parts.dropLast() {
            guard let bit = Self.modifierNames[name] else { return nil }
            mods |= bit
        }
        self.init(keyCode: code, modifiers: mods)
    }

    /// A key press in the recorder; `cocoaFlags` is `NSEvent.ModifierFlags.rawValue`.
    /// Nil without ctrl, alt or cmd (a bare key or shift alone types text) or for a key
    /// TokenVoice can't name in the config.
    public init?(keyCode: UInt32, cocoaFlags: UInt, keyFor: (Character) -> UInt32? = { _ in nil }) {
        guard Self.refusal(keyCode: keyCode, cocoaFlags: cocoaFlags, keyFor: keyFor) == nil else { return nil }
        self.init(keyCode: keyCode, modifiers: Self.carbonModifiers(cocoaFlags))
    }

    /// Why the recorder refuses a key press, or nil when it gives a spec.
    public static func refusal(keyCode: UInt32, cocoaFlags: UInt, keyFor: (Character) -> UInt32? = { _ in nil }) -> String? {
        if carbonModifiers(cocoaFlags) & ~shift == 0 { return "Use ⌃, ⌥ or ⌘ with the key, or it would block typing." }
        if keyName(keyCode, keyFor: keyFor) == nil { return "TokenVoice can't use that key." }
        return nil
    }

    /// `NSEvent.ModifierFlags` bits to Carbon ones; other flags (caps lock, keypad) are dropped.
    static func carbonModifiers(_ cocoaFlags: UInt) -> UInt32 {
        modifierTable.filter { cocoaFlags & $0.cocoa != 0 }.reduce(UInt32(0)) { $0 | $1.bit }
    }

    /// The config string for this spec ("ctrl+alt+space"), which `init(_:keyFor:)` reads back.
    /// A key that types + or - on this layout is written `plus` / `minus`, so the file still
    /// works after a layout change. Nil for a key TokenVoice has no name for.
    public func text(keyFor: (Character) -> UInt32? = { _ in nil }) -> String? {
        guard let key = Self.keyName(keyCode, keyFor: keyFor) else { return nil }
        let mods = Self.modifierTable.filter { modifiers & $0.bit != 0 }.map(\.name)
        return (mods + [key]).joined(separator: "+")
    }

    /// The shortcut as macOS shows it: "⌃⌥⇧⌘" then the key ("⌃⌥Space", "⌃⌥←").
    public func symbols(keyFor: (Character) -> UInt32? = { _ in nil }) -> String {
        let mods = Self.modifierTable.filter { modifiers & $0.bit != 0 }.map(\.symbol).joined()
        let name = Self.keyName(keyCode, keyFor: keyFor)
        let key = name.flatMap { Self.keySymbols[$0] } ?? name?.uppercased() ?? "Key \(keyCode)"
        return mods + key
    }

    static let keySymbols: [String: String] = [
        "space": "Space", "return": "↩", "tab": "⇥", "escape": "⎋",
        "left": "←", "right": "→", "up": "↑", "down": "↓", "plus": "+", "minus": "-",
    ]

    static func keyName(_ code: UInt32, keyFor: (Character) -> UInt32?) -> String? {
        for (name, key) in characterKeys where (keyFor(key.char) ?? key.fallback) == code { return name }
        return keyCodes.first { $0.value == code }?.key
    }
}

/// What each hotkey does. Raw values are the `[hotkeys]` keys in config.toml, and also
/// tokenvoiced `/command` actions for toggle, back, forward and replay.
public enum HotkeyAction: String, CaseIterable {
    case toggle, back, forward, replay, panel, voice, mute, faster, slower, louder, quieter

    public var defaultSpec: String {
        switch self {
        case .toggle: return "ctrl+alt+space"
        case .back: return "ctrl+alt+left"
        case .forward: return "ctrl+alt+right"
        case .replay: return "ctrl+alt+r"
        case .panel: return "ctrl+alt+v"
        case .voice: return "ctrl+alt+m"
        case .mute: return "ctrl+alt+shift+m"
        case .faster: return "ctrl+alt+plus"
        case .slower: return "ctrl+alt+minus"
        case .louder: return "ctrl+alt+up"
        case .quieter: return "ctrl+alt+down"
        }
    }

    /// `defaultSpec` as a key on this layout (every default parses: checked).
    public func defaultKey(keyFor: (Character) -> UInt32? = { _ in nil }) -> HotkeySpec {
        HotkeySpec(defaultSpec, keyFor: keyFor)!
    }

    /// The Hotkeys section's row label: what the key does (`scope.md` Controls).
    public var label: String {
        switch self {
        case .toggle: return "Pause / continue"
        case .back: return "Back 5 seconds"
        case .forward: return "Forward 5 seconds"
        case .replay: return "Replay the reply"
        case .panel: return "Show or hide the panel"
        case .voice: return "Voice on / off"
        case .mute: return "Mute the current session"
        case .faster: return "Faster"
        case .slower: return "Slower"
        case .louder: return "Louder"
        case .quieter: return "Quieter"
        }
    }

    /// The other action that already has `spec` in `keys`, if any: two actions can't share a key.
    public func conflict(_ spec: HotkeySpec, in keys: [HotkeyAction: HotkeySpec]) -> HotkeyAction? {
        Self.allCases.first { $0 != self && keys[$0] == spec }
    }

    /// A hand edit can give two actions one shortcut: the first in the list keeps it, and each
    /// later one loses its shortcut and gets a problem naming the action that has it.
    public static func droppingDuplicates(_ keys: [HotkeyAction: HotkeySpec])
        -> (keys: [HotkeyAction: HotkeySpec], problems: [HotkeyAction: String]) {
        var kept: [HotkeyAction: HotkeySpec] = [:]
        var problems: [HotkeyAction: String] = [:]
        for a in allCases {
            guard let spec = keys[a] else { continue }
            if let first = a.conflict(spec, in: kept) {
                problems[a] = "hotkeys.\(a.rawValue): same shortcut as \(first.rawValue)"
            } else {
                kept[a] = spec
            }
        }
        return (kept, problems)
    }
}
