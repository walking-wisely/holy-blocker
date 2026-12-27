// Screen activity to measure builds against. The same time since start shows the same pixels.
//
//   motion-window.swift [seconds]                  a small window with a moving bar
//   motion-window.swift feed [seconds]             a scrolling feed over the screen; Escape closes it
//   motion-window.swift snapshot <elapsed> <png>   one frame of the feed, and its pictures' boxes
import AppKit

final class Bar: NSView {
    var x: CGFloat = 0
    override func draw(_ dirtyRect: NSRect) {
        NSColor.white.setFill()
        bounds.fill()
        NSColor.black.setFill()
        NSRect(x: x, y: 0, width: 40, height: bounds.height).fill()
    }
}

/// SplitMix64, since the system generator cannot be seeded.
struct Seeded: RandomNumberGenerator {
    var state: UInt64
    mutating func next() -> UInt64 {
        state &+= 0x9E37_79B9_7F4A_7C15
        var z = state
        z = (z ^ (z >> 30)) &* 0xBF58_476D_1CE4_E5B9
        z = (z ^ (z >> 27)) &* 0x94D0_49BB_1331_11EB
        return z ^ (z >> 31)
    }
}

let seed: UInt64 = 0x5EED
let margin: CGFloat = 16
let gutter: CGFloat = 12
let pointsPerSecond: CGFloat = 90
let page = CGColor(srgbRed: 0.93, green: 0.94, blue: 0.95, alpha: 1)
let space = CGColorSpace(name: CGColorSpace.sRGB)!

func bitmap(_ width: Int, _ height: Int) -> CGContext {
    CGContext(
        data: nil, width: width, height: height, bitsPerComponent: 8, bytesPerRow: 0, space: space,
        bitmapInfo: CGImageAlphaInfo.premultipliedLast.rawValue)!
}

/// Colour noise, one value per screen pixel, which gives drawn shapes the grain of a photograph.
let grain: CGImage = {
    var random = Seeded(state: seed)
    let side = 512
    let context = bitmap(side, side)
    let bytes = context.data!.bindMemory(to: UInt8.self, capacity: context.bytesPerRow * side)
    for y in 0..<side {
        for x in 0..<side {
            let word = random.next()
            let at = y * context.bytesPerRow + x * 4
            for channel in 0..<3 {
                bytes[at + channel] = UInt8(truncatingIfNeeded: word >> (channel * 8))
            }
            bytes[at + 3] = 255
        }
    }
    return context.makeImage()!
}()

struct Post {
    let image: CGImage
    let height: CGFloat
    /// In points from the post's top left.
    let pictures: [CGRect]
}

func colour(_ random: inout Seeded) -> CGColor {
    CGColor(
        srgbRed: .random(in: 0.05...0.9, using: &random),
        green: .random(in: 0.05...0.9, using: &random),
        blue: .random(in: 0.05...0.9, using: &random), alpha: 1)
}

func picture(_ rect: CGRect, in context: CGContext, scale: CGFloat, _ random: inout Seeded) {
    context.saveGState()
    context.clip(to: rect)
    let gradient = CGGradient(
        colorsSpace: space, colors: [colour(&random), colour(&random)] as CFArray, locations: nil)!
    context.drawLinearGradient(
        gradient, start: rect.origin, end: CGPoint(x: rect.maxX, y: rect.maxY), options: [])
    for _ in 0..<Int.random(in: 6...14, using: &random) {
        context.setFillColor(colour(&random))
        let width = rect.width * .random(in: 0.08...0.6, using: &random)
        let height = rect.height * .random(in: 0.08...0.6, using: &random)
        context.fillEllipse(
            in: CGRect(
                x: rect.minX + .random(in: -0.1...0.9, using: &random) * rect.width,
                y: rect.minY + .random(in: -0.1...0.9, using: &random) * rect.height,
                width: width, height: height))
    }
    context.setAlpha(0.25)
    let tile = CGFloat(grain.width) / scale
    let shift = CGFloat.random(in: 0..<tile, using: &random).rounded(.down)
    context.draw(
        grain, in: CGRect(x: rect.minX - shift, y: rect.minY - shift, width: tile, height: tile),
        byTiling: true)
    context.restoreGState()
}

func words(_ count: Int, _ random: inout Seeded) -> String {
    let syllables = ["ka", "lo", "mi", "ren", "ta", "su", "vel", "no", "ar", "pi", "den", "or"]
    return (0..<count).map { _ in
        (0..<Int.random(in: 1...3, using: &random))
            .map { _ in syllables.randomElement(using: &random)! }.joined()
    }.joined(separator: " ")
}

