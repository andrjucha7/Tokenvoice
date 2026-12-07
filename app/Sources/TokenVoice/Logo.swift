import AppKit

/// The logo: four petals around the centre, three in brand blue and the fourth in the
/// ink colour (black on light, white on dark). Drawn in code so no SVG tooling is needed.
/// Source of truth for the look: `assets/logo/mark.svg` (and its `-light` / `-dark`
/// variants), `assets/logo/app-icon.svg` and `assets/logo/menubar.svg`.
/// Coordinates follow the SVGs, y pointing down, on a 100×100 grid.
/// Also compiled by `scripts/icon/main.swift` to make AppIcon.icns, so keep it AppKit-only.
/// The brand colours as sRGB hex, shared by the panel, the windows and the icon.
enum Brand {
    static let blue: UInt32 = 0x1A89F8
    /// The top of the button gradient.
    static let blueTop: UInt32 = 0x4AA3FA
    static let blueLight: UInt32 = 0x6CB4FB
    static let blueDeep: UInt32 = 0x0F6CD0
    /// The soft blue shadow under knobs; each use sets its own alpha.
    static let shadow: UInt32 = 0x0A3264
}

enum Logo {
    static func hex(_ v: UInt32, _ alpha: CGFloat = 1) -> NSColor {
        NSColor(srgbRed: CGFloat((v >> 16) & 0xFF) / 255, green: CGFloat((v >> 8) & 0xFF) / 255,
                blue: CGFloat(v & 0xFF) / 255, alpha: alpha)
    }

    static let blue = hex(Brand.blue)
    static let tile = hex(0xFFFFFF)
    static let edge = hex(0x1F1A12, 0.08)

    /// The petals' outlines (SVG `M x y C … Z`, absolute points only), each turned by its
    /// angle about the centre. The last is the ink petal.
    static let leaf = "M50 50 C30 50 18 40 18 18 C40 18 50 30 50 50 Z"
    static let petals: [(path: String, angle: CGFloat)] = [
        (leaf, 0),
        (leaf, 90),
        ("M50 50 C37.85 50 28.65 46.31 23.3 38.47 C19.85 33.41 18 26.63 18 18 C40 18 50 30 50 50 Z", 180),
        ("M50 50 C39.4 50 31.04 47.2 25.54 41.28 C23.53 39.12 22.31 36.99 20.77 34.48 C19.14 31.82 18.96 29.19 18.81 27.91 "
         + "C18.61 26.24 19.43 23.35 21.45 21.58 C23.68 20.2 24.08 19.82 26.32 19.78 C27.46 19.76 28.47 19.72 28.47 19.72 "
         + "C28.47 19.72 31.67 19.91 33.56 20.68 C44.77 25.26 50 35.54 50 50 Z", 270),
    ]

    /// Builds a path from `M`, `C` and `Z` commands with absolute coordinates.
    static func path(_ d: String) -> NSBezierPath {
        let p = NSBezierPath()
        var cmd: Character = "M", nums: [CGFloat] = []
        func flush() {
            if cmd == "M", nums.count >= 2 { p.move(to: NSPoint(x: nums[0], y: nums[1])) }
            if cmd == "C" {
                var i = 0
                while i + 5 < nums.count {
                    p.curve(to: NSPoint(x: nums[i + 4], y: nums[i + 5]),
                            controlPoint1: NSPoint(x: nums[i], y: nums[i + 1]),
                            controlPoint2: NSPoint(x: nums[i + 2], y: nums[i + 3]))
                    i += 6
                }
            }
            if cmd == "Z" { p.close() }
            nums = []
        }
        for token in d.split(separator: " ") {
            if let c = token.first, c.isLetter { flush(); cmd = c; let rest = token.dropFirst(); if let n = Double(rest) { nums.append(n) } }
            else if let n = Double(token) { nums.append(n) }
        }
        flush()
        return p
    }

