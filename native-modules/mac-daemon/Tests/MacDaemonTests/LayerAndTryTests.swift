import Foundation
import Testing

@testable import MacDaemon

private func frame(_ byte: UInt8 = 0x80) -> CapturedFrame {
    CapturedFrame(
        pixels: [UInt8](repeating: byte, count: 64 * 64 * 4), width: 64, height: 64,
        captured: Date())
}

private final class Fixed: MacDaemon.Scanner {
    let source: ScanSource
    var action: ScanAction

    init(_ source: ScanSource, _ action: ScanAction) {
        self.source = source
        self.action = action
    }

    func scan(_ frame: CapturedFrame) -> ScanVerdict {
        ScanVerdict(action: action, rawAction: action, score: 0.9, source: source)
    }
}

private func at(_ seconds: TimeInterval) -> Date { Date(timeIntervalSince1970: seconds) }

private func loop(_ image: Fixed, _ text: Fixed?) -> ScanLoop {
    ScanLoop(capture: FakeScreenCapture(frame: frame()), imageScanner: image, textScanner: text)
}

@Test func aCleanTextScanDoesNotLiftAnImageBlock() {
    let scanLoop = ScanLoop(
        capture: FakeScreenCapture(frame: frame()), imageScanner: Fixed(.image, .block),
        textScanner: Fixed(.text, .allow),
        config: ScanLoopConfig(imageInterval: 100, ocrMinInterval: 1, ocrMaxInterval: 1))
    scanLoop.tick(now: at(10))

    scanLoop.tick(now: at(12))

    #expect(scanLoop.lastVerdict?.action == .block)
    #expect(scanLoop.lastVerdict?.source == .image)
}

@Test func aResetLiftsTheImageBlockAndKeepsTheTextOne() {
    let both = loop(Fixed(.image, .block), Fixed(.text, .warn))
    both.tick(now: at(10))

    both.displayChanged()

    #expect(both.lastVerdict?.action == .warn)
    #expect(both.lastVerdict?.source == .text)
}

@Test func aLoopWithNoTextScannerRunsTheImagePathAlone() {
    let scanLoop = loop(Fixed(.image, .block), nil)

    let verdicts = scanLoop.tick(now: at(10))

    #expect(verdicts.map(\.source) == [.image])
}

@Test func anImageVerdictNamesTheApplicationThatWasInFrontWhenItsFrameWasTaken() {
    final class Front: @unchecked Sendable { var app = "com.example.browser" }
    let front = Front()
    let scanner = ImageScanner(
        classifier: FakeImageClassifier(outcome: .block(score: 0.9)),
        dispatcher: InlineClassificationDispatcher(), minimumInterval: 100,
        foreground: { front.app })
    _ = scanner.scan(frame())
    front.app = "com.example.other"

    _ = scanner.scan(frame())

    #expect(scanner.lastVerdictApplication == "com.example.browser")
}

@Test func aCoverIsReleasedAfterItsLimitSoThatItCannotStick() {
    var limit = CoverLimit(covered: 8, released: 5)

    let shown1 = limit.shows(wanted: true, now: at(0))
    #expect(shown1)
    let shown2 = limit.shows(wanted: true, now: at(7))
    #expect(shown2)
    let shown3 = limit.shows(wanted: true, now: at(8))
    #expect(!shown3)
    let shown4 = limit.shows(wanted: true, now: at(12))
    #expect(!shown4)
    let shown5 = limit.shows(wanted: true, now: at(13))
    #expect(shown5)
}

@Test func aCoverNoLongerWantedStartsItsLimitAfresh() {
    var limit = CoverLimit(covered: 8, released: 5)
    _ = limit.shows(wanted: true, now: at(0))

    let shown6 = limit.shows(wanted: false, now: at(4))
    #expect(!shown6)

    let shown7 = limit.shows(wanted: true, now: at(6))
    #expect(shown7)
    let shown8 = limit.shows(wanted: true, now: at(13))
    #expect(shown8)
}

@Test func tryingTheImagePathNeverHidesATerminal() {
    let protected = SuppressionPolicy.forTryingTheImagePath().protectedBundleIdentifiers

    for terminal in [
        "com.apple.Terminal", "com.googlecode.iterm2", "com.microsoft.VSCode",
        "com.mitchellh.ghostty",
    ] {
        #expect(protected.contains(terminal), "\(terminal)")
    }
    #expect(protected.isSuperset(of: SuppressionPolicy.defaultProtected))
}

@Test func whileABlockIsBeingReviewedNothingIsScannedOrCovered() {
    let image = Fixed(.image, .block)
    let scanLoop = loop(image, nil)
    scanLoop.tick(now: at(10))

    scanLoop.setReviewing(true)
    #expect(scanLoop.isReviewing)
    let verdicts = scanLoop.tick(now: at(20))

    #expect(verdicts.isEmpty)
    #expect(scanLoop.lastVerdict == nil)

    scanLoop.setReviewing(false)
    #expect(scanLoop.tick(now: at(30)).count == 1)
}
