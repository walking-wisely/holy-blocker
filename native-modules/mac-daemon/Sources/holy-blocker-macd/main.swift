import AppKit
import Foundation
import ImageSandboxFFI
import MacDaemon

// Line-buffer stdout. When `run` has its output captured to a log file, the default block
// buffering holds every progress line until the process exits — precisely when a supervisor's
// log stops being useful.
setvbuf(stdout, nil, _IOLBF, 0)

// Layer 1 command-line surface. `run` is the supervised daemon; the remaining verbs exist so each
// Layer 1 module can be exercised against the real system independently.

let usage = """
    usage: holy-blocker-macd <command>

      services                          list network services as the daemon sees them
      ca-status   <cert-path> <name>    report System-keychain trust state for the CA
      ca-install  <cert-path> <name>    install the CA as a trusted root (requires root)
      ca-uninstall <cert-path> <name>   remove trust setting and certificate (requires root)
      proxy-status                      show current proxy settings per service
      proxy-apply <host> <port>         point enabled services at the proxy
      proxy-restore                     restore settings from the snapshot
      firefox-status                    report whether Firefox trusts OS roots
      firefox-trust                     enable the ImportEnterpriseRoots policy (requires root)
      firefox-untrust                   remove it again (requires root)
      permissions [user]                report Layer 2 permission and tamper-surface state
      capture                            grab one frame via ScreenCaptureKit and report on it
      ax-text [delay] [no-manual]       read the frontmost window's AX text (default delay: 3s;
                                        no-manual skips Chromium's AXManualAccessibility opt-in)
      overlay [seconds] [passive]       cover every screen with a real overlay window
      image-scan <model.mlmodelc> <sexy-threshold> <explicit-threshold> [size]
                                        classify a synthetic frame with the real model
      bundle <output-dir> [identity] [ffi-lib-dir] [model-dir] [blocklist-dir] [blocklist-key-dir]
                                        assemble and sign HolyBlockerDaemon.app (default: ad-hoc);
                                        HOLY_BLOCKER_BUNDLE_FLAVOR=development builds HolyBlockerDaemonDev.app
      bundle-status                     report our own bundle and whether its grants will last
      launchd-plist <daemon|agent>      print the launchd job definition for one half
      run <proxy-binary> <proxy-dir>    supervise the proxy: launch, wait, route, restore on exit
      agent                             Layer 2: watch for permission loss (LaunchAgent entry)
      agent --try-image                 development build only: the image path alone, under a
                                        cover that lets clicks through and lifts after 8 s;
                                        SIGUSR1 shows the frame of the latest block, which
                                        is not written to disk by the daemon; a screenshot or
                                        recorder can reportedly still save the window

    Proxy changes need no root for an admin user — only the default state directory does.

    Environment:
      HOLY_BLOCKER_STATE_DIR            where the proxy snapshot is stored
                                        (default: /Library/Application Support/HolyBlocker, or HolyBlockerDev for the development bundle)
      HOLY_BLOCKER_PROXY_HOST           proxy listen host for `run` (default: 127.0.0.1)
      HOLY_BLOCKER_PROXY_PORT           proxy listen port for `run` (default: 8080)
      HOLY_BLOCKER_ALLOW_NO_BLOCKLIST   set to 1 to let `bundle` assemble without a signed domain
                                        list and `run` route traffic without one; without it both
                                        refuse. Development only
      HOLY_BLOCKER_IMAGE_THRESHOLD      development build only: replaces the explicit threshold
      HOLY_BLOCKER_IMAGE_SEXY_THRESHOLD sealed in the bundle's manifest, or the sexy one
    """

let runningIdentity = BundleIdentity.running(bundleIdentifier: Bundle.main.bundleIdentifier)
let stateDirectory = URL(
    fileURLWithPath: ProcessInfo.processInfo.environment["HOLY_BLOCKER_STATE_DIR"]
        ?? runningIdentity.stateDirectoryPath)
let snapshotPath = stateDirectory.appendingPathComponent("proxy-snapshot.json")

/// Only a build compiled for development may replace the sealed thresholds or run one path alone.
#if HOLY_BLOCKER_DEV_BUILD
let isDevelopmentBuild = true
#else
let isDevelopmentBuild = false
#endif

let runner = SystemCommandRunner()

func fail(_ message: String) -> Never {
    FileHandle.standardError.write(Data("holy-blocker-macd: \(message)\n".utf8))
    exit(1)
}

func loadServices() throws -> [NetworkService] {
    let result = try runner.run(SystemTool.networksetup, ["-listallnetworkservices"])
    return NetworkServices.parseServiceList(result.standardOutput)
}

func trust(_ arguments: [String]) -> CATrust {
    guard arguments.count == 2 else { fail("expected <cert-path> <common-name>") }
    return CATrust(
        runner: runner,
        certificatePath: URL(fileURLWithPath: arguments[0]),
        commonName: arguments[1])
}

let proxyHost = ProcessInfo.processInfo.environment["HOLY_BLOCKER_PROXY_HOST"] ?? "127.0.0.1"
let proxyPort = Int(ProcessInfo.processInfo.environment["HOLY_BLOCKER_PROXY_PORT"] ?? "") ?? 8080

/// Set from a signal handler, so it must stay a plain flag with no allocation behind it.
nonisolated(unsafe) var stopRequested: sig_atomic_t = 0

#if HOLY_BLOCKER_DEV_BUILD
/// `try-image.sh show` asks with SIGUSR1.
nonisolated(unsafe) var showRequested: sig_atomic_t = 0
#endif

