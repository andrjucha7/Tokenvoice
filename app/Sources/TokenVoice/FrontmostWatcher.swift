import TokenVoiceCore
import AppKit

/// Tells tokenvoiced which app is in front (D7, D15), so a desktop session of Claude desktop or
/// Codex Desktop becomes current when its app does. Wrapped terminal sessions don't need this:
/// their wrapper reports focus itself.
@MainActor
final class FrontmostWatcher {
    let client: DaemonClient
    private var observer: NSObjectProtocol?
    private var launch: Task<Void, Never>?

    /// How long the launch post keeps trying while tokenvoiced is still starting.
    static let launchRetries = 30

    init(client: DaemonClient) {
        self.client = client
    }

    func start() {
        observer = NSWorkspace.shared.notificationCenter.addObserver(
            forName: NSWorkspace.didActivateApplicationNotification, object: nil, queue: .main
        ) { [weak self] note in
            let app = note.userInfo?[NSWorkspace.applicationUserInfoKey] as? NSRunningApplication
            guard let id = Self.reportable(app?.bundleIdentifier) else { return }
            MainActor.assumeIsolated { self?.post(id) }
        }
        // The app in front at launch; tokenvoiced may still be starting, so retry (LaunchFocus).
        let client = self.client
        launch = Task {
            await LaunchFocus.announce(
                retries: Self.launchRetries,
                frontmost: {
                    await MainActor.run { Self.reportable(NSWorkspace.shared.frontmostApplication?.bundleIdentifier) }
                },
                post: { await client.focusApp($0) },
                pause: { try? await Task.sleep(nanoseconds: 1_000_000_000) }
            )
        }
    }

    /// The app's bundle id, or nil for TokenVoice itself: its own panel coming forward is not
    /// leaving the agent's app.
    nonisolated static func reportable(_ id: String?) -> String? {
        id == Bundle.main.bundleIdentifier ? nil : id
    }

    private func post(_ id: String) {
        let client = self.client
        Task { await client.focusApp(id) }
    }

    func stop() {
        if let observer { NSWorkspace.shared.notificationCenter.removeObserver(observer) }
        observer = nil
        launch?.cancel()
        launch = nil
    }
}
