import AppKit
import SwiftUI
import TokenVoiceCore

/// The panel's two styles. Both share the Glass Panel layout; they differ in the surface.
/// Glass: frosted, follows Light and Dark Mode. Parchment: frosted warm paper, always light.
enum PanelStyle: String, CaseIterable {
    case glass, parchment

    static let key = "panelStyle"
    var name: String { self == .glass ? "Glass" : "Parchment" }
    var other: PanelStyle { self == .glass ? .parchment : .glass }
}

/// The Glass Panel look, in the website's colours (tokenvoice-site, the panel mock in
/// `design/Main.dc.html`): warm paper in Light Mode, graphite in Dark Mode, and the brand
/// blue (#1A89F8, lit from #4AA3FA) for the play button, the switch and the part of the
/// reply already heard, and for the "alive but not current" status dot.
struct Theme {
    var tint, border, text, muted, fill, fill2, sep, selected, wave: Color
    var accent, onAccent, accentText, ok, err: Color
    /// Small upper-case labels ("SESSIONS"), a quiet ended dot, and the white chips with a hairline edge.
    var label, idle, control, controlEdge: Color
    /// Blur whatever sits behind the window.
    var blur = true
    /// Blur with the light material even in Dark Mode (Parchment stays paper-coloured).
    var lightBlur = false

    /// The brand blue, top to bottom, as on the site's buttons. Shared with the windows.
    static let brandFill = LinearGradient(colors: [hex(Brand.blueTop), hex(Brand.blue)], startPoint: .top, endPoint: .bottom)
    var accentFill: LinearGradient { Theme.brandFill }

    /// The heard part of the waveform: #6CB4FB down to the brand blue, as on the site.
    var heardFill: LinearGradient {
        LinearGradient(colors: [Theme.hex(Brand.blueLight), accent], startPoint: .top, endPoint: .bottom)
    }

    static let light = Theme(
        tint: hex(0xFCF8F2, 0.94), border: hex(0xFFFFFF, 0.70), text: hex(0x1F1A12), muted: hex(0x5A5144),
        fill: hex(0xFFFFFF, 0.55), fill2: hex(0x1F1A12, 0.06), sep: hex(0x1F1A12, 0.10), selected: hex(0xFFFFFF, 0.6),
        wave: hex(0x1F1A12, 0.18),
        accent: hex(Brand.blue), onAccent: hex(0xFFFFFF),
        accentText: hex(0x0F6CD0), ok: hex(0x2F6E4F), err: hex(0xA93D1A),
        label: hex(0x8A7F6E), idle: hex(0xB5AC9D), control: hex(0xFFFFFF, 0.7), controlEdge: hex(0x1F1A12, 0.10))

    static let dark = Theme(
        tint: hex(0x2B2C30, 0.88), border: hex(0xFFFFFF, 0.09), text: hex(0xF2F2F4), muted: hex(0xA1A1A6),
        fill: hex(0xFFFFFF, 0.07), fill2: hex(0xFFFFFF, 0.12), sep: hex(0xFFFFFF, 0.08), selected: hex(0xFFFFFF, 0.17),
        wave: hex(0xFFFFFF, 0.26),
        accent: hex(Brand.blue), onAccent: hex(0xFFFFFF),
        accentText: hex(0x6CB4FB), ok: hex(0x62B48C), err: hex(0xE58560),
        label: hex(0x8E8E93), idle: hex(0x6E6E73), control: hex(0xFFFFFF, 0.08), controlEdge: hex(0xFFFFFF, 0.10))

    /// Frosted warm paper, a shade deeper than Glass in Light Mode, with the same blue.
    /// Light in Dark Mode too.
    static let parchment: Theme = {
        var t = light
        t.tint = hex(0xF7EEE1, 0.96)
        t.fill = hex(0xFFFFFF, 0.45)
        t.fill2 = hex(0x1F1A12, 0.08)
        t.lightBlur = true
        return t
    }()

    static func of(_ scheme: ColorScheme, _ style: PanelStyle = .glass) -> Theme {
        switch style {
        case .glass: return scheme == .dark ? dark : light
        case .parchment: return parchment
        }
    }

    static func hex(_ v: UInt32, _ opacity: Double = 1) -> Color {
        Color(.sRGB, red: Double((v >> 16) & 0xFF) / 255, green: Double((v >> 8) & 0xFF) / 255,
              blue: Double(v & 0xFF) / 255, opacity: opacity)
    }
}

