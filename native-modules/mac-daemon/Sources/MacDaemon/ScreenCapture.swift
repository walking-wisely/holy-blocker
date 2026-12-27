import CoreVideo
import Foundation
import ScreenCaptureKit

// `CGWindowListCreateImage` is obsoleted as of macOS 15 and must not be used here, including as a
// fallback for a failed SCStream setup — see the deprecation notice linked below.

// MARK: - The shared frame type

/// The same logical frame the Windows `capture` module produces, so the downstream scan interface
/// is shared across platforms.
///
/// BGRA, row-major, rows `bytesPerRow` apart, which may exceed `width * 4`: CoreVideo aligns it.
/// Reading such a buffer as tightly packed shears it further on every row and still scores on the
/// classifier. A frame of the stream holds one of the stream's few buffers, so keep it no longer
/// than it is read; `owned()` copies it.
public struct CapturedFrame: Equatable, Sendable {
    /// The buffer itself is retained: the `IOSurface` under it is rewritten once it is released.
    private struct SharedBuffer: @unchecked Sendable {
        let buffer: CVPixelBuffer
    }

    private enum Storage: Sendable {
        case owned([UInt8])
        case lent(SharedBuffer)
    }

    private static let bytesPerPixel = 4

    private let storage: Storage
    public let width: Int
    public let height: Int
    public let bytesPerRow: Int
    public let captured: Date

    public init(
        pixels: [UInt8], width: Int, height: Int, captured: Date, bytesPerRow: Int? = nil
    ) {
        self.storage = .owned(pixels)
        self.width = width
        self.height = height
        self.bytesPerRow = bytesPerRow ?? width * Self.bytesPerPixel
        self.captured = captured
    }

    /// Nil unless the buffer holds packed BGRA.
    public init?(buffer: CVPixelBuffer, captured: Date) {
        let width = CVPixelBufferGetWidth(buffer)
        let height = CVPixelBufferGetHeight(buffer)
        let bytesPerRow = CVPixelBufferGetBytesPerRow(buffer)
        guard CVPixelBufferGetPixelFormatType(buffer) == kCVPixelFormatType_32BGRA,
            width > 0, height > 0, bytesPerRow >= width * Self.bytesPerPixel
        else { return nil }
        self.storage = .lent(SharedBuffer(buffer: buffer))
        self.width = width
        self.height = height
        self.bytesPerRow = bytesPerRow
        self.captured = captured
    }

    /// Capture unavailable. Callers check this rather than the module throwing — the same
    /// fail-open contract as the Windows module.
    public static func empty(captured: Date) -> CapturedFrame {
        CapturedFrame(pixels: [], width: 0, height: 0, captured: captured)
    }

    public var isEmpty: Bool { width == 0 || height == 0 }

    /// Every row, padding included. The pointer is good only inside `body`, and empty when the
    /// buffer cannot be locked.
    public func withPixels<R>(_ body: (UnsafeRawBufferPointer) -> R) -> R {
        switch storage {
        case .owned(let pixels):
            return pixels.withUnsafeBytes(body)
        case .lent(let shared):
            let none = UnsafeRawBufferPointer(start: nil, count: 0)
            // The lock and the unlock must pass the same flags.
            // See https://developer.apple.com/documentation/corevideo/cvpixelbufferlockbaseaddress(_:_:).
            guard CVPixelBufferLockBaseAddress(shared.buffer, .readOnly) == kCVReturnSuccess else {
                return body(none)
            }
            defer { CVPixelBufferUnlockBaseAddress(shared.buffer, .readOnly) }
            guard let base = CVPixelBufferGetBaseAddress(shared.buffer) else { return body(none) }
            return body(UnsafeRawBufferPointer(start: base, count: bytesPerRow * height))
        }
    }

    /// The rows of `withPixels` as an array, which copies a lent buffer.
    public var pixels: [UInt8] {
        if case .owned(let pixels) = storage { return pixels }
        return withPixels { Array($0) }
    }

    /// The same frame holding no buffer of the stream.
    public func owned() -> CapturedFrame {
        CapturedFrame(
            pixels: pixels, width: width, height: height, captured: captured,
            bytesPerRow: bytesPerRow)
    }

    /// Frames of two buffers differ even if their pixels do not.
    public static func == (lhs: CapturedFrame, rhs: CapturedFrame) -> Bool {
        guard lhs.width == rhs.width, lhs.height == rhs.height,
            lhs.bytesPerRow == rhs.bytesPerRow, lhs.captured == rhs.captured
        else { return false }
        switch (lhs.storage, rhs.storage) {
        case (.owned(let left), .owned(let right)): return left == right
        case (.lent(let left), .lent(let right)): return left.buffer === right.buffer
        default: return false
        }
    }

