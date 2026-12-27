// A small window that redraws at 60 Hz for the given number of seconds, so that two builds can be
// measured against the same screen activity.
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

let seconds = Double(CommandLine.arguments.dropFirst().first ?? "") ?? 70
let app = NSApplication.shared
app.setActivationPolicy(.accessory)
let window = NSWindow(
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
Timer.scheduledTimer(withTimeInterval: seconds, repeats: false) { _ in exit(0) }
app.run()