/// Supervises the proxy until interrupted, then puts the machine back.
func runSupervisor(binary: URL, workingDirectory: URL) throws {
    let configuration = ProxyConfiguration(runner: runner, snapshotPath: snapshotPath)
    let blocklist = ProxyBlocklist.resolve(resources: Bundle.main.resourceURL)
    guard
        let proxyArguments = ProxyBlocklistPolicy(environment: ProcessInfo.processInfo.environment)
            .arguments(for: blocklist)
    else {
        fail(
            "no usable signed domain blocklist in the bundle; refusing to route traffic "
                + "(\(ProxyBlocklistPolicy.allowMissingVariable)=1 allows it for development)")
    }
    print(proxyArguments.isEmpty ? "domain blocklist: off (development override)" : "domain blocklist: bundled list")
    let supervisor = ProxySupervisor(
        host: proxyHost,
        port: proxyPort,
        process: MitmProxyProcess(
            executable: binary, arguments: proxyArguments, workingDirectory: workingDirectory),
        probe: TCPListenerProbe(),
        settings: SystemProxySettings(
            configuration: configuration, runner: runner, host: proxyHost, port: proxyPort))

    // Without this the machine is left pointed at a port that dies with us on Ctrl-C.
    for received in [SIGINT, SIGTERM] {
        signal(received) { _ in stopRequested = 1 }
    }

    print("starting proxy \(binary.path) for \(proxyHost):\(proxyPort)")
    try supervisor.start()

    guard supervisor.state == .configured else {
        fail(supervisor.lastFailure ?? "proxy did not become healthy")
    }
    print("routing traffic to \(proxyHost):\(proxyPort) — ^C to restore")

    while stopRequested == 0 && supervisor.state != .stopped {
        try supervisor.checkLiveness()
        Thread.sleep(forTimeInterval: 1)
    }

    try supervisor.stop()
    if let failure = supervisor.lastFailure { fail(failure) }
    print("restored network settings")
}

/// Poll interval for the Layer 2 agent's tamper watch. Permission loss is not urgent to the
/// second, and a tight loop would spend the day waking the machine for four subprocesses.
let permissionPollSeconds: TimeInterval = 30

/// Scan/reconcile cadence for the render loop. An explicitly acknowledged stand-in for module 11
/// (`EventHooks`), not a replacement for it — a real implementation reacts to foreground-change and
/// scroll events instead of polling a fixed timer. 0.25s keeps the interstitial's appearance within
/// the ~1-2s the plan's live-verification step checks for, given `AccessibilityScanner`'s own
/// ~1s rate-limit gate and `ScanLoopConfig`'s ~0.5-2s cadences sit above it.
let agentScanTickSeconds = SCShareableContentCapture.frameIntervalSeconds

/// How often the shutdown watch checks `stopRequested`. `NSApplication.run()` owns the thread once
/// the render loop starts, so a signal handler can only set the flag — this timer is what actually
/// asks the app to terminate.
let agentStopPollSeconds: TimeInterval = 0.25

/// The Layer 2 entry point: stay alive, watch for permission loss, and — as of this session — run
/// the real render loop: an accessory `NSApplication` whose scan/reconcile timer scores the
/// frontmost window's on-screen text and keeps a real overlay in sync with the verdict.
///
/// This is the macOS shape of the Android `GuardStatusService` lesson — the still-alive process
/// that can record a disable the guard itself cannot report. It now covers, not just watches.
///
/// Only the two `await`s below live in this `async` function; everything that schedules a Timer
/// closure is pushed into the non-`async` `runRenderLoop` instead. That split is deliberate, not
/// stylistic: SE-0414 region isolation ties a value born inside an `async` function to that call's
/// task region, and capturing such a value from an escaping Timer closure reads to the compiler as
/// a potential data race even though everything here only ever touches the main thread. A plain
/// `@MainActor` function — the same shape `runOverlay` already uses — does not have that region,
/// so passing `gate`/`capture` across the function boundary as parameters clears it.
@MainActor
func runAgent(tryImage: Bool) async throws {
    let gate = PermissionGate(runner: runner)

    let signature = try CodeSigning(runner: runner).identity(of: CodeSigning.currentCodePath)
    if !signature.isStable {
        // Worth saying loudly: every grant this process holds dies with the next build, and the
        // symptom is a capture path that silently returns nothing.
        print("warning: signature is \(signature) — TCC grants will not survive a rebuild")
    }

    for received in [SIGINT, SIGTERM] {
        signal(received) { _ in stopRequested = 1 }
    }

    let initial = try gate.poll()  // Establishes the baseline; reports nothing by design.
    _ = initial
    if let snapshot = gate.lastSnapshot {
        print("watching: \(PermissionGate.assess(snapshot).level.rawValue)")

        // Ask for Accessibility from *this* process rather than leaving it to be added by hand.
        // Adding an app through the Settings pane's + button resolves an entry the daemon's own
        // `AXIsProcessTrusted` may not match; the prompting API registers the running process's
        // real identity, which is how Screen Recording came to be granted correctly. Once per
        // launch, and only when it is not already held — the prompt is a no-op when it is.
        if tryImage {
            if snapshot.screenRecording != .granted {
                SystemPermissionProbe().requestAccess(to: .screenRecording)
                print(
                    "screen recording is not granted — allow Holy Blocker under Privacy & Security"
                        + " > Screen & System Audio Recording, then start this again")
                return
            }
        } else if snapshot.accessibility != .granted {
            print("requesting accessibility — approve the prompt, then this agent restarts itself")
            SystemPermissionProbe().requestAccess(to: .accessibility)
        }
    }

    // Capture is optional: the text path reads the AX tree and runs without it. Starting the stream
    // without the grant would raise the Screen Recording prompt, so it is skipped unless held.
    let capture = SCShareableContentCapture()
    if gate.lastSnapshot?.screenRecording == .granted {
        try await capture.start()
    } else {
        print("screen recording not granted — running text-only, image path idle")
    }

    try runRenderLoop(gate: gate, capture: capture, tryImage: tryImage)
}

