import AppKit
#if canImport(Sparkle)
import Sparkle

/// Updates through Sparkle 2 (S14). Info.plist holds the settings (packaging/Info.plist): the appcast
/// of the latest GitHub release, checked once a day in the release, EdDSA-signed updates only, and no
/// system profile (D24). Sparkle is linked by scripts/build_app.sh from the pinned release.
@MainActor
final class Updates: NSObject, SPUStandardUserDriverDelegate {
    private lazy var controller = SPUStandardUpdaterController(
        startingUpdater: false, updaterDelegate: nil, userDriverDelegate: self)

    /// After the launch checks: never from the installer disk, where nothing may be set up.
    func start() { controller.startUpdater() }

    /// The menus' Check for Updates…: TokenVoice is a menu bar app, so it comes to the front first.
    func check() {
        NSApp.activate(ignoringOtherApps: true)
        controller.checkForUpdates(nil)
    }

    /// A menu bar app has no window to come back to: a scheduled check that finds an update shows
    /// Sparkle's window without taking focus, instead of a reminder nobody would see.
    nonisolated var supportsGentleScheduledUpdateReminders: Bool { true }
}
#else
/// A plain `swift build` in app/ (S30): no Sparkle, so no updater. scripts/build_app.sh and the
/// release link Sparkle, and the release check refuses an app that does not link it.
@MainActor
final class Updates: NSObject {
    func start() {}

    func check() {
        NSApp.activate(ignoringOtherApps: true)
        let alert = NSAlert()
        alert.messageText = "This build has no updater"
        alert.informativeText = "It was built without Sparkle. Build with scripts/build_app.sh, or install TokenVoice from GitHub Releases."
        alert.runModal()
    }
}
#endif
