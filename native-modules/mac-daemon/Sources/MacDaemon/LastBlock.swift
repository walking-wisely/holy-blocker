#if HOLY_BLOCKER_DEV_BUILD
import Foundation
import ImageSandboxFFI

public struct LastBlock: Sendable {
    public let frame: CapturedFrame
    public let box: FrameBox
    /// Neutral, low, medium and high.
    public let levels: [Float]
}

/// The frame of the latest block, held in memory for a development trial to show. We write no
/// pixels anywhere and the record carries numbers only, but another process can still capture the
/// window that shows the frame.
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
        block = LastBlock(frame: frame.owned(), box: box, levels: levels)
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

/// A log that is emptied when opened, and again rather than grow past `limit` bytes.
public struct CappedLog: Sendable {
    public static let defaultLimit = 256 * 1024

    private let file: URL
    private let limit: Int

    public init(file: URL, limit: Int = CappedLog.defaultLimit) {
        self.file = file
        self.limit = limit
        try? Data().write(to: file)
    }

    public func append(_ line: String) {
        let data = Data((line + "\n").utf8)
        guard let handle = try? FileHandle(forWritingTo: file) else { return }
        defer { try? handle.close() }
        guard let size = try? handle.seekToEnd() else { return }
        if Int(size) + data.count > limit { try? handle.truncate(atOffset: 0) }
        try? handle.write(contentsOf: data)
    }
}

/// Says when the screen saver starts or stops, which a screen that does not lock reports no other
/// way. Any process of the user can post these, so act on them only by forgetting.
public final class ScreenSaverWatch: NSObject {
    /// Posted by loginwindow and not documented by Apple.
    public static let names = [
        Notification.Name("com.apple.screensaver.didstart"),
        Notification.Name("com.apple.screensaver.didstop"),
    ]

    private let onChange: () -> Void

    public init(onChange: @escaping () -> Void) {
        self.onChange = onChange
        super.init()
        // By default delivery waits until the application is active, which an agent rarely is.
        // See https://developer.apple.com/documentation/foundation/distributednotificationcenter/suspensionbehavior.
        for name in Self.names {
            DistributedNotificationCenter.default().addObserver(
                self, selector: #selector(screenSaverChanged), name: name, object: nil,
                suspensionBehavior: .deliverImmediately)
        }
    }

    @objc func screenSaverChanged(_ notification: Notification) {
        onChange()
    }
}
#endif