/// Owns the render loop's state and gives its three Timer callbacks one thing to capture.
///
/// `ScanLoop` and `PermissionGate` are plain (non-`Sendable`) `MacDaemon` types — correctly so,
/// since neither is otherwise isolated to any particular thread. But `Timer.scheduledTimer`'s block
/// is `@Sendable`, so capturing either directly flags as a potential data race under Swift 6's
/// concurrency checking, even though every access below only ever happens on the main run loop.
/// Marking `AgentRenderLoop` itself `@MainActor` — the same reason `Overlay.swift`'s
/// `OverlayController` is `@MainActor` rather than a plain class — makes it, and only it, the thing
/// the timers need to capture.
@MainActor
final class AgentRenderLoop {
    private let gate: PermissionGate
    private let capture: SCShareableContentCapture
    private let scanLoop: ScanLoop
    private let scanner: AccessibilityScanner
    private let imageScanner: ImageScanner
    /// Why the image path is off, when nothing was there to load.
    private let imagePathOff: String?
    private let model: DeferredImageClassifier?
    private var screenState = ScreenState()
    #if HOLY_BLOCKER_DEV_BUILD
    private var lastBlocks: LastBlockStore?
    private var screenSaver: ScreenSaverWatch?
    private lazy var review = ReviewWindow { [weak self] in self?.reviewClosed() }
    #endif
    private var observers: [(NotificationCenter, NSObjectProtocol)] = []
    private let overlay: OverlayController
    private let suppressor: WindowSuppressor
    private let tryImage: Bool
    private var reportedFailures: UInt64 = 0
    private var reportedScans: UInt64 = 0
    private var reportedLevels: [Float]?
    private var coverLimit = CoverLimit(covered: 8, released: 8)

    /// Diagnostic state — see `reportStateIfChanged`.
    private let diagnosticProbe = SystemAXProbe()
    private var lastReportedState: String?
    private var lastReportedAt: Date?
    private var lastTextProbeAt: Date?
    private var lastTextLength = 0

    init(gate: PermissionGate, capture: SCShareableContentCapture, tryImage: Bool) {
        self.tryImage = tryImage
        self.suppressor = WindowSuppressor(
            policy: tryImage ? .forTryingTheImagePath() : SuppressionPolicy())
        self.gate = gate
        self.capture = capture
        let scanner = AccessibilityScanner(probe: SystemAXProbe(), policy: RealPolicyEngine())
        self.scanner = scanner

        // A missing or unloadable model degrades the image path to allow-everything rather than
        // taking the daemon down: the text path is independent of it and must keep running. Which
        // happened is reported, because a silently disabled classifier is indistinguishable from
        // a clean screen.
        let queue = BackgroundClassificationQueue()
        let classifier: ImageClassifying
        switch ImageModel.resolve(
            resources: Bundle.main.resourceURL, inputSize: modelInputSize(),
            environment: ProcessInfo.processInfo.environment,
            allowOverride: isDevelopmentBuild)
        {
        case .ready(let settings):
            let deferred = DeferredImageClassifier(dispatcher: queue) {
                try RealImageClassifier(
                    modelPath: settings.model.path, sexyThreshold: settings.sexyThreshold,
                    explicitThreshold: settings.explicitThreshold,
                    computeUnit: settings.computeUnit)
            }
            classifier = deferred
            self.model = deferred
            self.imagePathOff = nil
            print(
                "image thresholds: sexy \(settings.sexyThreshold), explicit \(settings.explicitThreshold)"
            )
        case .off(let reason):
            classifier = RealImageClassifier.disabled()
            self.model = nil
            self.imagePathOff = reason
        }
        let imageScanner = ImageScanner(
            classifier: classifier, dispatcher: queue,
            foreground: { NSWorkspace.shared.frontmostApplication?.bundleIdentifier })
        self.imageScanner = imageScanner

        self.scanLoop = ScanLoop(
            capture: capture, imageScanner: imageScanner, textScanner: tryImage ? nil : scanner)
        self.overlay = OverlayController()
        #if HOLY_BLOCKER_DEV_BUILD
        if tryImage {
            // Beside the trial script's own log.
            let record = CappedLog(
                file: FileManager.default.homeDirectoryForCurrentUser
                    .appendingPathComponent("Library/Logs/HolyBlockerDaemonDev/blocks.log"))
            let store = LastBlockStore { line in record.append(line) }
            imageScanner.witness = store
            self.lastBlocks = store
            self.screenSaver = ScreenSaverWatch { store.discard() }
            signal(SIGUSR1) { _ in showRequested = 1 }
            print("show: ready")
        }
        #endif
    }

    #if HOLY_BLOCKER_DEV_BUILD
    /// Opens the kept block when asked, and closes the window once the block is discarded.
    func reviewTick() {
        lastBlocks?.expire()
        if showRequested != 0 {
            showRequested = 0
            if let block = lastBlocks?.current {
                if !scanLoop.isReviewing {
                    print(
                        "image scanning and covering PAUSED while the last block is open, for at"
                            + " most \(Int(ReviewWindow.openLimit)) s")
                }
                scanLoop.setReviewing(true)
                review.show(block)
                // Once the window is up the app is listed, and can be left out of the stream.
                let capture = self.capture
                Task.detached { try? await capture.refreshExclusion() }
            } else {
                print("show: no block is kept")
            }
        } else if review.isOpen && lastBlocks?.current == nil {
            review.close()
        }
        review.tick()
    }

    private func reviewClosed() {
        lastBlocks?.discard()
        // The stream may still hold the frame with the window in it.
        Timer.scheduledTimer(withTimeInterval: 1, repeats: false) { [weak self] _ in
            MainActor.assumeIsolated {
                guard let self, !self.review.isOpen else { return }
                self.scanLoop.setReviewing(false)
                print("image scanning and covering resumed")
            }
        }
    }
    #endif

    /// Draws windows and needs no Dock icon/menu bar — must run before the first `OverlayController`
    /// reconcile, since an `NSWindow` created before `NSApplication` exists never appears.
    func start() {
        AppLifecycle.configureAccessoryApp()
        overlay.start()
        watchScreenState()
    }

    private var imagePathStatus: String {
        if scanLoop.isReviewing { return "paused (last block open)" }
        return switch model?.status {
        case .on: "on"
        case .loading: "loading"
        case .off(let reason): "off (\(reason))"
        case nil: "off (\(imagePathOff ?? "no model"))"
        }
    }

