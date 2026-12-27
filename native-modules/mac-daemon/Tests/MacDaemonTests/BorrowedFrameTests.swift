import CoreVideo
import Foundation
import ImageSandboxFFI
import Testing

@testable import MacDaemon

private final class Released: @unchecked Sendable {
    private(set) var yes = false
    func mark() { yes = true }
}

private let epoch = Date(timeIntervalSince1970: 0)

/// Two by two BGRA with rows twelve bytes apart.
private let padded: [UInt8] = [
    1, 2, 3, 255, 4, 5, 6, 255, 0xEE, 0xEE, 0xEE, 0xEE,
    7, 8, 9, 255, 10, 11, 12, 255, 0xEE, 0xEE, 0xEE, 0xEE,
]

private func pixelBuffer(
    _ bytes: [UInt8] = padded, format: OSType = kCVPixelFormatType_32BGRA,
    released: Released = Released()
) throws -> CVPixelBuffer {
    let memory = UnsafeMutableRawPointer.allocate(byteCount: bytes.count, alignment: 16)
    memory.copyMemory(from: bytes, byteCount: bytes.count)
    var buffer: CVPixelBuffer?
    CVPixelBufferCreateWithBytes(
        nil, 2, 2, format, memory, 12,
        { refCon, base in
            Unmanaged<Released>.fromOpaque(refCon!).takeRetainedValue().mark()
            UnsafeMutableRawPointer(mutating: base)?.deallocate()
        }, Unmanaged.passRetained(released).toOpaque(), nil, &buffer)
    return try #require(buffer)
}

private func lentFrame(released: Released = Released()) throws -> CapturedFrame {
    try #require(CapturedFrame(buffer: pixelBuffer(released: released), captured: epoch))
}

@Test func aBufferIsLentWithItsPaddingAndStride() throws {
    let frame = try lentFrame()

    #expect((frame.width, frame.height, frame.bytesPerRow) == (2, 2, 12))
    #expect(frame.withPixels { Array($0) } == padded)
}

@Test func theLentBytesAreTheBuffersOwn() throws {
    let buffer = try pixelBuffer()
    let frame = try #require(CapturedFrame(buffer: buffer, captured: epoch))

    let lent = frame.withPixels { pixels in
        PixelHandover.lend(pixels) { data in data.withUnsafeBytes { $0.baseAddress } }
    }

    CVPixelBufferLockBaseAddress(buffer, .readOnly)
    defer { CVPixelBufferUnlockBaseAddress(buffer, .readOnly) }
    #expect(lent == UnsafeRawPointer(CVPixelBufferGetBaseAddress(buffer)))
}

@Test func aBufferThatIsNotBGRAIsNotAFrame() throws {
    let buffer = try pixelBuffer(format: kCVPixelFormatType_32ARGB)

    #expect(CapturedFrame(buffer: buffer, captured: epoch) == nil)
}

@Test func anOwnedCopyLetsTheBufferGo() throws {
    let released = Released()
    let copy = try lentFrame(released: released).owned()

    #expect(released.yes)
    #expect(copy.pixels == padded)
    #expect((copy.width, copy.height, copy.bytesPerRow) == (2, 2, 12))
}

@Test func anInvalidatedCacheLetsTheBufferGo() throws {
    let released = Released()
    var cache = FrameCache()
    cache.receive(try lentFrame(released: released), status: .complete)
    #expect(!released.yes)

    cache.invalidate()

    #expect(released.yes)
}

/// Keeps the work after running it, as a queue may for a moment.
private final class KeepingDispatcher: ClassificationDispatching, @unchecked Sendable {
    private var kept: [@Sendable () -> Void] = []

    func dispatch(_ work: @escaping @Sendable () -> Void) {
        kept.append(work)
        work()
    }
}

@Test func aFinishedScanHoldsNoBuffer() throws {
    let released = Released()
    let dispatcher = KeepingDispatcher()
    let scanner = ImageScanner(classifier: FakeImageClassifier(), dispatcher: dispatcher)

    _ = scanner.scan(try lentFrame(released: released))

    #expect(scanner.completedClassifications == 1)
    #expect(released.yes)
}

@Test func aFingerprintReadsNeitherPaddingNorAlpha() throws {
    let tight: [UInt8] = [1, 2, 3, 0, 4, 5, 6, 9, 7, 8, 9, 100, 10, 11, 12, 8]
    let other = CapturedFrame(pixels: tight, width: 2, height: 2, captured: epoch)

    #expect(
        FrameFingerprint.make(from: try lentFrame(), stride: 1)
            == FrameFingerprint.make(from: other, stride: 1))
}

