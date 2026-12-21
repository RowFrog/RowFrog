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
        app.launchEnvironment[UITestQuit.key] = "1"
        return app
    }
}

/// Ends a tap test with the app closed, so the next test's launch need not stop it.
///
/// `launch()` stops an app left running and gives up after 60 s ("Failed to terminate"). On the CI
/// runner the app sometimes took 12 to 30 s to stop and XCTest saw it gone 45 to 50 s later still,
/// so the next test failed though the app had quit (PR 1043, 20-21 Dec 2026; probes #1054, #1055:
/// the same slow stops on main). Here the app goes to the Home Screen, quits on its own there
/// (RootView, Debug builds with UITestQuit.key set) and the test waits up to 150 s for XCTest to
/// see it gone. A slow stop then costs time, not the next test.
enum UITestQuit {
    static let key = "RW_UI_TEST_QUIT_WHEN_HIDDEN"
    static let wait: TimeInterval = 150

    static func closeApp() {
        let app = XCUIApplication()
        guard app.state != .notRunning else { return }
        XCUIDevice.shared.press(.home)
        let started = Date()
        let gone = app.wait(for: .notRunning, timeout: wait)
        print(String(format: "App closed for the next test: %@ after %.1f s", gone ? "gone" : "still running", Date().timeIntervalSince(started)))
    }
}