    private func watchScreenState() {
        let workspace = NSWorkspace.shared.notificationCenter
        let events: [(NotificationCenter, Notification.Name, ScreenState.Event)] = [
            (workspace, NSWorkspace.screensDidSleepNotification, .displaySlept),
            (workspace, NSWorkspace.screensDidWakeNotification, .displayWoke),
            (workspace, NSWorkspace.sessionDidResignActiveNotification, .sessionResigned),
            (workspace, NSWorkspace.sessionDidBecomeActiveNotification, .sessionActivated),
        ]
        for (center, name, event) in events {
            let token = center.addObserver(forName: name, object: nil, queue: .main) { [weak self] _ in
                MainActor.assumeIsolated {
                    self?.apply(event)
                }
            }
            observers.append((center, token))
        }
        let token = NotificationCenter.default.addObserver(
            forName: NSApplication.didChangeScreenParametersNotification, object: nil, queue: .main
        ) { [weak self] _ in
            MainActor.assumeIsolated { self?.scanLoop.displayChanged() }
        }
        observers.append((NotificationCenter.default, token))
    }

    private func apply(_ event: ScreenState.Event) {
        screenState.receive(event)
        scanLoop.setEligibility(screenState.eligibility)
    }

    /// Ticks the scan loop, then drives the overlay off whatever it decided.
    func scanTick() {
        // Asked rather than listened for: the lock notification is a distributed one, which any
        // process of the user can post, and acting on it would let them stop the scanning.
        // The key is not in any public header.
        let session = CGSessionCopyCurrentDictionary() as? [String: Any]
        apply(session?["CGSSessionScreenIsLocked"] as? Bool == true ? .screenLocked : .screenUnlocked)
        scanLoop.tick(now: Date())
        if capture.failure != nil {
            let capture = self.capture
            Task.detached { await capture.restartIfStopped(now: Date()) }
        }
        var intent = overlayIntent(forVerdict: scanLoop.lastVerdict)
        if tryImage {
            intent = coverLimit.shows(wanted: intent != .none, now: Date()) ? .passive : .none
        }
        let wasShowing = overlay.isShowing
        overlay.apply(intent: intent)
        if !wasShowing && overlay.isShowing {
            let capture = self.capture
            Task.detached { try? await capture.refreshExclusion() }
        }

        // The overlay is drawn first and the application hidden second, deliberately: the cover is
        // instant and the hide is a round trip to another process. Covering alone is not enough —
        // unfocusing every window drops the cover while the content stays put, and Mission Control
        // composites live previews above it. See `WindowSuppression`.
        if let verdict = scanLoop.lastVerdict {
            let target =
                verdict.source == .image
                ? imageScanner.lastVerdictApplication : scanner.lastVerdictApplication
            let command = suppressor.apply(action: verdict.action, target: target)
            if case .hide(let bundleIdentifier) = command {
                print(
                    "hiding: \(bundleIdentifier) (\(verdict.source) layer, score "
                        + "\(String(format: "%.2f", verdict.score)))")
            }
        }

        reportStateIfChanged(intent: intent)
        reportImageWork()
    }

    /// Counts only.
    private static func describe(_ stats: FrameStats) -> String {
        "passes \(stats.lastPasses), reused \(stats.lastReused), pending \(stats.lastPending)"
            + "  total passes \(stats.passes) in \(stats.scans) scans"
    }

    private func reportImageWork() {
        guard let stats = imageScanner.stats else { return }
        if tryImage, stats.drivingLevels != reportedLevels {
            reportedLevels = stats.drivingLevels
            if let levels = stats.drivingLevels {
                let numbers = levels.map { String(format: "%.3f", $0) }.joined(separator: " ")
                print("image levels (neutral low medium high): \(numbers)")
            }
        }
        // A scan that cost nothing is left to the heartbeat, which shows the total not moving.
        if stats.scans > reportedScans {
            reportedScans = stats.scans
            if stats.lastPasses > 0 { print("image scan: \(Self.describe(stats))") }
        }
        if stats.failures > reportedFailures {
            reportedFailures = stats.failures
            print(
                "image: INFERENCE FAILED, \(stats.failures) passes so far: "
                    + (stats.lastFailure ?? "no reason given"))
        }
    }

    /// Session 6 diagnostic. The render loop is otherwise completely silent — the overlay is its
    /// only observable — so a live pass that sees nothing on screen cannot tell which of four
    /// stages failed. This prints one line whenever the pipeline's state *changes*, which is
    /// quiet when nothing is happening and self-explanatory when something is.
    ///
    /// Deliberately reports the frame's dimensions rather than a bare "have one": "empty" is the
    /// difference between a starved or never-started `SCStream` and a scanner that ran and
    /// allowed. Text is reported as a **character count only** — never its content, which is
    /// the screen of the person being protected, not debugging material.
    private func reportStateIfChanged(intent: OverlayIntent) {
        // Read and let go: the frame holds a buffer of the stream, and the text probe below is slow.
        let frameSize: String = {
            let frame = capture.currentFrame()
            return frame.isEmpty ? "empty" : "\(frame.width)x\(frame.height)"
        }()
        let verdict = scanLoop.lastVerdict
        let tally = capture.diagnostics
        // The delivery tally is excluded from the change key on purpose — it moves every tick, and
        // keying on it would turn this into a 4-line-per-second log. The heartbeat below is what
        // makes it observable.
        let key = [
            "frame: " + frameSize,
            "ax grant: \(gate.lastSnapshot.map { "\($0.accessibility)" } ?? "unpolled")",
            tryImage ? "text: off" : "text: \(diagnosticTextLength()) chars",
            // Status only, never the running count: the count moves on every classification, and
            // keying on it would print two lines a second. The tally goes in the suffix below,
            // beside the capture one, for the same reason.
            "image: \(imagePathStatus)",
            "capture: \(capture.failure.map { "STOPPED (\($0)), nothing on screen is scanned" } ?? "up")",
            "verdict: "
                + (verdict.map {
                    let score =
                        $0.source == .image && !imageScanner.lastVerdictScored
                        ? "unscored" : "score " + String(format: "%.2f", $0.score)
                    return "\($0.action) (\($0.source) layer, \(score))"
                }
                    ?? "none"),
            "intent: \(intent)",
            "overlay: " + (overlay.isShowing ? "up" : "down"),
        ].joined(separator: "  ")

        let instant = Date()
        let heartbeatDue = lastReportedAt.map { instant.timeIntervalSince($0) >= 10 } ?? true
        guard key != lastReportedState || heartbeatDue else { return }
        lastReportedState = key
        lastReportedAt = instant
        print(
            key
                + "  deliveries: \(tally.deliveries) (\(tally.complete) complete, \(tally.retained) retained)"
                + "  dropped: \(tally.noImageBuffer) no-buffer / \(tally.unreadable) unreadable"
                + " / \(imageScanner.unlentFrames) unlent"
                + "  geometry: \(tally.lastGeometry)"
                + "  classified: \(imageScanner.completedClassifications)"
                + (imageScanner.stats.map { "  last scan: \(Self.describe($0))" } ?? "")
                + (imageScanner.lastScanDuration.map {
                    String(format: " (last %.0f ms)", $0 * 1000)
                } ?? "")
        )
    }

