#if HOLY_BLOCKER_DEV_BUILD
import AppKit
import Foundation
import ImageSandboxFFI
import Testing

@testable import MacDaemon

private func at(_ seconds: TimeInterval) -> Date { Date(timeIntervalSince1970: seconds) }

private func frame(_ byte: UInt8 = 0x80) -> CapturedFrame {
    CapturedFrame(
        pixels: [UInt8](repeating: byte, count: 8 * 8 * 4), width: 8, height: 8, captured: at(0))
}

private func stats(box: FrameBox?) -> FrameStats {
    FrameStats(
        blockedBox: box, drivingLevels: [0.01, 0.02, 0.07, 0.9], scans: 1, passes: 1,
        lastPasses: 1, lastReused: 0, lastPending: 0, unfinished: false, failures: 0, lastFailure: nil)
}

private let box = FrameBox(x: 1, y: 2, width: 3, height: 4)

private final class Lines: @unchecked Sendable {
    private(set) var all: [String] = []
    func add(_ line: String) { all.append(line) }
}

private func store(_ lines: Lines = Lines()) -> LastBlockStore {
    LastBlockStore { lines.add($0) }
}

@Test func onlyTheLatestBlockedFrameIsKept() {
    let kept = store()

    kept.observe(frame: frame(1), outcome: .block(score: 0.9), stats: stats(box: box))
    kept.observe(frame: frame(2), outcome: .block(score: 0.9), stats: stats(box: box))
    kept.observe(frame: frame(3), outcome: .allow(score: 0.1), stats: stats(box: nil))

    #expect(kept.current?.frame.pixels.first == 2)
    #expect(kept.current?.box == box)
    #expect(kept.current?.levels == [0.01, 0.02, 0.07, 0.9])
}

@Test func aWarnOrAnAllowKeepsNoFrame() {
    let kept = store()

    kept.observe(frame: frame(), outcome: .warn(score: 0.9), stats: stats(box: nil))
    kept.observe(frame: frame(), outcome: .allow(score: nil), stats: stats(box: nil))

    #expect(kept.current == nil)
}

@Test func discardingDropsTheFrame() {
    let kept = store()
    kept.observe(frame: frame(), outcome: .block(score: 0.9), stats: stats(box: box))

    kept.discard()

    #expect(kept.current == nil)
}

@Test func eachBlockIsRecordedOnceInNumbersOnly() {
    let lines = Lines()
    let kept = store(lines)

    kept.observe(frame: frame(), outcome: .block(score: 0.9), stats: stats(box: box))
    kept.observe(frame: frame(), outcome: .block(score: 0.9), stats: stats(box: box))
    kept.observe(frame: frame(), outcome: .allow(score: 0), stats: stats(box: nil))
    kept.observe(frame: frame(), outcome: .block(score: 0.9), stats: stats(box: box))

    #expect(lines.all.count == 2)
    #expect(
        lines.all.first
            == "1970-01-01T00:00:00Z frame 8x8 box 1 2 3 4 levels 0.010 0.020 0.070 0.900")
}

@Test func aResetOfTheScannerDiscardsTheKeptFrame() {
    let classifier = FakeImageClassifier(outcome: .block(score: 0.9))
    classifier.stats = stats(box: box)
    let kept = store()
    let scanner = ImageScanner(
        classifier: classifier, dispatcher: InlineClassificationDispatcher(), minimumInterval: 0)
    scanner.witness = kept
    _ = scanner.scan(frame())
    #expect(kept.current != nil)

    scanner.reset()

    #expect(kept.current == nil)
}

@Test func theBoxIsDrawnWhereTheCropWasInAShrunkFrame() {
    let drawn = ReviewGeometry.place(
        box: FrameBox(x: 100, y: 0, width: 200, height: 100), frame: (1000, 500),
        view: CGSize(width: 500, height: 450))

    #expect(drawn.image == CGRect(x: 0, y: 100, width: 500, height: 250))
    #expect(drawn.box == CGRect(x: 50, y: 300, width: 100, height: 50))
}

@Test func theReviewWindowIsKeptFromCaptureAndFromRestoration() async {
    await MainActor.run {
        let window = ReviewWindow.makeWindow()

        #expect(window.sharingType == .none)
        #expect(!window.isRestorable)
        #expect(!window.isReleasedWhenClosed)
    }
}

