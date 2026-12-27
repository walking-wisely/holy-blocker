import Foundation
import ImageSandboxFFI
import Testing

@testable import MacDaemon

private func frame(_ second: TimeInterval = 0) -> CapturedFrame {
    CapturedFrame(
        pixels: [UInt8](repeating: 0x80, count: 64 * 64 * 4), width: 64, height: 64,
        captured: Date(timeIntervalSince1970: second))
}

private func stats(unfinished: Bool) -> FrameStats {
    FrameStats(
        blockedBox: nil, drivingLevels: nil, scans: 1, passes: 0, lastPasses: 0, lastReused: 0,
        lastPending: 0, unfinished: unfinished, failures: 0, lastFailure: nil)
}

private final class HeldDispatcher: ClassificationDispatching, @unchecked Sendable {
    private var pending: [@Sendable () -> Void] = []

    func dispatch(_ work: @escaping @Sendable () -> Void) { pending.append(work) }

    func runAll() {
        let work = pending
        pending = []
        work.forEach { $0() }
    }
}

private final class Rig {
    let classifier = FakeImageClassifier()
    let dispatcher = HeldDispatcher()
    var second: TimeInterval = 1000
    var app = "com.example.browser"
    private(set) lazy var scanner = ImageScanner(
        classifier: classifier, dispatcher: dispatcher, minimumInterval: 0.5,
        now: { Date(timeIntervalSince1970: self.second) }, foreground: { self.app })

    init(unfinished: Bool = false) {
        classifier.stats = stats(unfinished: unfinished)
    }

    var calls: Int { classifier.classifications.count }

    func scan(_ frame: CapturedFrame, after seconds: TimeInterval = 0.5) {
        second += seconds
        _ = scanner.scan(frame)
        dispatcher.runAll()
    }
}

@Test func aFrameAlreadySentIsNotSentAgainAndItsVerdictStands() {
    let rig = Rig()
    rig.classifier.outcome = .block(score: 0.9)
    rig.scan(frame())

    rig.scan(frame())

    #expect(rig.calls == 1)
    #expect(rig.scanner.scan(frame()).action == .block)
}

@Test func aNewFrameIsSentEvenWithTheSamePixels() {
    let rig = Rig()
    rig.scan(frame(1))

    rig.scan(frame(2))

    #expect(rig.calls == 2)
}

@Test func unfinishedWorkKeepsTheFrameGoingAtTheNormalCadence() {
    let rig = Rig(unfinished: true)
    rig.scan(frame())

    rig.scan(frame(), after: 0.1)
    #expect(rig.calls == 1)
    rig.scan(frame(), after: 0.4)
    #expect(rig.calls == 2)

    rig.classifier.stats = stats(unfinished: false)
    rig.scan(frame())
    rig.scan(frame())
    #expect(rig.calls == 3)
}

@Test func aClassifierWithNothingToReportIsAskedAgain() {
    let rig = Rig()
    rig.classifier.stats = nil
    rig.scan(frame())

    rig.scan(frame())

    #expect(rig.calls == 2)
}

@Test func anotherApplicationInFrontSendsTheFrameAgain() {
    let rig = Rig()
    rig.scan(frame())
    rig.app = "com.example.other"

    rig.scan(frame())
    rig.scan(frame())

    #expect(rig.calls == 2)
    #expect(rig.scanner.lastVerdictApplication == "com.example.other")
}

@Test func aStillFrameIsSentAgainAfterFiveSeconds() {
    let rig = Rig()
    rig.scan(frame())

    rig.scan(frame(), after: 4.5)
    #expect(rig.calls == 1)
    rig.scan(frame(), after: 0.5)
    #expect(rig.calls == 2)
}

@Test func aResetForgetsThatTheFrameWasSent() {
    let rig = Rig()
    rig.scan(frame())

    rig.scanner.reset()
    rig.scan(frame(), after: 0)

    #expect(rig.calls == 2)
}

@Test func aResetForgetsWhichApplicationWasInFront() {
    let rig = Rig()
    rig.scan(frame())

    rig.scanner.reset()

    #expect(rig.scanner.lastVerdictApplication == nil)
}

@Test func aFrameThatArrivedWhileAnotherWasInFlightIsNotMarkedAsSent() {
    let rig = Rig()
    _ = rig.scanner.scan(frame(1))
    rig.second += 0.5
    _ = rig.scanner.scan(frame(2))
    rig.dispatcher.runAll()

    rig.scan(frame(2))

    #expect(rig.calls == 2)
}

@Test func thePixelsAreLentToTheClassifierWithoutACopy() {
    let pixels = [UInt8](repeating: 0x80, count: 1 << 20)

    pixels.withUnsafeBytes { buffer in
        let lent = PixelHandover.lend(buffer) { data in data.withUnsafeBytes { $0.baseAddress } }
        #expect(lent == buffer.baseAddress)
    }
}

@Test func noPixelsAreLentAsEmptyData() {
    #expect(PixelHandover.lend(UnsafeRawBufferPointer(start: nil, count: 0)) { $0.count } == 0)
}
