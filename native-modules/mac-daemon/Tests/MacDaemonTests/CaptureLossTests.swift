import Foundation
import Testing

@testable import MacDaemon

private func at(_ seconds: TimeInterval) -> Date { Date(timeIntervalSince1970: seconds) }

private let frame = CapturedFrame(
    pixels: [UInt8](repeating: 0x80, count: 64 * 64 * 4), width: 64, height: 64, captured: at(0))

private final class Blocking: MacDaemon.Scanner {
    private(set) var resets = 0

    func scan(_ frame: CapturedFrame) -> ScanVerdict {
        ScanVerdict(action: .block, rawAction: .block, score: 0.9, source: .image)
    }

    func reset() { resets += 1 }
}

@Test func aCacheWhoseStreamStoppedServesNoFrame() {
    var cache = FrameCache()
    cache.receive(frame, status: .complete)

    cache.invalidate()

    #expect(cache.lastComplete == nil)
}

@Test func aFrameCopiedWhileTheStreamStoppedIsNotPutBack() {
    var cache = FrameCache()
    cache.invalidate()

    cache.receive(frame, status: .complete)

    #expect(cache.lastComplete == nil)
}

@Test func aNewStreamFillsTheCacheAgain() {
    var cache = FrameCache()
    cache.invalidate()

    cache.reopen()
    cache.receive(frame, status: .complete)

    #expect(cache.lastComplete == frame)
}

@Test func losingTheFrameResetsTheImagePathOnce() {
    let capture = FakeScreenCapture(frame: frame)
    let image = Blocking()
    let scanLoop = ScanLoop(capture: capture, imageScanner: image, textScanner: nil)
    scanLoop.tick(now: at(10))

    capture.set(.empty(captured: at(11)))
    scanLoop.tick(now: at(11))
    scanLoop.tick(now: at(12))

    #expect(image.resets == 1)
    #expect(scanLoop.lastVerdict == nil)
}

@Test func aStoppedStreamIsSaidToBeSo() {
    var health = CaptureHealth(retryAfter: 5)
    #expect(health.failure == nil)

    health.stopped("display removed", recoverable: true, now: at(100))

    #expect(health.failure == "display removed")
}

@Test func aRecoverableStopIsRetriedAfterAPauseAndAgainUntilItWorks() {
    var health = CaptureHealth(retryAfter: 5)
    health.stopped("lost", recoverable: true, now: at(100))

    let early = health.claimRetry(now: at(104))
    let first = health.claimRetry(now: at(105))
    let straightAway = health.claimRetry(now: at(106))
    let second = health.claimRetry(now: at(110))
    health.started()
    let afterwards = health.claimRetry(now: at(200))

    #expect([early, first, straightAway, second, afterwards] == [false, true, false, true, false])
    #expect(health.failure == nil)
}

@Test func aStopTheUserAskedForIsNotUndone() {
    var health = CaptureHealth(retryAfter: 5)

    health.stopped("stopped by the user", recoverable: false, now: at(100))

    let retried = health.claimRetry(now: at(1000))
    #expect(!retried)
}

@Test func aStartThatFindsNoDisplaySaysSoAndIsRetried() async throws {
    let capture = SCShareableContentCapture(excludingBundleIdentifier: nil)

    try await capture.start(finding: { nil })

    #expect(capture.failure == "no display")
    #expect(capture.currentFrame().isEmpty)
}