    /// The whole 100×100 grid.
    static let grid = NSRect(x: 0, y: 0, width: 100, height: 100)

    /// Maps the grid region `box` onto `rect`, flipping y so the grid coordinates apply.
    static func withGrid(_ box: NSRect, in rect: NSRect, _ draw: () -> Void) {
        NSGraphicsContext.saveGraphicsState()
        let t = NSAffineTransform()
        t.translateX(by: rect.minX, yBy: rect.maxY)
        t.scaleX(by: rect.width / box.width, yBy: -rect.height / box.height)
        t.translateX(by: -box.minX, yBy: -box.minY)
        t.concat()
        draw()
        NSGraphicsContext.restoreGraphicsState()
    }

    /// The four petals on the 100×100 grid, scaled to 88 % about the centre as in the SVG.
    /// `ink` strokes the fourth petal; `others` the first three. `width` is the stroke.
    static func drawPetals(others: NSColor, ink: NSColor, width: CGFloat = 6.5) {
        for (i, petal) in petals.enumerated() {
            let p = path(petal.path)
            var m = AffineTransform(translationByX: 50, byY: 50)
            m.scale(0.88)
            m.rotate(byDegrees: petal.angle)
            m.translate(x: -50, y: -50)
            p.transform(using: m)
            p.lineWidth = width * 0.88
            p.lineJoinStyle = .round
            (i == petals.count - 1 ? ink : others).setStroke()
            p.stroke()
        }
    }

    /// The mark alone, no tile: for light backgrounds the fourth petal is black, for dark white.
    static func drawMark(in rect: NSRect, dark: Bool = false) {
        withGrid(grid, in: rect) {
            drawPetals(others: blue, ink: dark ? .white : .black)
        }
    }

    /// The app icon: the light mark on a white tile with a fine edge. `rect` is the whole tile.
    static func drawAppIcon(in rect: NSRect) {
        withGrid(grid, in: rect) {
            tile.setFill()
            NSBezierPath(roundedRect: NSRect(x: 0, y: 0, width: 100, height: 100), xRadius: 22.5, yRadius: 22.5).fill()
            let hairline = NSBezierPath(roundedRect: NSRect(x: 0.6, y: 0.6, width: 98.8, height: 98.8),
                                        xRadius: 21.9, yRadius: 21.9)
            hairline.lineWidth = 1.2
            edge.setStroke()
            hairline.stroke()
            // The mark at 76 % of the tile, centred.
            let t = NSAffineTransform()
            t.translateX(by: 12, yBy: 12)
            t.scale(by: 0.76)
            t.concat()
            drawPetals(others: blue, ink: .black)
        }
    }

    /// Template image for the menu bar; macOS tints it for light and dark bars. All four
    /// petals in one colour, with a heavier stroke so it reads at 16 pt.
    /// `off`: the glyph dimmed with a slash through it, for when the voice is off.
    static func menuBarImage(off: Bool = false) -> NSImage {
        let image = NSImage(size: NSSize(width: 16, height: 16), flipped: false) { rect in
            withGrid(grid, in: rect) {
                let glyph = NSColor.black.withAlphaComponent(off ? 0.4 : 1)
                drawPetals(others: glyph, ink: glyph, width: 10)
                guard off else { return }
                NSColor.black.setStroke()
                let slash = NSBezierPath()
                slash.move(to: NSPoint(x: 12, y: 9)); slash.line(to: NSPoint(x: 90, y: 91))
                slash.lineWidth = 9.4
                slash.lineCapStyle = .round
                slash.stroke()
            }
            return true
        }
        image.isTemplate = true
        image.accessibilityDescription = off ? "TokenVoice, voice off" : "TokenVoice"
        return image
    }
    /// The two menu-bar images, built once: the label re-renders on every state poll.
    @MainActor static let menuBarOn = menuBarImage(), menuBarOff = menuBarImage(off: true)
}
