#if HOLY_BLOCKER_DEV_BUILD
import Foundation
import ImageSandboxFFI

public struct LastBlock: Sendable {
    public let frame: CapturedFrame
    public let box: FrameBox
    /// Neutral, low, medium and high.
    public let levels: [Float]
}

/// The frame of the latest block, held in memory for a development trial to show. Nothing with
/// pixels is written anywhere; the record carries numbers only.
public final class LastBlockStore: ScanWitness, @unchecked Sendable {
    /// Counted from the last scan that blocked.
    public static let lifetime: TimeInterval = 600

    private let lock = NSLock()
    private var block: LastBlock?
    private var recordedBox: FrameBox?
    private var keptAt = Date.distantPast
    private let now: @Sendable () -> Date
    private let record: @Sendable (String) -> Void

    public init(
        now: @escaping @Sendable () -> Date = { Date() },
        record: @escaping @Sendable (String) -> Void
    ) {
        self.now = now
        self.record = record
    }

    public var current: LastBlock? {
        lock.lock()
        defer { lock.unlock() }
        dropIfExpired()
        return block
    }

    public func expire() {
        lock.lock()
        defer { lock.unlock() }
        dropIfExpired()
    }

    private func dropIfExpired() {
        if now().timeIntervalSince(keptAt) >= Self.lifetime { block = nil }
    }

    public func observe(frame: CapturedFrame, outcome: ImageOutcome, stats: FrameStats?) {
        lock.lock()
        defer { lock.unlock() }
        guard case .block = outcome, let box = stats?.blockedBox, let levels = stats?.drivingLevels
        else {
            recordedBox = nil
            return
        }
        block = LastBlock(frame: frame, box: box, levels: levels)
        keptAt = now()
        guard recordedBox != box else { return }
        recordedBox = box
        let time = ISO8601DateFormatter().string(from: frame.captured)
        let numbers = levels.map { String(format: "%.3f", $0) }.joined(separator: " ")
        record(
            "\(time) frame \(frame.width)x\(frame.height) "
                + "box \(box.x) \(box.y) \(box.width) \(box.height) levels \(numbers)")
    }

    public func discard() {
        lock.lock()
        defer { lock.unlock() }
        block = nil
        recordedBox = nil
    }
}
#endif