    /// An independent AX read for the diagnostic above, rate-limited to once a second so it costs
    /// about what the scanner's own walk does. This is the one signal that cannot be inferred from
    /// the others: a zero here with a granted Accessibility toggle means the grant is not live for
    /// *this* process, which is a different problem from a policy that scored the text `allow`.
    private func diagnosticTextLength() -> Int {
        let instant = Date()
        if let last = lastTextProbeAt, instant.timeIntervalSince(last) < 1.0 {
            return lastTextLength
        }
        lastTextProbeAt = instant
        lastTextLength = AccessibilityText.extractFocusedText(
            probe: diagnosticProbe, limits: .standard
        ).count
        return lastTextLength
    }

    /// Unchanged cadence and behavior from before this session's render loop existed.
    func tamperTick() {
        guard let events = try? gate.poll() else { return }
        for event in events { print("tamper: \(event)") }
        if let snapshot = gate.lastSnapshot {
            scanLoop.setScreenCaptureAllowed(snapshot.screenRecording == .granted)
        }
    }

    func shutdown() {
        // `terminate` exits the process, so nothing after `run()` is printed.
        print("agent stopping")
        overlay.stop()
        Task { try? await capture.stop() }
        NSApplication.shared.terminate(nil)
    }
}

/// Wires the scan/reconcile, tamper-watch and shutdown timers and hands the thread to
/// `NSApplication.run()`. See `runAgent`'s doc comment for why this is a separate, non-`async`
/// function rather than the tail of it.
@MainActor
func runRenderLoop(
    gate: PermissionGate, capture: SCShareableContentCapture, tryImage: Bool
) throws {
    let loop = AgentRenderLoop(gate: gate, capture: capture, tryImage: tryImage)
    loop.start()

    // Created before `app.run()` and on the main thread — a timer added off the main run loop
    // silently never fires, the same trap `AXObserver` and `runOverlay`'s teardown timer both hit.
    Timer.scheduledTimer(withTimeInterval: agentScanTickSeconds, repeats: true) { _ in
        MainActor.assumeIsolated { loop.scanTick() }
    }

    Timer.scheduledTimer(withTimeInterval: permissionPollSeconds, repeats: true) { _ in
        MainActor.assumeIsolated { loop.tamperTick() }
    }

    // Shutdown watch: `app.run()` below owns the thread, so SIGINT/SIGTERM can only set
    // `stopRequested`; this is what turns that flag into an actual `terminate(nil)`.
    Timer.scheduledTimer(withTimeInterval: agentStopPollSeconds, repeats: true) { timer in
        #if HOLY_BLOCKER_DEV_BUILD
        MainActor.assumeIsolated { loop.reviewTick() }
        #endif
        guard stopRequested != 0 else { return }
        timer.invalidate()
        MainActor.assumeIsolated { loop.shutdown() }
    }

    print("agent running — scanning every \(agentScanTickSeconds)s")
    NSApplication.shared.run()
    print("agent stopped")
}

/// Grabs one frame through the real `ScreenCaptureKit` edge and reports on it — the live
/// counterpart to `ScreenCaptureTests`, which only exercises the pure logic behind it.
///
/// Run from a shell this is still subject to the responsible-process rule `permissions` warns
/// about: the Screen Recording grant reported (or refused) belongs to the terminal, not to a
/// future signed bundle.
/// Classifies a synthetic frame with the real model — module 18's live check.
///
/// Deliberately *not* driven by `ScreenCaptureKit`: a binary launched from a shell has no Screen
/// Recording grant, so a capture-driven verb would fail before reaching the classifier and prove
/// nothing about it. A frame built in memory exercises the whole path that is actually new here —
/// the dylib loads, the model loads from disk, Swift hands over a BGRA buffer, Core ML runs, a score
/// comes back — with no permission involved at all.
///
/// What it does not check is what the model *says*: a flat colour is not content, and what the
/// classifier makes of one is not a claim this repository should be making. The assertion is that a
/// number comes back in range.
func runImageScan(modelPath: String, sexyThreshold: Float, explicitThreshold: Float, size: Int) {
    let classifier: RealImageClassifier
    do {
        classifier = try RealImageClassifier(
            modelPath: modelPath, sexyThreshold: sexyThreshold, explicitThreshold: explicitThreshold)
    } catch {
        fail("could not load \(modelPath): \(error)")
    }
    print("model: \(modelPath)")
    print("sexy threshold: \(classifier.sexyThreshold)")
    print("explicit threshold: \(classifier.threshold)")

    // Mid-grey, opaque BGRA.
    let pixels = [UInt8](repeating: 0x80, count: size * size * 4)
    let started = Date()
    guard
        let outcome = classifier.classify(
            frame: CapturedFrame(pixels: pixels, width: size, height: size, captured: started))
    else { fail("the frame's bytes could not be lent") }
    let elapsed = Date().timeIntervalSince(started)

    print("frame: \(size)x\(size) (\(pixels.count) bytes)")
    print("outcome: \(outcome)")
    print("elapsed: \(String(format: "%.1f", elapsed * 1000)) ms")

    switch outcome {
    case .allow(score: nil):
        // The one genuinely bad answer: the model was loaded but nothing classified. On this path
        // that means the frame was refused before inference — a geometry or buffer-size mistake.
        print("warning: no score — the frame never reached the model")
    case .allow(let score), .warn(let score as Float?), .block(let score as Float?):
        if let score, !(0...1).contains(score) {
            print("warning: score outside 0...1 — the output contract has changed")
        }
    }
}