func post(column: Int, index: Int, width: CGFloat, scale: CGFloat) -> Post {
    var random = Seeded(state: seed &+ UInt64(column) << 32 &+ UInt64(index) &* 0x1_0001)
    let inner = width - 2 * gutter
    let lines = Int.random(in: 1...5, using: &random)
    let textHeight = CGFloat(lines) * 19
    var sizes: [(x: CGFloat, width: CGFloat)] = []
    var mediaHeight: CGFloat = 0
    let kind = Int.random(in: 0..<10, using: &random)
    let count = kind < 2 ? 0 : kind < 6 ? 1 : kind < 8 ? 2 : Int.random(in: 3...5, using: &random)
    if count > 0 {
        let each = ((inner - CGFloat(count - 1) * 8) / CGFloat(count)).rounded(.down)
        sizes = (0..<count).map { (x: gutter + CGFloat($0) * (each + 8), width: each) }
        mediaHeight =
            (count == 1
            ? CGFloat.random(in: 180...420, using: &random)
            : count == 2
                ? CGFloat.random(in: 140...260, using: &random)
                : CGFloat.random(in: 64...120, using: &random)).rounded()
    }
    let textTop = gutter + 40 + 8
    let mediaTop = textTop + textHeight + 8
    let footerTop = mediaTop + (count > 0 ? mediaHeight + 8 : 0)
    let height = footerTop + 16 + gutter

    let context = bitmap(Int(width * scale), Int(height * scale))
    context.translateBy(x: 0, y: height * scale)
    context.scaleBy(x: scale, y: -scale)
    context.setFillColor(.white)
    context.fill(CGRect(x: 0, y: 0, width: width, height: height))
    NSGraphicsContext.current = NSGraphicsContext(cgContext: context, flipped: true)
    func text(_ string: String, in rect: CGRect, size: CGFloat, _ colour: NSColor) {
        (string as NSString).draw(
            with: rect, options: [.usesLineFragmentOrigin, .truncatesLastVisibleLine],
            attributes: [.font: NSFont.systemFont(ofSize: size), .foregroundColor: colour])
    }

    var pictures = [CGRect(x: gutter, y: gutter, width: 40, height: 40)]
    text(
        words(2, &random), in: CGRect(x: gutter + 50, y: gutter + 2, width: inner - 50, height: 18),
        size: 14, .black)
    text(
        words(3, &random), in: CGRect(x: gutter + 50, y: gutter + 21, width: inner - 50, height: 16),
        size: 12, .gray)
    text(
        words(lines * 12, &random),
        in: CGRect(x: gutter, y: textTop, width: inner, height: textHeight), size: 14, .black)
    pictures += sizes.map { CGRect(x: $0.x, y: mediaTop, width: $0.width, height: mediaHeight) }
    for rect in pictures { picture(rect, in: context, scale: scale, &random) }
    text(
        words(6, &random), in: CGRect(x: gutter, y: footerTop, width: inner, height: 16), size: 12,
        .gray)
    NSGraphicsContext.current = nil
    return Post(image: context.makeImage()!, height: height, pictures: pictures)
}

/// Columns of posts laid out as far down as has been asked for.
final class Feed {
    struct Placed {
        let id: Int
        let x: CGFloat
        let top: CGFloat
        let width: CGFloat
        let post: Post
    }

    let size: CGSize
    let scale: CGFloat
    private var shown: [Placed] = []
    private var bottoms: [CGFloat]
    private var counts: [Int]
    private let columnWidth: CGFloat

    init(size: CGSize, scale: CGFloat) {
        self.size = size
        self.scale = scale
        let columns = max(1, Int(size.width / 420))
        columnWidth = ((size.width - 2 * margin - CGFloat(columns - 1) * gutter) / CGFloat(columns))
            .rounded(.down)
        bottoms = Array(repeating: gutter, count: columns)
        counts = Array(repeating: 0, count: columns)
    }

    /// The posts in view at `offset`, which must not go back between calls.
    func posts(at offset: CGFloat) -> [Placed] {
        for column in bottoms.indices {
            while bottoms[column] < offset + size.height {
                let made = post(
                    column: column, index: counts[column], width: columnWidth, scale: scale)
                if bottoms[column] + made.height > offset {
                    shown.append(
                        Placed(
                            id: counts[column] * bottoms.count + column,
                            x: margin + CGFloat(column) * (columnWidth + gutter),
                            top: bottoms[column], width: columnWidth, post: made))
                }
                bottoms[column] += made.height + gutter
                counts[column] += 1
            }
        }
        shown.removeAll { $0.top + $0.post.height <= offset }
        return shown
    }

    func offset(after elapsed: Double) -> CGFloat {
        (CGFloat(elapsed) * pointsPerSecond * scale).rounded(.down) / scale
    }
}

