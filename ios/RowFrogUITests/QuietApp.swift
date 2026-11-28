import XCTest

extension XCUIApplication {
    /// The app as the UI tests launch it: without its log copied to the test terminal.
    ///
    /// Xcode starts the app with OS_ACTIVITY_DT_MODE=YES, so every log line, XCTest's own lookups
    /// inside the app included, is also written to a terminal device. On a freshly started CI
    /// simulator that write waits, and the app's main thread with it. The first tap on the tour
    /// search then took 15 to 39 s and the lookups after it timed out (TapTests.swift:237,
    /// 27 + 28 Nov 2026). With the copy switched off the app never waited in that write and the
    /// first tap took 5 to 6 s (probes on branch claude/tour-hang-probe, 28 Nov 2026).
    /// The log itself is not needed by any test.
    static func quiet() -> XCUIApplication {
        let app = XCUIApplication()
        app.launchEnvironment["OS_ACTIVITY_DT_MODE"] = "NO"
        app.launchEnvironment["OS_ACTIVITY_MODE"] = "disable"
        return app
    }
}