extension Theme {
    /// A session's status dot (`mvp.md` §5): the current session green, a live one in the
    /// brand blue, an ended one a quiet grey.
    func color(_ tone: SpeakState.Session.Tone) -> Color {
        switch tone {
        case .green: Theme.hex(0x34C759)
        case .yellow: accent
        case .grey: idle
        }
    }
}

private struct ThemeKey: EnvironmentKey { static let defaultValue = Theme.light }

extension EnvironmentValues {
    var theme: Theme {
        get { self[ThemeKey.self] }
        set { self[ThemeKey.self] = newValue }
    }
}

/// Puts the theme that matches the chosen style and the system appearance into the environment.
struct Themed<Content: View>: View {
    @Environment(\.colorScheme) var scheme
    @AppStorage(PanelStyle.key) var style: PanelStyle = .glass
    @ViewBuilder var content: Content
    var body: some View {
        content.environment(\.theme, Theme.of(scheme, style))
            .environment(\.colorScheme, style == .parchment ? .light : scheme)
    }
}

// MARK: - Glass

/// Blurs whatever sits behind the window. Always drawn active: the panel never
/// becomes key, and an inactive material would turn flat grey.
struct BehindWindowBlur: NSViewRepresentable {
    var light = false
    func makeNSView(context: Context) -> NSVisualEffectView {
        let v = NSVisualEffectView()
        v.material = .popover
        v.blendingMode = .behindWindow
        v.state = .active
        if light { v.appearance = NSAppearance(named: .aqua) }
        return v
    }
    func updateNSView(_ nsView: NSVisualEffectView, context: Context) {}
}

/// The panel surface: blur (Glass only), the theme's tint, a white edge and 20 pt corners.
struct GlassSurface: ViewModifier {
    @Environment(\.theme) var t
    var radius: CGFloat = 20

    func body(content: Content) -> some View {
        let shape = RoundedRectangle(cornerRadius: radius, style: .continuous)
        content
            .background(t.tint)
            .background { if t.blur { BehindWindowBlur(light: t.lightBlur) } }
            .clipShape(shape)
            .overlay(shape.strokeBorder(t.border, lineWidth: 1))
    }
}

extension View {
    func glass(radius: CGFloat = 20) -> some View { modifier(GlassSurface(radius: radius)) }

    /// A frosted card on the panel: white at 55 %, a white edge, 14 pt corners.
    /// `clip` cuts the content to the corners, for rows whose highlight reaches the edge.
    func card(_ radius: CGFloat = 14, clip: Bool = false) -> some View {
        modifier(CardFill(radius: radius, clip: clip))
    }

}

private struct CardFill: ViewModifier {
    @Environment(\.theme) var t
    let radius: CGFloat
    let clip: Bool
    func body(content: Content) -> some View {
        let shape = RoundedRectangle(cornerRadius: radius, style: .continuous)
        Group { if clip { content.clipShape(shape) } else { content } }
            .background(shape.fill(t.fill))
            .overlay(shape.strokeBorder(t.border, lineWidth: 1))
    }
}

// MARK: - Buttons

/// A round icon button: plain with a hover fill, or the blue primary with a soft glow.
struct RoundButtonStyle: ButtonStyle {
    var size: CGFloat = 32
    var primary = false

    func makeBody(configuration: Configuration) -> some View {
        Face(configuration: configuration, style: self)
    }

    struct Face: View {
        let configuration: Configuration
        let style: RoundButtonStyle
        @Environment(\.theme) var t
        @Environment(\.isEnabled) var enabled
        @State var hover = false

        var body: some View {
            let pressed = configuration.isPressed && enabled
            let on = hover || pressed
            configuration.label
                .foregroundStyle(style.primary ? t.onAccent : t.text)
                .frame(width: style.size, height: style.size)
                .background {
                    if style.primary {
                        Circle().fill(t.accentFill).brightness(on ? -0.06 : 0)
                            .overlay(Circle().strokeBorder(LinearGradient(colors: [.white.opacity(0.6), .clear],
                                startPoint: .top, endPoint: .center), lineWidth: 1))
                    } else {
                        Circle().fill(on ? t.fill2 : .clear)
                    }
                }
                .shadow(color: style.primary && enabled ? t.accent.opacity(on ? 0.45 : 0.35) : .clear,
                        radius: style.size > 50 ? 15 : 8, y: style.size > 50 ? 12 : 4)
                .scaleEffect(pressed ? 0.94 : 1)
                .opacity(enabled ? 1 : 0.35)
                .contentShape(Circle())
                .onHover { hover = $0 && enabled }
                .animation(.easeOut(duration: 0.12), value: hover)
        }
    }
}

/// A text button in a capsule: blue for the main action, a quiet fill otherwise.
struct CapsuleButtonStyle: ButtonStyle {
    var primary = false