    /// Calls `body` with the offset of each pixel, stopping when it returns false.
    fileprivate static func offsets(
        width: Int, height: Int, bytesPerRow: Int, count: Int, _ body: (Int) -> Bool
    ) -> Bool {
        for row in 0..<height {
            for column in 0..<width {
                let offset = row * bytesPerRow + column * bytesPerPixel
                guard offset + bytesPerPixel <= count, body(offset) else { return false }
            }
        }
        return true
    }
}

/// Mirrors `SCStreamFrameInfo.status`, kept as our own type so the retention logic below is
/// testable without linking ScreenCaptureKit.
public enum FrameDeliveryStatus: Equatable, Sendable {
    case complete
    case idle
    case blank
    case suspended
    case stopped
}

/// Retains the last `.complete` frame across deliveries that carry no new surface.
///
/// `SCStream` is change-driven: a motionless screen emits `.idle` frames with a nil surface rather
/// than repeating the last one. A still image is precisely the content this project most needs to
/// catch, so the cache must keep serving what it last received on `.complete` rather than going
/// empty the moment the screen stops changing. See `SCStreamFrameInfo.status`.
public struct FrameCache: Sendable {
    public private(set) var lastComplete: CapturedFrame?
    public private(set) var isInvalid = false

    public init(lastComplete: CapturedFrame? = nil) {
        self.lastComplete = lastComplete
    }

    /// Feed one delivery. Only `.complete` updates what is retained.
    public mutating func receive(_ frame: CapturedFrame, status: FrameDeliveryStatus) {
        guard status == .complete, !isInvalid else { return }
        lastComplete = frame
    }

    /// Forget the frame of a stream that will not replace it, which would otherwise be read as
    /// the screen for as long as the process runs.
    /// A delivery copied while the stream was stopping arrives after this, so none is taken until
    /// `reopen`.
    public mutating func invalidate() {
        lastComplete = nil
        isInvalid = true
    }

    public mutating func reopen() {
        isInvalid = false
    }
}

/// Whether the stream is up, and when to try bringing it back.
public struct CaptureHealth: Sendable {
    public private(set) var failure: String?
    private let retryAfter: TimeInterval
    private var retryAt: Date?

    public init(retryAfter: TimeInterval) {
        self.retryAfter = retryAfter
    }

    public mutating func stopped(_ reason: String, recoverable: Bool, now: Date) {
        failure = reason
        retryAt = recoverable ? now.addingTimeInterval(retryAfter) : nil
    }

    public mutating func started() {
        failure = nil
        retryAt = nil
    }

    /// True when an attempt is due, and books the next one.
    public mutating func claimRetry(now: Date) -> Bool {
        guard let due = retryAt, now >= due else { return false }
        retryAt = now.addingTimeInterval(retryAfter)
        return true
    }
}

/// Analysis that turns a frame's pixels into a signal, rather than just a decode target.
public enum FrameAnalysis {
    /// True when every sampled channel (B, G, R — alpha ignored) is at or below `threshold`.
    ///
    /// DRM/HDCP-protected surfaces (Netflix, Apple TV+, and similar) are excluded from
    /// ScreenCaptureKit by design and deliver solid black. That is a coverage limit, not a bug to
    /// fix — but an all-black frame from a window that is actively playing video is a signal in
    /// itself, worth surfacing rather than silently discarding.
    public static func isAllBlack(_ frame: CapturedFrame, threshold: UInt8 = 4) -> Bool {
        guard !frame.isEmpty else { return false }

        return frame.withPixels { pixels in
            CapturedFrame.offsets(
                width: frame.width, height: frame.height, bytesPerRow: frame.bytesPerRow,
                count: pixels.count
            ) { offset in
                pixels[offset] <= threshold && pixels[offset + 1] <= threshold
                    && pixels[offset + 2] <= threshold
            }
        }
    }
}

// MARK: - The capture edge

/// One capture source, behind a protocol so everything above it is testable without
/// ScreenCaptureKit — mirroring `CommandRunner` and `PermissionProbing`.
public protocol ScreenCapturing: Sendable {
    /// The most recent frame available. Empty when capture has not started or is unavailable —
    /// callers check `isEmpty` rather than the call throwing. Never prompts.
    func currentFrame() -> CapturedFrame
}

/// Test double for `ScreenCapturing`, in the library so integration harnesses can use it too.
public final class FakeScreenCapture: ScreenCapturing, @unchecked Sendable {
    private let lock = NSLock()
    private var frame: CapturedFrame

    public init(frame: CapturedFrame = .empty(captured: Date(timeIntervalSince1970: 0))) {
        self.frame = frame
    }

    public func set(_ frame: CapturedFrame) {
        lock.lock()
        defer { lock.unlock() }
        self.frame = frame
    }

