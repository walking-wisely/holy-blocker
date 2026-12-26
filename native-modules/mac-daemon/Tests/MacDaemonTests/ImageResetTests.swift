import Foundation
import ImageSandboxFFI
import Testing

@testable import MacDaemon

private func frame() -> CapturedFrame {
    CapturedFrame(
        pixels: [UInt8](repeating: 0x80, count: 64 * 64 * 4), width: 64, height: 64,
        captured: Date())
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

private final class ResetSpy: MacDaemon.Scanner {
    private(set) var scans = 0
    private(set) var resets = 0

    func scan(_ frame: CapturedFrame) -> ScanVerdict {
        scans += 1
        return ScanVerdict(action: .allow, rawAction: .allow, score: 0, source: .image)
    }

    func reset() { resets += 1 }
}

// MARK: - The scanner

@Test func aResetForgetsTheVerdictAndWhatTheClassifierRemembered() {
    let classifier = FakeImageClassifier(outcome: .block(score: 0.9))
    let dispatcher = HeldDispatcher()
    let scanner = ImageScanner(classifier: classifier, dispatcher: dispatcher, minimumInterval: 0)
    _ = scanner.scan(frame())
    dispatcher.runAll()

    scanner.reset()
    dispatcher.runAll()

    #expect(classifier.screenResets == 1)
    #expect(scanner.scan(frame()).action == .allow)
}

@Test func aClassificationStartedBeforeAResetIsDiscarded() {
    let dispatcher = HeldDispatcher()
    let scanner = ImageScanner(
        classifier: FakeImageClassifier(outcome: .block(score: 0.9)), dispatcher: dispatcher,
        minimumInterval: 0)
    _ = scanner.scan(frame())

    scanner.reset()
    dispatcher.runAll()

    #expect(scanner.scan(frame()).action == .allow)
}

@Test func theDurationOfTheLastClassificationIsKept() {
    let scanner = ImageScanner(
        classifier: FakeImageClassifier(), dispatcher: InlineClassificationDispatcher(),
        minimumInterval: 0)
    #expect(scanner.lastScanDuration == nil)

    _ = scanner.scan(frame())

    #expect((scanner.lastScanDuration ?? -1) >= 0)
}

// MARK: - The loop

private func loop(_ image: ResetSpy, _ text: ResetSpy) -> ScanLoop {
    ScanLoop(capture: FakeScreenCapture(frame: frame()), imageScanner: image, textScanner: text)
}

@Test func becomingIneligibleResetsTheImageScannerOnce() {
    let image = ResetSpy()
    let scanLoop = loop(image, ResetSpy())

    scanLoop.setEligibility(.locked)
    scanLoop.setEligibility(.asleep)
    scanLoop.setEligibility(.eligible)

    #expect(image.resets == 1)
}

@Test func aDisplayChangeResetsTheImageScanner() {
    let image = ResetSpy()

    loop(image, ResetSpy()).displayChanged()

    #expect(image.resets == 1)
}

@Test func revokingCaptureStopsTheImagePathAndLeavesTheTextPathRunning() {
    let image = ResetSpy()
    let text = ResetSpy()
    let scanLoop = loop(image, text)

    scanLoop.setScreenCaptureAllowed(false)
    scanLoop.setScreenCaptureAllowed(false)
    scanLoop.tick(now: Date(timeIntervalSince1970: 10))

    #expect((image.resets, image.scans, text.scans) == (1, 0, 1))

    scanLoop.setScreenCaptureAllowed(true)
    scanLoop.tick(now: Date(timeIntervalSince1970: 20))
    #expect(image.scans == 1)
}

// MARK: - Session and display state

@Test func theSurfaceIsEligibleOnlyWhileAwakeAndUnlocked() {
    var state = ScreenState()
    #expect(state.eligibility.isEligible)

    state.receive(.displaySlept)
    state.receive(.screenLocked)
    state.receive(.displayWoke)
    #expect(!state.eligibility.isEligible)

    state.receive(.screenUnlocked)
    #expect(state.eligibility.isEligible)

    state.receive(.sessionResigned)
    #expect(!state.eligibility.isEligible)
    state.receive(.sessionActivated)
    #expect(state.eligibility.isEligible)
}

// MARK: - A model that loads later

@Test func aClassifierStillLoadingAllowsWithoutAScore() {
    let deferred = DeferredImageClassifier(dispatcher: HeldDispatcher()) {
        FakeImageClassifier(outcome: .block(score: 0.9))
    }

    #expect(deferred.status == .loading)
    #expect(deferred.classify(pixels: [], width: 0, height: 0) == .allow(score: nil))
}

@Test func aLoadedClassifierAnswers() {
    let dispatcher = HeldDispatcher()
    let deferred = DeferredImageClassifier(dispatcher: dispatcher) {
        FakeImageClassifier(outcome: .block(score: 0.9))
    }

    dispatcher.runAll()

    #expect(deferred.status == .on)
    #expect(deferred.classify(pixels: [], width: 0, height: 0) == .block(score: 0.9))
}

@Test func aFailedLoadKeepsItsReasonAndAllows() {
    struct Broken: Error, CustomStringConvertible { let description = "no such model" }
    let deferred = DeferredImageClassifier(dispatcher: InlineClassificationDispatcher()) {
        throw Broken()
    }

    #expect(deferred.status == .off("model failed to load: no such model"))
    #expect(deferred.classify(pixels: [], width: 0, height: 0) == .allow(score: nil))
}