    func makeBody(configuration: Configuration) -> some View {
        Face(configuration: configuration, primary: primary)
    }

    struct Face: View {
        let configuration: Configuration
        let primary: Bool
        @Environment(\.theme) var t
        @State var hover = false

        var body: some View {
            let on = hover || configuration.isPressed
            configuration.label
                .font(.system(size: 12, weight: .semibold))
                .foregroundStyle(primary ? t.onAccent : t.text)
                .padding(.horizontal, 12).padding(.vertical, 5)
                .background {
                    if primary { Capsule().fill(t.accentFill).brightness(on ? -0.06 : 0) }
                    else { Capsule().fill(on ? t.fill2 : t.fill) }
                }
                .shadow(color: primary ? t.accent.opacity(0.3) : .clear, radius: 6, y: 3)
                .contentShape(Capsule())
                .onHover { hover = $0 }
        }
    }
}

/// The on/off switch, drawn by hand: a native switch greys out in a panel that is never key.
/// 36 × 20, the brand gradient when on, a white knob with a soft blue shadow. Used by the
/// panel and the main window, which pass their own off colour; `edge` adds the hairline when on.
struct GlassSwitch: View {
    let isOn: Bool
    let off: Color
    var edge = true
    var enabled = true
    let toggle: () -> Void

    var body: some View {
        Button(action: toggle) {
            Capsule().fill(isOn ? AnyShapeStyle(Theme.brandFill) : AnyShapeStyle(off))
                .overlay(Capsule().strokeBorder(isOn && edge ? .white.opacity(0.35) : .clear, lineWidth: 0.5))
                .frame(width: 36, height: 20)
                .overlay(alignment: isOn ? .trailing : .leading) {
                    Circle().fill(.white).frame(width: 16, height: 16)
                        .shadow(color: Theme.hex(Brand.shadow, 0.3), radius: 1.5, y: 1)
                        .padding(2)
                }
                .animation(.easeOut(duration: 0.16), value: isOn)
                .contentShape(Capsule())
        }
        .buttonStyle(.plain)
        .disabled(!enabled)
        .opacity(enabled ? 1 : 0.4)
        .accessibilityAddTraits(isOn ? .isSelected : [])
    }
}

/// A white chip with a hairline edge: the "−5s" and "+5s" buttons, and round icon buttons
/// when `circle` is set.
struct ChipButtonStyle: ButtonStyle {
    var height: CGFloat = 34
    var circle = false

    func makeBody(configuration: Configuration) -> some View {
        Face(configuration: configuration, style: self)
    }

    struct Face: View {
        let configuration: Configuration
        let style: ChipButtonStyle
        @Environment(\.theme) var t
        @Environment(\.isEnabled) var enabled
        @State var hover = false

        var body: some View {
            let pressed = configuration.isPressed && enabled
            configuration.label
                .font(.system(size: 12, weight: .medium, design: .monospaced))
                .foregroundStyle(t.text)
                .padding(.horizontal, style.circle ? 0 : 12)
                .frame(width: style.circle ? style.height : nil, height: style.height)
                .background(Capsule().fill(t.control).brightness(hover || pressed ? -0.04 : 0))
                .overlay(Capsule().strokeBorder(t.controlEdge, lineWidth: 1))
                .scaleEffect(pressed ? 0.95 : 1)
                .opacity(enabled ? 1 : 0.4)
                .contentShape(Capsule())
                .onHover { hover = $0 && enabled }
        }
    }
}

/// A 30 pt rounded-square icon button for the panel header (style, close).
struct SquareButton: View {
    @Environment(\.theme) var t
    let icon: String
    var size: CGFloat = 11
    let action: () -> Void
    @State var hover = false

    var body: some View {
        Button(action: action) {
            Icon(name: icon, size: size, weight: .semibold)
                .foregroundStyle(hover ? t.text : t.muted)
                .frame(width: 30, height: 30)
                .background(RoundedRectangle(cornerRadius: 8, style: .continuous).fill(t.selected).brightness(hover ? -0.03 : 0))
                .contentShape(Rectangle())
        }
        .buttonStyle(.plain)
        .onHover { hover = $0 }
    }
}

// MARK: - Bits

/// A small upper-case pill, like "EN".
struct Badge: View {
    @Environment(\.theme) var t
    let text: String
    var body: some View {
        Text(text.uppercased())
            .font(.system(size: 10, weight: .medium)).tracking(0.3)
            .foregroundStyle(t.muted)
            .padding(.horizontal, 7).padding(.vertical, 2)
            .background(Capsule().fill(t.control))
            .overlay(Capsule().strokeBorder(t.controlEdge, lineWidth: 1))
            .fixedSize()
    }
}

