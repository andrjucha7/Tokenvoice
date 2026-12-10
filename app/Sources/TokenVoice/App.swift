import TokenVoiceCore
import AppKit
import SwiftUI

@MainActor
final class AppDelegate: NSObject, NSApplicationDelegate {
    let client = DaemonClient()
    lazy var model = Model(client: client)
    lazy var panel = PanelController(model: model)
    var supervisor: Supervisor?
    let updates = Updates()
    lazy var shortcuts = Shortcuts { [weak self] action in self?.run(action) }
    var frontmost: FrontmostWatcher?
    var sigterm: DispatchSourceSignal?
    lazy var setup = SetupModel(client: client, model: model)
    lazy var prefs = Prefs(model: model)
    lazy var onboardingWindow = GlassWindow(title: "Set Up TokenVoice", size: CGSize(width: 560, height: 560),
                                            autosave: "onboarding", scheme: .light) { [unowned self] in
        OnboardingView(setup: setup, model: model)
    }
    lazy var settingsWindow = GlassWindow(title: "TokenVoice Settings", size: CGSize(width: 1016, height: 756),
                                          autosave: "settings4", resizable: true,
                                          minSize: CGSize(width: 900, height: 600)) { [unowned self] in
        SettingsView(setup: setup, model: model, prefs: prefs, shortcuts: shortcuts)
    }
    var windowWatch: NSObjectProtocol?
    var menuWatch: NSObjectProtocol?

    /// Before anything is set up: nothing may point into the installer disk.
    func askToMoveToApplications() {
        NSApp.activate(ignoringOtherApps: true)
        let alert = NSAlert()
        alert.messageText = "Move TokenVoice to Applications"
        alert.informativeText = "TokenVoice is running from the installer disk. Drag it into the Applications "
            + "folder, then open it from there."
        alert.addButton(withTitle: "Open Applications")
        alert.addButton(withTitle: "Quit")
        if alert.runModal() == .alertFirstButtonReturn {
            NSWorkspace.shared.open(URL(fileURLWithPath: "/Applications"))
        }
        NSApp.terminate(nil)
    }

    func applicationDidFinishLaunching(_ notification: Notification) {
        NSApp.setActivationPolicy(.accessory)
        if Paths.runsFromInstaller(bundlePath: Bundle.main.bundlePath) { return askToMoveToApplications() }
        // Before anything writes to the data dir: bring over the folder from the AgentVoice name.
        if ProcessInfo.processInfo.environment["TOKENVOICE_HOME"] == nil { Paths.migrateLegacyData() }
        updates.start()
        // launchctl / kill send SIGTERM; quit through AppKit so tokenvoiced is stopped too.
        signal(SIGTERM, SIG_IGN)
        let src = DispatchSource.makeSignalSource(signal: SIGTERM, queue: .main)
        src.setEventHandler { NSApp.terminate(nil) }
        src.resume()
        sigterm = src
        let config = Paths.loadConfig()
        let sup = Supervisor(client: client, config: config)
        sup.start()
        supervisor = sup

        shortcuts.start()
        model.notes = shortcuts.notes
        model.showSettings = { [weak self] in self?.showSettings() }
        model.startPolling()
        let watcher = FrontmostWatcher(client: client)
        watcher.start()
        frontmost = watcher
        windowWatch = NotificationCenter.default.addObserver(
            forName: NSWindow.willCloseNotification, object: nil, queue: .main
        ) { [weak self] note in
            let closing = note.object as? NSWindow
            MainActor.assumeIsolated {
                guard let self else { return }
                // A preview belongs to its window: closing onboarding or Settings pauses it.
                if closing === self.onboardingWindow.window || closing === self.settingsWindow.window {
                    self.model.stopPreview()
                }
                DispatchQueue.main.async { self.updateSetupVisible() }
            }
        }
        // Minimizing or bringing a window back changes what is on screen, so the poll speed.
        for name in [NSWindow.didMiniaturizeNotification, NSWindow.didDeminiaturizeNotification] {
            NotificationCenter.default.addObserver(forName: name, object: nil, queue: .main) { [weak self] _ in
                MainActor.assumeIsolated { self?.updateSetupVisible() }
            }
        }
        menuWatch = NotificationCenter.default.addObserver(
            forName: NSApplication.didBecomeActiveNotification, object: nil, queue: .main
        ) { [weak self] _ in MainActor.assumeIsolated { self?.keepMenu() } }
        if OnboardingGate.shouldOpen(.standard) { showOnboarding() }
        else if !Self.quietLaunch { showSettings() }
        Timer.scheduledTimer(withTimeInterval: 5, repeats: true) { [weak self] _ in
            MainActor.assumeIsolated {
                guard let self else { return }
                let p = self.supervisor?.problem
                self.model.notes = self.shortcuts.notes + (p.map { [$0] } ?? [])
            }
        }
    }

