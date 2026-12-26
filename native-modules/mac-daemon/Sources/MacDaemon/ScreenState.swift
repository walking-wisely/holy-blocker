import Foundation

/// What the session and the display say about whether there is a screen to scan.
public struct ScreenState: Equatable, Sendable {
    public enum Event: Sendable {
        case displaySlept, displayWoke
        case screenLocked, screenUnlocked
        case sessionResigned, sessionActivated
    }

    private var displayAsleep = false
    private var screenLocked = false
    private var sessionInactive = false

    public init() {}

    public mutating func receive(_ event: Event) {
        switch event {
        case .displaySlept: displayAsleep = true
        case .displayWoke: displayAsleep = false
        case .screenLocked: screenLocked = true
        case .screenUnlocked: screenLocked = false
        case .sessionResigned: sessionInactive = true
        case .sessionActivated: sessionInactive = false
        }
    }

    public var eligibility: SurfaceEligibility {
        SurfaceEligibility(
            displayAsleep: displayAsleep, sessionLocked: screenLocked || sessionInactive)
    }
}