@Test func aFingerprintSeesAColourThatChanged() throws {
    var changed = padded
    changed[16] = 200
    let frame = CapturedFrame(
        pixels: changed, width: 2, height: 2, captured: epoch, bytesPerRow: 12)

    #expect(
        FrameFingerprint.make(from: try lentFrame(), stride: 1)
            != FrameFingerprint.make(from: frame, stride: 1))
}

@Test func paddingIsNotPartOfABlackFrame() {
    let row: [UInt8] = [0, 0, 0, 255, 0xEE, 0xEE, 0xEE, 0xEE]
    let frame = CapturedFrame(
        pixels: row + row, width: 1, height: 2, captured: epoch, bytesPerRow: 8)

    #expect(FrameAnalysis.isAllBlack(frame))
}

private final class RecordingGuard: ImageGuardProtocol, @unchecked Sendable {
    private(set) var handed: [(width: UInt32, height: UInt32, stride: UInt32, bytes: [UInt8])] = []

    func classifyFrame(
        pixels: Data, width: UInt32, height: UInt32, stride: UInt32, layout: FramePixelLayout
    ) -> ImageOutcome {
        handed.append((width, height, stride, Array(pixels)))
        return .allow(score: 0.1)
    }

    func resetScreen() {}
    func screenStats() -> FrameStats { ImageGuard.disabled().screenStats() }
    func sexyThreshold() -> Float { 0 }
    func threshold() -> Float { 0 }
}

@Test func theClassifierIsHandedTheFramesOwnStride() throws {
    let guardHandle = RecordingGuard()
    let classifier = RealImageClassifier(guardHandle: guardHandle)

    _ = classifier.classify(frame: try lentFrame())

    let handed = try #require(guardHandle.handed.first)
    #expect((handed.width, handed.height, handed.stride) == (2, 2, 12))
    #expect(handed.bytes == padded)
}

@Test func aFrameWithNoBytesToLendGetsNoAnswer() {
    let guardHandle = RecordingGuard()
    let classifier = RealImageClassifier(guardHandle: guardHandle)
    let unlendable = CapturedFrame(pixels: [], width: 2, height: 2, captured: epoch)

    #expect(classifier.classify(frame: unlendable) == nil)
    #expect(guardHandle.handed.isEmpty)
}

@Test func aScanWithNoAnswerKeepsTheBlockAndIsRetried() throws {
    let classifier = FakeImageClassifier(outcome: .block(score: 0.9))
    classifier.stats = FrameStats(
        blockedBox: nil, drivingLevels: nil, scans: 1, passes: 1, lastPasses: 1, lastReused: 0,
        lastPending: 0, unfinished: false, failures: 0, lastFailure: nil)
    var second: TimeInterval = 1000
    let scanner = ImageScanner(
        classifier: classifier, dispatcher: InlineClassificationDispatcher(),
        now: { Date(timeIntervalSince1970: second) })
    func scan(at captured: TimeInterval) -> ScanAction {
        second += 1
        _ = scanner.scan(
            CapturedFrame(
                pixels: padded, width: 2, height: 2,
                captured: Date(timeIntervalSince1970: captured), bytesPerRow: 12))
        return scanner.scan(.empty(captured: epoch)).action
    }
    #expect(scan(at: 1) == .block)

    classifier.outcome = nil
    #expect(scan(at: 2) == .block)
    #expect(scanner.unlentFrames == 1)
    #expect(scanner.completedClassifications == 1)
    #expect(scanner.lastVerdictScored)

    classifier.outcome = .allow(score: 0.1)
    #expect(scan(at: 2) == .allow)
    #expect(classifier.classifications.count == 3)
}

#if HOLY_BLOCKER_DEV_BUILD
@Test func aKeptBlockIsACopy() throws {
    let released = Released()
    let kept = LastBlockStore { _ in }
    let stats = FrameStats(
        blockedBox: FrameBox(x: 0, y: 0, width: 1, height: 1), drivingLevels: [0, 0, 0, 1],
        scans: 1, passes: 1, lastPasses: 1, lastReused: 0, lastPending: 0, unfinished: false,
        failures: 0, lastFailure: nil)

    kept.observe(
        frame: try lentFrame(released: released), outcome: .block(score: 0.9), stats: stats)

    #expect(released.yes)
    #expect(kept.current?.frame.pixels == padded)
}
#endif
