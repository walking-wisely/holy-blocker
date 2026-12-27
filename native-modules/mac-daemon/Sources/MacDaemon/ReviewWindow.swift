#if HOLY_BLOCKER_DEV_BUILD
import AppKit
import ImageSandboxFFI

public enum ReviewGeometry {
    /// Where the frame and the box go in a view, the frame fitted and centred. Frame coordinates
    /// start at the top left, AppKit's at the bottom left.
    public static func place(box: FrameBox, frame: (Int, Int), view: CGSize)
        -> (image: CGRect, box: CGRect)
    {
        let scale = min(view.width / CGFloat(frame.0), view.height / CGFloat(frame.1))
        let size = CGSize(width: CGFloat(frame.0) * scale, height: CGFloat(frame.1) * scale)
        let image = CGRect(
            x: (view.width - size.width) / 2, y: (view.height - size.height) / 2,
            width: size.width, height: size.height)
        let placed = CGRect(
            x: image.minX + CGFloat(box.x) * scale,
            y: image.maxY - CGFloat(box.y + box.height) * scale,
            width: CGFloat(box.width) * scale, height: CGFloat(box.height) * scale)
        return (image, placed)
    }
}

/// Shows a kept block. The frame lives only as long as the window.
@MainActor
public final class ReviewWindow: NSObject, NSWindowDelegate {
    /// Nothing on screen is scanned while the window is open.
    public static let openLimit: TimeInterval = 60

    private var window: NSWindow?
    private var openedAt = Date.distantPast
    private var wasVisible = false
    private let present: (NSWindow) -> Void
    private let now: () -> Date
    private let onClose: () -> Void

    public convenience init(onClose: @escaping () -> Void) {
        self.init(
            present: {
                NSApplication.shared.activate()
                $0.makeKeyAndOrderFront(nil)
            }, now: Date.init, onClose: onClose)
    }

    init(
        present: @escaping (NSWindow) -> Void, now: @escaping () -> Date,
        onClose: @escaping () -> Void
    ) {
        self.present = present
        self.now = now
        self.onClose = onClose
    }

    public var isOpen: Bool { window != nil }

    public static func makeWindow() -> NSWindow {
        let window = NSWindow(
            contentRect: NSRect(x: 0, y: 0, width: 1000, height: 700),
            styleMask: [.titled, .closable, .resizable], backing: .buffered, defer: true)
        window.title = "Holy Blocker: last block"
        window.isReleasedWhenClosed = false
        // ScreenCaptureKit on macOS 15 and later is reported to ignore this, so a screenshot or a
        // recorder can save the window, and the daemon stops scanning while it is open.
        window.sharingType = .none
        // AppKit saves a restorable window's picture to disk.
        window.isRestorable = false
        return window
    }

    /// An open window is brought forward as it is: closing it would discard the block.
    public func show(_ block: LastBlock) {
        if let window {
            present(window)
            return
        }
        let window = Self.makeWindow()
        window.contentView = ReviewView(block: block)
        window.delegate = self
        window.center()
        window.level = .floating
        self.window = window
        openedAt = now()
        wasVisible = false
        present(window)
    }

    public func close() {
        window?.close()
    }

    /// Closes a window that has been open for too long.
    public func tick() {
        if now().timeIntervalSince(openedAt) >= Self.openLimit { close() }
    }

    public func windowDidResignKey(_ notification: Notification) {
        close()
    }

    public func windowDidChangeOcclusionState(_ notification: Notification) {
        guard let window else { return }
        occlusionChanged(visible: window.occlusionState.contains(.visible))
    }

    /// A new window can report itself hidden before it is first drawn.
    func occlusionChanged(visible: Bool) {
        if visible {
            wasVisible = true
        } else if wasVisible {
            close()
        }
    }

    public func windowWillClose(_ notification: Notification) {
        window?.delegate = nil
        window?.contentView = nil
        window = nil
        onClose()
    }
}

private final class ReviewView: NSView {
    private let block: LastBlock
    private let image: CGImage?

    init(block: LastBlock) {
        self.block = block
        let frame = block.frame
        let info = CGImageAlphaInfo.noneSkipFirst.rawValue | CGBitmapInfo.byteOrder32Little.rawValue
        image = CGDataProvider(data: Data(frame.pixels) as CFData).flatMap {
            CGImage(
                width: frame.width, height: frame.height, bitsPerComponent: 8, bitsPerPixel: 32,
                bytesPerRow: frame.bytesPerRow, space: CGColorSpaceCreateDeviceRGB(),
                bitmapInfo: CGBitmapInfo(rawValue: info), provider: $0, decode: nil,
                shouldInterpolate: true, intent: .defaultIntent)
        }
        super.init(frame: .zero)
    }

    @available(*, unavailable)
    required init?(coder: NSCoder) { fatalError("not loaded from a nib") }

    override func draw(_ dirtyRect: NSRect) {
        guard let image, let context = NSGraphicsContext.current?.cgContext else { return }
        let placed = ReviewGeometry.place(
            box: block.box, frame: (block.frame.width, block.frame.height), view: bounds.size)
        context.draw(image, in: placed.image)
        context.setStrokeColor(NSColor.systemRed.cgColor)
        context.stroke(placed.box, width: 3)
        let names = ["neutral", "low", "medium", "high"]
        let scores = zip(names, block.levels)
            .map { "\($0) \(String(format: "%.3f", $1))" }.joined(separator: "   ")
        (scores as NSString).draw(
            at: NSPoint(x: 8, y: 8),
            withAttributes: [
                .font: NSFont.monospacedSystemFont(ofSize: 14, weight: .medium),
                .foregroundColor: NSColor.white, .backgroundColor: NSColor.black,
            ])
    }
}
#endif