    func run(_ action: HotkeyAction) {
        switch action {
        case .panel: panel.toggle()
        case .voice: model.setVoice(nil)
        case .mute: model.mute(session: nil, muted: nil)
        case .faster: model.set("speed", step: 1)
        case .slower: model.set("speed", step: -1)
        case .louder: model.set("volume", step: 1)
        case .quieter: model.set("volume", step: -1)
        case .toggle, .back, .forward, .replay: model.command(action.rawValue)
        }
    }

    func showOnboarding() {
        setup.onFinish = { [weak self] in self?.onboardingWindow.close(); self?.updateSetupVisible() }
        setup.startOnboarding()
        onboardingWindow.show()
        updateSetupVisible()
    }

    func showSettings() {
        setup.loadItems()
        settingsWindow.show()
        updateSetupVisible()
    }

    /// The menu's "Uninstall Integrations…": the same confirmation as Settings' "Uninstall all…".
    func uninstallIntegrations() {
        NSApp.activate(ignoringOtherApps: true)
        let alert = NSAlert()
        alert.messageText = UninstallText.title
        alert.informativeText = UninstallText.message
        alert.alertStyle = .warning
        alert.addButton(withTitle: "Uninstall all").hasDestructiveAction = true
        alert.addButton(withTitle: "Cancel")
        guard alert.runModal() == .alertFirstButtonReturn else { return }
        setup.uninstallAll()
    }

    /// While setup or the main window is open TokenVoice is a regular app: its name and menus
    /// in the menu bar, a Dock icon, and full screen. With both closed it is menu-bar-only again.
    /// A minimized window still counts as open, so its Dock tile stays.
    func updateSetupVisible() {
        let windows = [onboardingWindow.presence, settingsWindow.presence]
        model.setupVisible = AppPresence.onScreen(windows)
        let open = AppPresence.regular(windows)
        let policy: NSApplication.ActivationPolicy = open ? .regular : .accessory
        guard NSApp.activationPolicy() != policy else { return }
        NSApp.setActivationPolicy(policy)
        if open {
            keepMenu()
            NSApp.activate(ignoringOtherApps: true)
        }
    }

    /// TokenVoice's menu, built once.
    lazy var mainMenu = MainMenu.make(settings: #selector(openSettings), updates: #selector(checkForUpdates),
                                      target: self)

    /// SwiftUI puts its own menu bar (View, Window, Help, no ⌘W) in place when the app turns regular
    /// and when it becomes active, so TokenVoice's goes back after each of those.
    func keepMenu() {
        putMenu()
        DispatchQueue.main.async { [weak self] in self?.putMenu() }
    }

    func putMenu() {
        guard NSApp.activationPolicy() == .regular, NSApp.mainMenu !== mainMenu else { return }
        NSApp.mainMenu = mainMenu
    }

    @objc func openSettings() { showSettings() }

    @objc func checkForUpdates() { updates.check() }

    /// A click on the Dock icon (or opening the app again from Finder or Spotlight) brings up the
    /// window: setup while it is still open, otherwise Settings.
    func applicationShouldHandleReopen(_ sender: NSApplication, hasVisibleWindows: Bool) -> Bool {
        if onboardingWindow.presence != .closed { onboardingWindow.show() } else { showSettings() }
        return false
    }

    /// A launch the user didn't start by hand opens no window: at login ("Start at login" says
    /// TokenVoice opens in the menu bar) and the dev loop's restart (`--background`).
    static var quietLaunch: Bool {
        if CommandLine.arguments.contains("--background") { return true }
        let event = NSAppleEventManager.shared().currentAppleEvent
        return event?.eventID == AEEventID(kAEOpenApplication)
            && event?.paramDescriptor(forKeyword: AEKeyword(keyAEPropData))?.enumCodeValue == OSType(keyAELaunchedAsLogInItem)
    }

    func applicationWillTerminate(_ notification: Notification) {
        frontmost?.stop()
        supervisor?.stop()
    }
}

@main
struct TokenVoiceApp: App {
    @NSApplicationDelegateAdaptor(AppDelegate.self) var delegate

    var body: some Scene {
        MenuBarExtra {
            MenuContent(model: delegate.model, showPanel: { delegate.panel.show() },
                        showSetup: { delegate.showOnboarding() },
                        showSettings: { delegate.showSettings() },
                        uninstall: { delegate.uninstallIntegrations() },
                        checkForUpdates: { delegate.checkForUpdates() })
        } label: {
            MenuBarLabel(model: delegate.model)
        }
    }
}
