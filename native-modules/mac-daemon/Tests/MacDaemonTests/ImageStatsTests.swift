import Foundation
import ImageSandboxFFI
import Testing

@testable import MacDaemon

private let frame = CapturedFrame(
    pixels: [UInt8](repeating: 0x80, count: 64 * 64 * 4), width: 64, height: 64,
    captured: Date(timeIntervalSince1970: 0))

private func scanner(_ classifier: FakeImageClassifier) -> ImageScanner {
    ImageScanner(
        classifier: classifier, dispatcher: InlineClassificationDispatcher(), minimumInterval: 0)
}

@Test func anAllowWithNoScoreIsToldApartFromAScoreOfZero() {
    let unscored = scanner(FakeImageClassifier(outcome: .allow(score: nil)))
    let scored = scanner(FakeImageClassifier(outcome: .allow(score: 0)))

    _ = unscored.scan(frame)
    _ = scored.scan(frame)

    #expect(!unscored.lastVerdictScored)
    #expect(scored.lastVerdictScored)
}

@Test func theClassifiersCountsReachTheCaller() {
    let classifier = FakeImageClassifier()
    classifier.stats = FrameStats(
        blockedBox: nil, drivingLevels: nil, scans: 1, passes: 4, lastPasses: 4, lastReused: 0, lastPending: 0, unfinished: false, failures: 3,
        lastFailure: "core ml: no")

    #expect(scanner(classifier).stats?.failures == 3)
}
