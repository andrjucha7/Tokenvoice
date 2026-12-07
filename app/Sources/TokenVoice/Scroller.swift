import AppKit
import SwiftUI

extension View {
    /// Keeps the enclosing scroll view's bar on screen whenever the content is taller than the view,
    /// even with "Show scroll bars: When scrolling" (S17): a legacy scroller, whose knob drags and
    /// whose track pages. Put it on the content inside a `ScrollView`.
    func alwaysShowsScroller() -> some View { background(LegacyScroller()) }
}

private struct LegacyScroller: NSViewRepresentable {
    func makeNSView(context: Context) -> Probe { Probe() }
    func updateNSView(_ v: Probe, context: Context) { v.apply() }

    final class Probe: NSView {
        private var observer: NSObjectProtocol?

        override func viewDidMoveToWindow() {
            super.viewDidMoveToWindow()
            apply()
            guard observer == nil, window != nil else { return }
            // The scroll view takes the new system style on this notification; set ours after it.
            observer = NotificationCenter.default.addObserver(
                forName: NSScroller.preferredScrollerStyleDidChangeNotification, object: nil, queue: .main
            ) { [weak self] _ in
                DispatchQueue.main.async { MainActor.assumeIsolated { self?.apply() } }
            }
        }

        deinit {
            if let observer { NotificationCenter.default.removeObserver(observer) }
        }

        func apply() {
            guard let s = enclosingScrollView else { return }
            if s.scrollerStyle != .legacy { s.scrollerStyle = .legacy }
            s.hasVerticalScroller = true
            s.autohidesScrollers = true  // none when everything fits
        }
    }
}
