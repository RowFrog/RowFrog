import Foundation

/// The pages before the app itself: the safety notice until it is accepted, the
/// tour once, then What's new once after an update, driven by the chart
/// Charts/first-start.json, which the website reads too (decision 0084).
/// testdata/states/first-start.json holds the cases both run.
struct FirstStartGate {
    static let chart = Statechart.load("first-start")
    static let guardNames: Set<String> = ["safetyNeeded", "tourNeeded", "whatsNewReady"]
    static let actionNames: Set<String> = ["acceptSafety", "markTourSeen", "markWhatsNewSeen"]

    enum Page: String { case safety, tour, whatsNew, open }

    let chart: Statechart
    private(set) var state: [String]

    init(chart: Statechart = FirstStartGate.chart) {
        self.chart = chart
        state = chart.initial
    }

    /// The page to show; "checking" never stays, since landing there sends CHECK.
    var page: Page { Page(rawValue: state.last ?? "") ?? .open }

    /// Runs `event` through the chart: `allowed` answers the guards from what is
    /// stored, `perform` runs the actions. Landing on "checking" sends CHECK at
    /// once. False when nothing takes the event.
    @discardableResult
    mutating func send(_ event: String, allowed: (String) -> Bool, perform: (String) -> Void) -> Bool {
        guard let step = chart.transition(from: state, on: event, allowed: allowed) else { return false }
        state = step.state
        step.actions.forEach(perform)
        if state == ["checking"] { send("CHECK", allowed: allowed, perform: perform) }
        return true
    }
}

extension FirstStartGate {
    /// The app's guards, from what the phone has stored; `hasClubs` because What's
    /// new waits for a club to show.
    static func allows(_ name: String, hasClubs: Bool) -> Bool {
        switch name {
        case "safetyNeeded": return SafetyNotice.needsAcceptance
        case "tourNeeded": return !Tutorial.seen
        case "whatsNewReady": return WhatsNew.needsShowing && hasClubs
        default: preconditionFailure("first start: no guard \(name)")
        }
    }

    /// The app's actions. The safety notice stores its acceptance itself
    /// (SafetyNoticeView), so acceptSafety has nothing left to do here.
    static func perform(_ name: String) {
        switch name {
        case "acceptSafety": break
        case "markTourSeen": Tutorial.markSeen()
        case "markWhatsNewSeen": WhatsNew.markSeen()
        default: preconditionFailure("first start: no action \(name)")
        }
    }
}