/// A pill: white with a hairline edge, or filled (the "New" tag).
struct Pill: View {
    @Environment(\.theme) var t
    let text: String
    var fill: Color? = nil
    var ink: Color? = nil
    var mono = false
    var body: some View {
        Text(text)
            .font(.system(size: 11, weight: fill == nil ? .regular : .semibold, design: mono ? .monospaced : .default))
            .foregroundStyle(ink ?? t.muted)
            .padding(.horizontal, 9).padding(.vertical, 4)
            .background(Capsule().fill(fill ?? t.control))
            .overlay(Capsule().strokeBorder(fill == nil ? t.controlEdge : .clear, lineWidth: 1))
            .fixedSize()
    }
}

/// A key cap for the hotkey hints.
struct Kbd: View {
    @Environment(\.theme) var t
    let keys: String
    var body: some View {
        Text(keys).font(.system(size: 11, design: .monospaced)).foregroundStyle(t.text)
            .lineLimit(1).fixedSize()
            .padding(.horizontal, 7).padding(.vertical, 3)
            .background(RoundedRectangle(cornerRadius: 6, style: .continuous).fill(t.control))
            .overlay(RoundedRectangle(cornerRadius: 6, style: .continuous).strokeBorder(t.controlEdge, lineWidth: 1))
    }
}

/// Upper-case section label, like "SESSIONS" or "VOICE", in the caller's label colour.
struct SectionLabel: View {
    let text: String
    let color: Color
    var body: some View {
        Text(text.uppercased()).font(.system(size: 11, weight: .medium)).tracking(0.66)
            .foregroundStyle(color)
    }
}

/// An SF Symbol at a fixed point size.
struct Icon: View {
    let name: String
    var size: CGFloat = 14
    var weight: Font.Weight = .semibold
    var body: some View {
        Image(systemName: name).font(.system(size: size, weight: weight)).accessibilityHidden(true)
    }
}

/// Lets the panel be dragged by this area (the panel has no system title bar).
struct WindowDragArea: NSViewRepresentable {
    final class DragView: NSView {
        override func mouseDown(with event: NSEvent) { window?.performDrag(with: event) }
    }
    func makeNSView(context: Context) -> NSView { DragView() }
    func updateNSView(_ nsView: NSView, context: Context) {}
}

/// Volume as a slider that snaps to the 10 % steps tokenvoiced accepts (10 to 100):
/// a 6 pt track, the heard-blue fill, a white knob and the value in mono. Used by the panel
/// and the main window, which pass their own track and text colours.
struct StepSlider: View {
    let value: Int
    let track: Color
    let ink: Color
    let commit: (Int) -> Void
    @State var dragging: Int?

    var body: some View {
        let shown = dragging ?? value
        HStack(spacing: 10) {
            GeometryReader { g in
                let w = g.size.width - 18
                let x = 9 + w * CGFloat(shown) / 100
                ZStack(alignment: .leading) {
                    Capsule().fill(track).frame(height: 6)
                    Capsule().fill(LinearGradient(colors: [Theme.hex(Brand.blueLight), Theme.hex(Brand.blue)],
                                                  startPoint: .leading, endPoint: .trailing))
                        .frame(width: max(6, x), height: 6)
                    Circle().fill(.white)
                        .shadow(color: Theme.hex(Brand.shadow, 0.3), radius: 2, y: 1)
                        .overlay(Circle().strokeBorder(.black.opacity(0.08), lineWidth: 0.5))
                        .frame(width: 18, height: 18)
                        .offset(x: x - 9)
                }
                .frame(maxHeight: .infinity)
                .contentShape(Rectangle())
                .gesture(DragGesture(minimumDistance: 0)
                    .onChanged { dragging = step(at: $0.location.x, width: w) }
                    .onEnded {
                        let v = step(at: $0.location.x, width: w)
                        guard v != value else { dragging = nil; return }
                        commit(v)
                        // Hold the knob where it was dropped until the next poll brings the value back.
                        DispatchQueue.main.asyncAfter(deadline: .now() + 0.7) { dragging = nil }
                    })
            }
            .frame(height: 20)
            Text("\(shown)%").font(.system(size: 12, design: .monospaced)).foregroundStyle(ink)
                .frame(width: 38, alignment: .trailing)
        }
    }

    /// The nearest step under the pointer.
    func step(at x: CGFloat, width w: CGFloat) -> Int {
        SpeakState.nearestVolume(percent: Double((x - 9) / max(w, 1)) * 100)
    }
}