func runCapture() async throws {
    let capture = SCShareableContentCapture()
    try await capture.start()

    // SCStream delivers frames asynchronously off the queue set in `start()`; give it a moment to
    // produce a first `.complete` delivery before reading.
    try await Task.sleep(nanoseconds: 500_000_000)

    let frame = capture.currentFrame()
    try await capture.stop()

    guard !frame.isEmpty else {
        print("no frame captured — check Screen Recording is granted (see `permissions`)")
        return
    }
    print("captured \(frame.width)x\(frame.height) at \(frame.captured)")
    print("all black: \(FrameAnalysis.isAllBlack(frame))")
}

/// Puts a real overlay on every screen for a few seconds — the live counterpart to
/// `OverlayPlanTests`/`OverlayReconciliationTests`, which only exercise the pure planning behind
/// it. The scan-driven version of this loop is a later step; this verb exists so the window level,
/// the Spaces behaviour and the multi-display reconcile can be watched by a human now.
///
/// Needs no TCC grant at all: drawing a window over the screen is not capturing it.
@MainActor
func runOverlay(seconds: Double, passive: Bool) {
    AppLifecycle.configureAccessoryApp()

    let controller = OverlayController()
    controller.start()
    controller.apply(intent: passive ? .passive : .interstitial(swallowsMouseEvents: true))
    print("overlay up on \(ScreenConfiguration.current().count) screen(s) for \(seconds)s")
    print(passive ? "passive: clicks pass through" : "interstitial: clicks are swallowed")

    // The timer has to be scheduled before `run()` takes the thread, and on the main run loop —
    // a timer created off it is never added to it and silently never fires.
    Timer.scheduledTimer(withTimeInterval: seconds, repeats: false) { _ in
        MainActor.assumeIsolated {
            controller.stop()
            NSApplication.shared.terminate(nil)
        }
    }
    NSApplication.shared.run()
}

/// How long to hold the AX client open between the two walks below. Measured against Chrome 151:
/// its web tree appears about three seconds after a client starts reading, so a shorter pause
/// reports a browser as having no page content when it is merely still building one.
let settleSeconds: TimeInterval = 4

/// Reads the frontmost window's accessibility text through the real AX edge — the live counterpart
/// to `AccessibilityTextTests`, which only exercises the walk behind it.
///
/// The delay exists because the frontmost application at the moment this is typed is the terminal.
/// Bring the window under test forward during it. Chromium-based applications need a second run:
/// `AXManualAccessibility` is set on the first walk and the tree is built asynchronously after it,
/// so the first read against Chrome or an Electron app is legitimately thin or empty.
func runAXText(delay: TimeInterval, manualAccessibility: Bool) {
    if delay > 0 {
        print("bring the window to test frontmost — reading in \(Int(delay))s")
        Thread.sleep(forTimeInterval: delay)
    }

    let frontmost = NSWorkspace.shared.frontmostApplication
    print("frontmost: \(frontmost?.bundleIdentifier ?? frontmost?.localizedName ?? "none")")

    let probe = SystemAXProbe(setsManualAccessibility: manualAccessibility)

    // Walked twice from one process, because a one-shot walk cannot tell three different failures
    // apart: a Chromium tree still being built, an opt-in that does nothing from an external
    // client, and a client that exits before either could matter. The daemon walks repeatedly
    // against a probe that stays alive, so the second walk is the one that describes it.
    for attempt in 1...2 {
        if attempt == 2 { Thread.sleep(forTimeInterval: settleSeconds) }

        guard let root = probe.focusedRoot() else {
            print("no focused root — nothing frontmost, or Accessibility is not granted")
            return
        }

        let started = Date()
        let walk = AccessibilityText.extract(from: root, probe: probe)
        let elapsed = Date().timeIntervalSince(started)

        print(
            "walk \(attempt): \(walk.nodesVisited) nodes, \(walk.text.count) characters, "
                + "\(String(format: "%.3f", elapsed))s "
                + "(depth limit: \(walk.hitDepthLimit), node limit: \(walk.hitNodeLimit))")

        guard attempt == 2 else { continue }
        if walk.text.isEmpty {
            // Not an error, and not "there is no text on screen" — see AccessibilityText's header.
            print("no text — a canvas-drawn UI, or Accessibility is not granted")
        } else {
            print("---")
            print(walk.text)
        }
    }
}

let arguments = Array(CommandLine.arguments.dropFirst())
guard let command = arguments.first else { print(usage); exit(2) }
let rest = Array(arguments.dropFirst())