    public func currentFrame() -> CapturedFrame {
        lock.lock()
        defer { lock.unlock() }
        return frame
    }
}

/// Real capture over `ScreenCaptureKit`. Fails open on every path — no shareable content, no
/// display, a stream error — by leaving `currentFrame()` at empty rather than throwing.
public final class SCShareableContentCapture: NSObject, ScreenCapturing, SCStreamOutput,
    SCStreamDelegate,
    @unchecked Sendable
{
    private static let captureQueueLabel = "com.holyblocker.macdaemon.screencapture"

    private let lock = NSLock()
    private var cache = FrameCache()
    private var stream: SCStream?
    private var health = CaptureHealth(retryAfter: 5)
    private let captureQueue = DispatchQueue(label: SCShareableContentCapture.captureQueueLabel)

    /// Excluded from the filter so the daemon's own overlay is never captured and re-scanned — a
    /// feedback loop that would otherwise re-trigger on the blurred backdrop it just drew.
    private let ownBundleIdentifier: String?

    public init(excludingBundleIdentifier: String? = Bundle.main.bundleIdentifier) {
        self.ownBundleIdentifier = excludingBundleIdentifier
        super.init()
    }

    /// Enumerates shareable content and starts the stream against the first display. Frames after
    /// this call are pushed to `currentFrame()` from `stream(_:didOutputSampleBuffer:of:)`.
    public func start() async throws {
        try await start(finding: currentFilter)
    }

    func start(finding: () async throws -> (SCDisplay, SCContentFilter)?) async throws {
        guard let (display, filter) = try await finding() else {
            withLock {
                cache.invalidate()
                health.stopped("no display", recoverable: true, now: Date())
            }
            return
        }

        // Pixel dimensions, not points: `SCDisplay.width`/`.height` are points, which on a 2x
        // Retina display would capture at half resolution. Fall back to them only if the mode is
        // unavailable.
        // See https://developer.apple.com/documentation/coregraphics/cgdisplaymode/pixelwidth.
        let mode = CGDisplayCopyDisplayMode(display.displayID)
        let configuration = Self.configuration(
            width: mode?.pixelWidth ?? display.width, height: mode?.pixelHeight ?? display.height)

        let stream = SCStream(filter: filter, configuration: configuration, delegate: self)
        try stream.addStreamOutput(self, type: .screen, sampleHandlerQueue: captureQueue)
        withLock { cache.reopen() }
        try await stream.startCapture()
        self.stream = stream
        // The stream may already have stopped again, and that reason stands.
        withLock { if !cache.isInvalid { health.started() } }
    }

    /// How often the render loop reads a frame, so any more deliveries are ones nothing reads.
    public static let frameIntervalSeconds = 0.25

    static func configuration(width: Int, height: Int) -> SCStreamConfiguration {
        let configuration = SCStreamConfiguration()
        // Not a default worth trusting: on macOS 26.5 an unset `pixelFormat` delivers biplanar
        // 420v (YCbCr, 2 planes), not packed BGRA. `CapturedFrame` takes only BGRA, so every
        // frame would be rejected — a silent, permanent empty-frame stall that
        // looks exactly like a missing permission. Ask for BGRA explicitly.
        // See https://developer.apple.com/documentation/screencapturekit/scstreamconfiguration/pixelformat.
        configuration.pixelFormat = kCVPixelFormatType_32BGRA
        configuration.width = width
        configuration.height = height
        configuration.scalesToFit = false
        // The daemon may briefly hold three: the latest, the one being scanned, and the one
        // `ScanLoop.tick` keeps across the text scan. A stream whose every buffer is held
        // delivers nothing.
        // See https://developer.apple.com/documentation/screencapturekit/scstreamconfiguration/queuedepth.
        configuration.queueDepth = 4
        // The cursor is drawn by default, and every move of it would cost a model pass.
        // See https://developer.apple.com/documentation/screencapturekit/scstreamconfiguration/showscursor.
        configuration.showsCursor = false
        // Unset, a frame arrives for every screen update.
        // See https://developer.apple.com/documentation/screencapturekit/scstreamconfiguration/minimumframeinterval.
        configuration.minimumFrameInterval = CMTime(
            seconds: frameIntervalSeconds, preferredTimescale: 600)
        return configuration
    }

    /// Why no frame is coming, if the stream has stopped.
    public var failure: String? { withLock { health.failure } }

    /// Starts a new stream in place of a stopped one, when an attempt is due. Never prompts.
    public func restartIfStopped(now: Date) async {
        guard withLock({ health.claimRetry(now: now) }), CGPreflightScreenCaptureAccess() else {
            return
        }
        // A failure here leaves the reason in place and another attempt booked.
        try? await start()
    }

    public func stream(_ stream: SCStream, didStopWithError error: any Error) {
        let error = error as NSError
        withLock {
            cache.invalidate()
            health.stopped(
                "\(error.domain) \(error.code)",
                recoverable: error.code != SCStreamError.Code.userStopped.rawValue, now: Date())
        }
    }

    private func withLock<T>(_ body: () -> T) -> T {
        lock.lock()
        defer { lock.unlock() }
        return body()
    }

    /// A process is listed, and so can be excluded, only once it has a window, which the daemon
    /// has not when the stream starts. Call this after the overlay goes up.
    public func refreshExclusion() async throws {
        guard let stream, let (_, filter) = try await currentFilter() else { return }
        try await stream.updateContentFilter(filter)
    }

    private func currentFilter() async throws -> (SCDisplay, SCContentFilter)? {
        let content = try await SCShareableContent.excludingDesktopWindows(
            false, onScreenWindowsOnly: true)
        guard let display = content.displays.first else { return nil }

        let excludedApplications = content.applications.filter {
            $0.bundleIdentifier == ownBundleIdentifier
        }
        let filter = SCContentFilter(
            display: display, excludingApplications: excludedApplications, exceptingWindows: [])
        return (display, filter)
    }

    public func stop() async throws {
        try await stream?.stopCapture()
        stream = nil
    }

    public func currentFrame() -> CapturedFrame {
        lock.lock()
        defer { lock.unlock() }
        return cache.lastComplete ?? CapturedFrame.empty(captured: Date())
    }

    /// Delivery tallies for the live pass's diagnostic line. `currentFrame()` returning empty has
    /// three very different causes — the stream never called us, it called us but never with a
    /// `.complete` frame (a screen with nothing changing on it), or it did and the buffer could
    /// not be read — and they are indistinguishable from the outside.
    public struct CaptureDiagnostics: Sendable, Equatable {
        public var deliveries = 0
        public var complete = 0
        public var retained = 0
        /// Which of the two early returns between a `.complete` delivery and a retained frame
        /// swallowed it.
        public var noImageBuffer = 0
        public var unreadable = 0
        /// The last dimensions seen, whether or not the frame was retained.
        public var lastGeometry = ""
    }

    private var _diagnostics = CaptureDiagnostics()

    public var diagnostics: CaptureDiagnostics {
        lock.lock()
        defer { lock.unlock() }
        return _diagnostics
    }

    public func stream(
        _ stream: SCStream, didOutputSampleBuffer sampleBuffer: CMSampleBuffer,
        of type: SCStreamOutputType
    ) {
        guard type == .screen, let status = Self.frameStatus(of: sampleBuffer) else { return }

        lock.lock()
        _diagnostics.deliveries += 1
        if status == .complete { _diagnostics.complete += 1 }
        lock.unlock()

        guard status == .complete else {
            // Nothing new to retain — FrameCache.receive drops non-complete deliveries itself, but
            // skip the CVPixelBuffer work entirely since there is nothing there to read.
            return
        }
        guard let imageBuffer = CMSampleBufferGetImageBuffer(sampleBuffer) else {
            lock.lock()
            _diagnostics.noImageBuffer += 1
            lock.unlock()
            return
        }

        let width = CVPixelBufferGetWidth(imageBuffer)
        let height = CVPixelBufferGetHeight(imageBuffer)
        let bytesPerRow = CVPixelBufferGetBytesPerRow(imageBuffer)
        let format = CVPixelBufferGetPixelFormatType(imageBuffer)
        lock.lock()
        defer { lock.unlock() }
        _diagnostics.lastGeometry =
            "\(width)x\(height) stride \(bytesPerRow) planes \(CVPixelBufferGetPlaneCount(imageBuffer)) format \(format)"
        guard let frame = CapturedFrame(buffer: imageBuffer, captured: Date()) else {
            _diagnostics.unreadable += 1
            return
        }
        cache.receive(frame, status: .complete)
        _diagnostics.retained += 1
    }

    /// Reads `SCStreamFrameInfo.status` out of the sample buffer's attachments, mapped to our own
    /// `FrameDeliveryStatus` so the retention logic above stays free of ScreenCaptureKit types.
    private static func frameStatus(of sampleBuffer: CMSampleBuffer) -> FrameDeliveryStatus? {
        guard
            let attachments = CMSampleBufferGetSampleAttachmentsArray(
                sampleBuffer, createIfNecessary: false) as? [[SCStreamFrameInfo: Any]],
            let statusRaw = attachments.first?[.status] as? Int,
            let status = SCFrameStatus(rawValue: statusRaw)
        else { return nil }

        switch status {
        case .complete: return .complete
        case .idle: return .idle
        case .blank: return .blank
        case .suspended: return .suspended
        case .stopped: return .stopped
        case .started: return .idle
        @unknown default: return .idle
        }
    }
}
