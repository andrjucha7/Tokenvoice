import TokenVoiceCore
import Carbon

/// Global hotkeys through Carbon `RegisterEventHotKey`: no Accessibility permission needed.
final class HotkeyCenter {
    private var refs: [EventHotKeyRef] = []
    private var actions: [UInt32: () -> Void] = [:]
    private var nextId: UInt32 = 1
    private var handler: EventHandlerRef?
    private static let signature: OSType = 0x4156_4F49  // "AVOI"

    init() {
        var type = EventTypeSpec(eventClass: OSType(kEventClassKeyboard), eventKind: UInt32(kEventHotKeyPressed))
        let me = Unmanaged.passUnretained(self).toOpaque()
        InstallEventHandler(GetApplicationEventTarget(), { _, event, user in
            guard let event, let user else { return OSStatus(eventNotHandledErr) }
            var hk = EventHotKeyID()
            let err = GetEventParameter(event, EventParamName(kEventParamDirectObject), EventParamType(typeEventHotKeyID),
                                        nil, MemoryLayout<EventHotKeyID>.size, nil, &hk)
            guard err == noErr else { return err }
            let center = Unmanaged<HotkeyCenter>.fromOpaque(user).takeUnretainedValue()
            DispatchQueue.main.async { center.actions[hk.id]?() }
            return noErr
        }, 1, &type, me, &handler)
    }

    /// False when another app already owns that combination.
    @discardableResult
    func register(_ spec: HotkeySpec, _ action: @escaping () -> Void) -> Bool {
        let id = nextId
        nextId += 1
        var ref: EventHotKeyRef?
        let err = RegisterEventHotKey(spec.keyCode, spec.modifiers, EventHotKeyID(signature: Self.signature, id: id),
                                      GetApplicationEventTarget(), 0, &ref)
        guard err == noErr, let ref else { return false }
        refs.append(ref)
        actions[id] = action
        return true
    }

    /// Frees every hotkey: before registering a new set (S16), and while a shortcut is recorded.
    func unregisterAll() {
        refs.forEach { UnregisterEventHotKey($0) }
        refs = []
        actions = [:]
    }

    /// The enabled system shortcuts (Keyboard Shortcuts in System Settings, such as ⌃Space for
    /// input sources). Registering one of them still works, but both fire.
    static func macOSShortcuts() -> [HotkeySpec] {
        var list: Unmanaged<CFArray>?
        guard CopySymbolicHotKeys(&list) == noErr, let array = list?.takeRetainedValue() as? [[String: Any]] else { return [] }
        return array.compactMap { entry in
            guard (entry[kHISymbolicHotKeyEnabled as String] as? Bool) == true,
                  let code = (entry[kHISymbolicHotKeyCode as String] as? NSNumber)?.uint32Value,
                  let mods = (entry[kHISymbolicHotKeyModifiers as String] as? NSNumber)?.uint32Value
            else { return nil }
            return HotkeySpec(keyCode: code, modifiers: mods & HotkeySpec.allModifiers)
        }
    }

    /// The key that types `char` without modifiers on the current keyboard layout
    /// (on QWERTZ, + and - have their own keys). Nil if no key does.
    static func keyOnCurrentLayout(_ char: Character) -> UInt32? {
        guard let source = TISCopyCurrentKeyboardLayoutInputSource()?.takeRetainedValue(),
              let raw = TISGetInputSourceProperty(source, kTISPropertyUnicodeKeyLayoutData)
        else { return nil }
        let data = Unmanaged<CFData>.fromOpaque(raw).takeUnretainedValue() as Data
        return data.withUnsafeBytes { bytes -> UInt32? in
            guard let layout = bytes.bindMemory(to: UCKeyboardLayout.self).baseAddress else { return nil }
            for code in UInt16(0)..<128 {
                var dead: UInt32 = 0
                var length = 0
                var chars = [UniChar](repeating: 0, count: 4)
                let err = UCKeyTranslate(layout, code, UInt16(kUCKeyActionDown), 0, UInt32(LMGetKbdType()),
                                         OptionBits(kUCKeyTranslateNoDeadKeysBit), &dead, chars.count, &length, &chars)
                if err == noErr, length == 1, Character(UnicodeScalar(chars[0]) ?? " ") == char {
                    return UInt32(code)
                }
            }
            return nil
        }
    }

    deinit {
        refs.forEach { UnregisterEventHotKey($0) }
        if let handler { RemoveEventHandler(handler) }
    }
}