do {
    switch command {
    case "services":
        let services = try loadServices()
        print("network services (\(services.count)):")
        for service in services {
            print("  \(service.name)\(service.isEnabled ? "" : " [disabled]")")
        }

    case "ca-status":
        print(try trust(rest).state())

    case "ca-install":
        let ca = trust(rest)
        try ca.install()
        print("state: \(try ca.state())")

    case "ca-uninstall":
        let ca = trust(rest)
        try ca.uninstall()
        print("state: \(try ca.state())")

    case "proxy-status":
        let config = ProxyConfiguration(runner: runner, snapshotPath: snapshotPath)
        for snapshot in try config.snapshot(services: try loadServices()) {
            print("\(snapshot.service):")
            print("  web:        \(snapshot.web.map(String.init(describing:)) ?? "unreadable")")
            print("  secureWeb:  \(snapshot.secureWeb.map(String.init(describing:)) ?? "unreadable")")
            print("  bypass:     \(snapshot.bypassDomains)")
        }

    case "proxy-apply":
        guard rest.count == 2, let port = Int(rest[1]) else { fail("expected <host> <port>") }
        let config = ProxyConfiguration(runner: runner, snapshotPath: snapshotPath)
        try config.apply(
            host: rest[0], port: port, bypass: DefaultBypass.domains, to: try loadServices())
        print("applied \(rest[0]):\(port); snapshot at \(snapshotPath.path)")

    case "proxy-restore":
        let config = ProxyConfiguration(runner: runner, snapshotPath: snapshotPath)
        try config.restore()
        print("restored from snapshot")

    case "firefox-status":
        print(try FirefoxTrust(store: CFPreferencesPolicyStore()).state())

    case "firefox-trust":
        let firefox = FirefoxTrust(store: CFPreferencesPolicyStore())
        try firefox.install()
        print("state: \(try firefox.state())")

    case "firefox-untrust":
        let firefox = FirefoxTrust(store: CFPreferencesPolicyStore())
        try firefox.uninstall()
        print("state: \(try firefox.state())")

    case "permissions":
        let gate = PermissionGate(
            probe: SystemPermissionProbe(), runner: runner,
            protectedUser: rest.first ?? NSUserName())
        let snapshot = try gate.snapshot()
        let assessment = PermissionGate.assess(snapshot)

        print("protection: \(assessment.level.rawValue)")
        for capability in Capability.allCases {
            print("  \(capability.rawValue): \(snapshot[capability].rawValue)")
        }
        print("  protected user is admin: \(snapshot.protectedUserIsAdmin)")
        print("  SIP: \(snapshot.sipEnabled ? "enabled" : "not fully enabled")")
        print("  local users: \(snapshot.localUsers.joined(separator: ", "))")
        print("  admin group: \(snapshot.adminGroupMembers.joined(separator: ", "))")
        print("  booted: \(snapshot.bootTime)")
        for weakness in assessment.weaknesses { print("  weakness: \(weakness)") }

        // TCC attributes a request to the *responsible* process, which for a binary started from
        // a shell is the terminal — so the three capability lines above describe the terminal's
        // grants, not the daemon's. Only the signals below them mean anything when run this way.
        print("\nnote: run from a shell, the capability states are the terminal's, not ours.")

    case "capture":
        try await runCapture()

    case "image-scan":
        guard rest.count >= 3, let sexyThreshold = Float(rest[1]), let explicitThreshold = Float(rest[2])
        else {
            fail("expected <model.mlmodelc> <sexy-threshold> <explicit-threshold> [size]")
        }
        runImageScan(
            modelPath: rest[0], sexyThreshold: sexyThreshold, explicitThreshold: explicitThreshold,
            size: rest.count > 3 ? Int(rest[3]) ?? 512 : 512)

    case "ax-text":
        runAXText(
            delay: rest.first.flatMap(TimeInterval.init) ?? 3,
            manualAccessibility: !rest.contains("no-manual"))

    case "bundle":
        guard let outputDirectory = rest.first else { fail("expected <output-dir> [identity]") }
        guard let executable = Bundle.main.executableURL else { fail("cannot locate own binary") }
        let flavor = ProcessInfo.processInfo.environment["HOLY_BLOCKER_BUNDLE_FLAVOR"]
        guard let identity = BundleIdentity.forFlavor(flavor) else {
            fail("HOLY_BLOCKER_BUNDLE_FLAVOR must be release or development")
        }
#if HOLY_BLOCKER_DEV_BUILD
        guard identity == .development else {
            fail("this binary carries the development kill switch and cannot be bundled as release")
        }
#endif
        let root = URL(fileURLWithPath: outputDirectory)
            .appendingPathComponent(identity.bundleFileName)

        // The UniFFI dylib the daemon links. `rest[2]` is where scripts/build-ffi.sh staged it;
        // a missing one is reported rather than skipped silently, since the bundle would assemble
        // and sign perfectly and then die at the first policy call.
        let libraryDirectory = rest.count > 2 ? URL(fileURLWithPath: rest[2]) : nil
        var libraries: [URL] = []
        for name in AppBundle.embeddedLibraryNames {
            guard let candidate = libraryDirectory?.appendingPathComponent(name),
                FileManager.default.fileExists(atPath: candidate.path)
            else {
                print("warning: \(name) not found — run scripts/build-ffi.sh before bundling")
                continue
            }
            libraries.append(candidate)
        }

        // The classifier model, as scripts/bundle.sh stages it in `rest[3]`. Absent, the daemon
        // runs its text path and reports the image path as off.
        var resources: [URL] = []
        let modelStaging = rest.count > 3 ? URL(fileURLWithPath: rest[3]) : nil
        if let modelStaging, FileManager.default.fileExists(atPath: modelStaging.path) {
            resources = try ImageModel.bundleResources(from: modelStaging)
        } else {
            print("warning: no classifier model — image scanning disabled")
        }

        try AppBundle.assemble(
            at: root, identity: identity, executable: executable, libraries: libraries,
            resources: resources)

        let layout = AppBundle.layout(root: root, identity: identity)
        if rest.count > 5 {
            try ProxyBlocklist.stage(
                artifactDirectory: URL(fileURLWithPath: rest[4]),
                keyDirectory: URL(fileURLWithPath: rest[5]), into: layout.resources)
        } else if ProxyBlocklistPolicy(environment: ProcessInfo.processInfo.environment) == .required {
            try? FileManager.default.removeItem(at: root)
            fail(
                "no domain blocklist given; pass <blocklist-dir> <blocklist-key-dir> "
                    + "(\(ProxyBlocklistPolicy.allowMissingVariable)=1 allows a development bundle)")
        } else {
            print("warning: no domain blocklist given — the proxy will not start without the override")
        }
        // Ad-hoc by default so the bundle is runnable with no certificate — but ad-hoc is exactly
        // the identity that does not survive a rebuild, so say so rather than leave it implied.
        let signingIdentity = rest.count > 1 ? rest[1] : "-"
        guard identity.permitsSigning(with: signingIdentity) else {
            try? FileManager.default.removeItem(at: root)
            fail(
                identity == .development
                    ? "the development bundle may only be signed ad-hoc or with \(BundleIdentity.developmentSigningIdentity)"
                    : "the release bundle must not be signed with \(BundleIdentity.developmentSigningIdentity)")
        }
        try CodeSigning(runner: runner).sign(
            bundle: root, identity: signingIdentity,
            nestedCode: try AppBundle.nestedCode(in: layout))

        let applied = try CodeSigning(runner: runner).identity(of: root)
        print("assembled \(root.path)")
        print("signature: \(applied)")
        if !applied.isStable {
            print("warning: TCC grants made against this bundle die on the next build")
        }

    case "bundle-status":
        // Run as a bare binary this reports no identifier at all, which is the point: that is the
        // state in which every grant is keyed to a cdhash that changes on each build.
        print("bundle: \(Bundle.main.bundleURL.path)")
        print("identifier: \(Bundle.main.bundleIdentifier ?? "none — not running from a bundle")")
        let signature = try CodeSigning(runner: runner).identity(of: CodeSigning.currentCodePath)
        print("signature: \(signature)")
        print("grants survive a rebuild: \(signature.isStable)")
        let check = runningIdentity.signingCheck(of: signature)
        if case .foreign(let authority) = check {
            print("signing leaf: \(authority) is not this bundle's identity")
            exit(1)
        }
        if !runningIdentity.accepts(check) {
            print("signing: \(check) is not acceptable for this bundle")
            exit(1)
        }
        if case .signed = signature {
            let listing = try runner.run(
                SystemTool.security, ["find-identity", "-p", "codesigning"]
            ).standardOutput
            let leaf = try CodeSigning(runner: runner).leafFingerprint(
                of: CodeSigning.currentCodePath)
            if !SigningIdentities.leafMatches(runningIdentity, fingerprint: leaf, listing: listing) {
                print("signing leaf: certificate \(leaf) is not the keychain's identity for this bundle")
                exit(1)
            }
        }
        switch try SigningIdentities.inspect(runner: runner) {
        case .distinct: print("release and development identities: distinct")
        case .same:
            print("release and development identities: SAME certificate")
            exit(1)
        case .missing(let names):
            print("release and development identities: missing \(names.joined(separator: ", "))")
            exit(1)
        }

    case "launchd-plist":
        guard let half = rest.first else { fail("expected <daemon|agent>") }
        let executable = URL(fileURLWithPath: runningIdentity.installPath)
            .appendingPathComponent("Contents/MacOS/\(runningIdentity.executableName)")
        let job: LaunchdJob
        switch half {
        case "daemon":
            job = LaunchdJob.daemon(
                label: runningIdentity.daemonLabel, executable: executable,
                arguments: ["run", "/usr/local/bin/mitm-proxy", runningIdentity.stateDirectoryPath],
                logPath: URL(fileURLWithPath: "/var/log/\(runningIdentity.daemonLogName)"))
        case "agent":
            // A development build reads threshold overrides from its environment, and a
            // LaunchAgent's environment comes from its plist, so bake in what is set here.
            var agentEnvironment: [String: String] = [:]
            for name in ["HOLY_BLOCKER_IMAGE_THRESHOLD", "HOLY_BLOCKER_IMAGE_SEXY_THRESHOLD"] {
                if let value = ProcessInfo.processInfo.environment[name] {
                    agentEnvironment[name] = value
                }
            }
            job = LaunchdJob.agent(
                label: runningIdentity.agentLabel, executable: executable, arguments: ["agent"],
                home: FileManager.default.homeDirectoryForCurrentUser, uid: getuid(),
                logPath: FileManager.default.homeDirectoryForCurrentUser
                    .appendingPathComponent("Library/Logs/\(runningIdentity.agentLogName)"),
                environment: agentEnvironment)
        default:
            fail("expected <daemon|agent>")
        }
        print("# install at: \(job.installPath.path)")
        print("# load with:  launchctl bootstrap \(job.domainTarget) \(job.installPath.path)")
        print("# unload:     launchctl bootout \(job.serviceTarget)")
        print(String(decoding: try job.plist(), as: UTF8.self))

    case "agent":
        let tryImage = rest == ["--try-image"]
        guard !tryImage || isDevelopmentBuild else {
            fail("--try-image needs a development build")
        }
        try await runAgent(tryImage: tryImage)

#if HOLY_BLOCKER_DEV_BUILD
    case "dev-kill-switch":
        let outcomes = try DevKillSwitch.engage(
            identity: runningIdentity, uid: getuid(), runner: runner)
        for (target, outcome) in zip(
            try DevKillSwitch.targets(for: runningIdentity, uid: getuid()), outcomes)
        {
            print("\(target): exit \(outcome.exitCode)")
        }
        exit(outcomes.allSatisfy { $0.exitCode == 0 } ? 0 : 1)
#endif

    case "overlay":
        runOverlay(
            seconds: rest.first.flatMap(Double.init) ?? 5,
            passive: rest.contains("passive"))

    case "run":
        guard rest.count == 2 else { fail("expected <proxy-binary> <proxy-working-dir>") }
        try runSupervisor(
            binary: URL(fileURLWithPath: rest[0]),
            workingDirectory: URL(fileURLWithPath: rest[1]))

    default:
        print(usage)
        exit(2)
    }
} catch {
    fail("\(command) failed: \(error)")
}
