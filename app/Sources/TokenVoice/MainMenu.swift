import AppKit

/// The menu bar while a TokenVoice window is open (the app is then a regular app, see
/// `AppDelegate.updateSetupVisible`): the app menu, Edit for text fields, and Window,
/// which gives ⌘W, ⌘M and full screen.
enum MainMenu {
    @MainActor
    static func make(settings: Selector, updates: Selector, target: AnyObject) -> NSMenu {
        let bar = NSMenu()
        @discardableResult func menu(_ title: String, _ items: [NSMenuItem]) -> NSMenu {
            let m = NSMenu(title: title)
            items.forEach(m.addItem)
            let top = NSMenuItem(title: title, action: nil, keyEquivalent: "")
            top.submenu = m
            bar.addItem(top)
            return m
        }
        func item(_ title: String, _ action: Selector?, _ key: String = "",
                  _ mods: NSEvent.ModifierFlags = .command) -> NSMenuItem {
            let i = NSMenuItem(title: title, action: action, keyEquivalent: key)
            i.keyEquivalentModifierMask = mods
            return i
        }
        menu("TokenVoice", [
            item("About TokenVoice", #selector(NSApplication.orderFrontStandardAboutPanel(_:))),
            { let i = item("Check for Updates…", updates); i.target = target; return i }(),
            .separator(),
            // An explicit target: under SwiftUI the app delegate is a wrapper, so the responder chain
            // never reaches `AppDelegate`. No shortcut.
            { let i = item("Settings…", settings); i.target = target; return i }(),
            .separator(),
            item("Hide TokenVoice", #selector(NSApplication.hide(_:)), "h"),
            item("Hide Others", #selector(NSApplication.hideOtherApplications(_:)), "h", [.command, .option]),
            item("Show All", #selector(NSApplication.unhideAllApplications(_:))),
            .separator(),
            item("Quit TokenVoice", #selector(NSApplication.terminate(_:)), "q"),
        ])
        menu("Edit", [
            item("Undo", Selector(("undo:")), "z"),
            item("Redo", Selector(("redo:")), "z", [.command, .shift]),
            .separator(),
            item("Cut", #selector(NSText.cut(_:)), "x"),
            item("Copy", #selector(NSText.copy(_:)), "c"),
            item("Paste", #selector(NSText.paste(_:)), "v"),
            item("Select All", #selector(NSText.selectAll(_:)), "a"),
        ])
        NSApp.windowsMenu = menu("Window", [
            item("Close", #selector(NSWindow.performClose(_:)), "w"),
            item("Minimize", #selector(NSWindow.performMiniaturize(_:)), "m"),
            item("Zoom", #selector(NSWindow.performZoom(_:))),
            item("Enter Full Screen", #selector(NSWindow.toggleFullScreen(_:)), "f", [.command, .control]),
        ])
        return bar
    }
}
