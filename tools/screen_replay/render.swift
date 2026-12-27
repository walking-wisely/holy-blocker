// Appended to the drawing code of motion-window.swift by run.py.
//
//   render <directory> <interval seconds> <frames>

// What ScreenCaptureKit delivers on a 14-inch MacBook Pro.
let pixelsWide = 3024
let pixelsHigh = 1964
let stride = 12160
let backingScale: CGFloat = 2

let parameters = Array(CommandLine.arguments.dropFirst())
let directory = URL(fileURLWithPath: parameters[0])
let interval = Double(parameters[1])!
let feed = Feed(
    size: CGSize(width: CGFloat(pixelsWide) / backingScale, height: CGFloat(pixelsHigh) / backingScale),
    scale: backingScale)
let screen = CGContext(
    data: nil, width: pixelsWide, height: pixelsHigh, bitsPerComponent: 8, bytesPerRow: stride,
    space: space,
    bitmapInfo: CGImageAlphaInfo.premultipliedFirst.rawValue | CGBitmapInfo.byteOrder32Little.rawValue)!
precondition(screen.bytesPerRow == stride)
memset(screen.data!, 0, stride * pixelsHigh)
screen.scaleBy(x: backingScale, y: backingScale)

for index in 0..<Int(parameters[2])! {
    let offset = feed.offset(after: Double(index) * interval)
    screen.setFillColor(page)
    screen.fill(CGRect(origin: .zero, size: feed.size))
    for placed in feed.posts(at: offset) {
        screen.draw(
            placed.post.image,
            in: CGRect(
                x: placed.x, y: feed.size.height - (placed.top - offset) - placed.post.height,
                width: placed.width, height: placed.post.height))
    }
    try Data(bytesNoCopy: screen.data!, count: stride * pixelsHigh, deallocator: .none)
        .write(to: directory.appendingPathComponent(String(format: "%05d.bgra", index)))
}