func snapshot(elapsed: Double, to path: String, size: CGSize, scale: CGFloat) throws {
    let feed = Feed(size: size, scale: scale)
    let offset = feed.offset(after: elapsed)
    let context = bitmap(Int(size.width * scale), Int(size.height * scale))
    context.scaleBy(x: scale, y: scale)
    context.setFillColor(page)
    context.fill(CGRect(origin: .zero, size: size))
    for placed in feed.posts(at: offset) {
        let top = placed.top - offset
        context.draw(
            placed.post.image,
            in: CGRect(
                x: placed.x, y: size.height - top - placed.post.height, width: placed.width,
                height: placed.post.height))
        for rect in placed.post.pictures {
            let onScreen = rect.offsetBy(dx: placed.x, dy: top)
            if CGRect(origin: .zero, size: size).contains(onScreen) {
                print(
                    [onScreen.minX, onScreen.minY, onScreen.width, onScreen.height]
                        .map { String(Int($0 * scale)) }.joined(separator: " "))
            }
        }
    }
    let png = NSBitmapImageRep(cgImage: context.makeImage()!).representation(
        using: .png, properties: [:])!
    try png.write(to: URL(fileURLWithPath: path))
}

/// A borderless window takes no keys unless it says it can.
final class KeyWindow: NSWindow {
    override var canBecomeKey: Bool { true }
}

var arguments = Array(CommandLine.arguments.dropFirst())
let mode = ["feed", "snapshot"].contains(arguments.first ?? "") ? arguments.removeFirst() : "bar"
let app = NSApplication.shared
app.setActivationPolicy(.accessory)
let screen = NSScreen.screens[0]

if mode == "snapshot" {
    guard arguments.count == 2, let elapsed = Double(arguments[0]) else {
        fputs("usage: motion-window.swift snapshot <elapsed seconds> <png>\n", stderr)
        exit(2)
    }
    try snapshot(
        elapsed: elapsed, to: arguments[1], size: screen.visibleFrame.size,
        scale: screen.backingScaleFactor)
    exit(0)
}

let seconds = Double(arguments.first ?? "") ?? 70
let window: NSWindow
if mode == "feed" {
    window = KeyWindow(
        contentRect: screen.visibleFrame, styleMask: [.borderless], backing: .buffered,
        defer: false)
    let view = NSView(frame: NSRect(origin: .zero, size: screen.visibleFrame.size))
    view.wantsLayer = true
    window.contentView = view
    view.layer!.backgroundColor = page
    let feed = Feed(size: view.bounds.size, scale: screen.backingScaleFactor)
    var layers: [Int: CALayer] = [:]
    var start: CFTimeInterval?
    func show(_ elapsed: Double) {
        let offset = feed.offset(after: elapsed)
        CATransaction.begin()
        CATransaction.setDisableActions(true)
        var gone = layers
        for placed in feed.posts(at: offset) {
            let layer =
                gone.removeValue(forKey: placed.id)
                ?? {
                    let layer = CALayer()
                    layer.contents = placed.post.image
                    view.layer!.addSublayer(layer)
                    layers[placed.id] = layer
                    return layer
                }()
            layer.frame = CGRect(
                x: placed.x,
                y: view.bounds.height - (placed.top - offset) - placed.post.height,
                width: placed.width, height: placed.post.height)
        }
        for (id, layer) in gone {
            layer.removeFromSuperlayer()
            layers[id] = nil
        }
        CATransaction.commit()
    }
    show(0)
    Timer.scheduledTimer(withTimeInterval: 1.0 / 60, repeats: true) { _ in
        let now = CACurrentMediaTime()
        start = start ?? now
        show(now - start!)
    }
    NSEvent.addLocalMonitorForEvents(matching: .keyDown) { event in
        if event.keyCode == 53 { exit(0) }
        return event
    }
    window.level = .floating
    window.makeKeyAndOrderFront(nil)
    app.activate(ignoringOtherApps: true)
} else {
    window = NSWindow(
        contentRect: NSRect(x: 100, y: 100, width: 400, height: 240), styleMask: [.titled],
        backing: .buffered, defer: false)
    window.level = .floating
    let bar = Bar(frame: window.contentLayoutRect)
    window.contentView = bar
    window.orderFrontRegardless()
    Timer.scheduledTimer(withTimeInterval: 1.0 / 60, repeats: true) { _ in
        bar.x = (bar.x + 4).truncatingRemainder(dividingBy: bar.bounds.width)
        bar.needsDisplay = true
    }
}
Timer.scheduledTimer(withTimeInterval: seconds, repeats: false) { _ in exit(0) }
app.run()
