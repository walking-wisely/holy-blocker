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
    private let lock = NSLock()
    private var block: LastBlock?
    private var recordedBox: FrameBox?
    private let record: @Sendable (String) -> Void

    public init(record: @escaping @Sendable (String) -> Void) {
        self.record = record
    }

    public var current: LastBlock? {
        lock.lock()
        defer { lock.unlock() }
        return block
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
