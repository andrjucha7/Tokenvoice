import AppKit
import SwiftUI

/// Floating overview that doesn't steal focus from the terminal (focus drives playback).
/// No system title bar: the view draws the frosted glass, its header and rounded corners
/// (Glass Panel), so the panel itself is clear and only lends its shadow.
final class PanelController {
    let panel: NSPanel
    let model: Model

    init(model: Model) {
        self.model = model
        panel = NSPanel(contentRect: NSRect(x: 0, y: 0, width: 360, height: 600),
                        styleMask: [.borderless, .resizable, .nonactivatingPanel],
                        backing: .buffered, defer: true)
        panel.title = "TokenVoice"
        panel.level = .floating
        panel.isFloatingPanel = true
        panel.hidesOnDeactivate = false
        panel.becomesKeyOnlyIfNeeded = true
        panel.isReleasedWhenClosed = false
        panel.isOpaque = false
        panel.backgroundColor = .clear
        panel.hasShadow = true
        panel.minSize = NSSize(width: 340, height: 260)
        panel.collectionBehavior = [.canJoinAllSpaces, .fullScreenAuxiliary]
        let host = NSHostingView(rootView: OverviewView(model: model) { [weak self] in
            MainActor.assumeIsolated { self?.hide() }
        })
        panel.contentView = host
        panel.setFrameAutosaveName("TokenVoiceOverview3")
        if !panel.setFrameUsingName("TokenVoiceOverview3") { panel.center() }
    }

    @MainActor
    func toggle() {
        if panel.isVisible { hide() } else { show() }
    }

    @MainActor
    func show() {
        panel.orderFrontRegardless()
        panel.invalidateShadow()
        model.panelVisible = true
    }

    @MainActor
    func hide() {
        panel.orderOut(nil)
        model.panelVisible = false
    }
}