@MainActor
private final class Opened {
    var presented: [NSWindow] = []
    var closes = 0
    var now = at(0)

    lazy var review = ReviewWindow(
        present: { self.presented.append($0) }, now: { self.now }, onClose: { self.closes += 1 })

    func show() {
        review.show(LastBlock(frame: frame(), box: box, levels: [0.01, 0.02, 0.07, 0.9]))
    }
}

@MainActor @Test func aReviewWindowThatStopsBeingKeyCloses() {
    let opened = Opened()
    opened.show()
    #expect(opened.presented.first?.delegate === opened.review)

    opened.review.windowDidResignKey(Notification(name: NSWindow.didResignKeyNotification))

    #expect(!opened.review.isOpen)
    #expect(opened.closes == 1)
}

@MainActor @Test func aReviewWindowThatGoesOutOfSightCloses() {
    let opened = Opened()
    opened.show()

    opened.review.occlusionChanged(visible: false)
    #expect(opened.review.isOpen, "not yet seen")
    opened.review.occlusionChanged(visible: true)
    opened.review.occlusionChanged(visible: false)

    #expect(!opened.review.isOpen)
    #expect(opened.closes == 1)
}

@MainActor @Test func aReviewWindowDoesNotOutlastItsLimit() {
    let opened = Opened()
    opened.show()

    opened.now = at(59)
    opened.review.tick()
    #expect(opened.review.isOpen)
    opened.now = at(60)
    opened.review.tick()

    #expect(!opened.review.isOpen)
    #expect(opened.closes == 1)
}

@MainActor @Test func showingAgainBringsTheOpenWindowForward() {
    let opened = Opened()
    opened.show()

    opened.show()

    #expect(opened.presented.count == 2)
    #expect(opened.presented.first === opened.presented.last)
    #expect(opened.closes == 0)
}

private final class Clock: @unchecked Sendable {
    var now = at(0)
}

@Test func aKeptBlockIsDiscardedAfterTenMinutes() {
    let clock = Clock()
    let kept = LastBlockStore(now: { clock.now }) { _ in }
    kept.observe(frame: frame(), outcome: .block(score: 0.9), stats: stats(box: box))

    clock.now = at(599)
    kept.expire()
    #expect(kept.current != nil)
    clock.now = at(600)
    kept.expire()
    clock.now = at(0)

    #expect(kept.current == nil)
}

@Test func anExpiredBlockIsNotHandedOut() {
    let clock = Clock()
    let kept = LastBlockStore(now: { clock.now }) { _ in }
    kept.observe(frame: frame(), outcome: .block(score: 0.9), stats: stats(box: box))

    clock.now = at(600)

    #expect(kept.current == nil)
}

private func temporaryLog() throws -> URL {
    let directory = FileManager.default.temporaryDirectory
        .appendingPathComponent(UUID().uuidString)
    try FileManager.default.createDirectory(at: directory, withIntermediateDirectories: true)
    return directory.appendingPathComponent("blocks.log")
}

@Test func theBlockLogStartsEmpty() throws {
    let file = try temporaryLog()
    try "from the last trial\n".write(to: file, atomically: true, encoding: .utf8)

    let log = CappedLog(file: file, limit: 100)
    log.append("one")

    #expect(try String(contentsOf: file, encoding: .utf8) == "one\n")
}

@Test func theBlockLogStartsOverRatherThanPassItsLimit() throws {
    let file = try temporaryLog()
    let log = CappedLog(file: file, limit: 8)

    log.append("abc")
    log.append("def")
    #expect(try String(contentsOf: file, encoding: .utf8) == "abc\ndef\n")
    log.append("ghi")

    #expect(try String(contentsOf: file, encoding: .utf8) == "ghi\n")
}

@Test(arguments: ["com.apple.screensaver.didstart", "com.apple.screensaver.didstop"])
func aScreenSaverChangeIsPassedOn(_ name: String) {
    #expect(ScreenSaverWatch.names.map(\.rawValue).contains(name))
    let kept = store()
    kept.observe(frame: frame(), outcome: .block(score: 0.9), stats: stats(box: box))
    let watch = ScreenSaverWatch { kept.discard() }

    watch.screenSaverChanged(Notification(name: Notification.Name(name)))

    #expect(kept.current == nil)
}
#endif
