import XCTest

/// PROBE ONLY (branch claude/tour-hang-probe, never merged): the step both tour tests time out on
/// (TapTests.swift:237, Nov 2026): tap the home base search, wait for the keyboard, type. No club is
/// picked, so no forecast is fetched. Run with -test-iterations to measure how often it hangs.
final class TourKeyboardProbe: XCTestCase {
    override func setUp() { continueAfterFailure = false }

    func testSearchGetsTheKeyboard() {
        let app = XCUIApplication()
        app.launchArguments = [
            "-RWFreshStart", "YES", "-RWSafetyAccepted", "YES", "-RWNoTips", "YES",
            "-RWAPIBaseURL", "https://api.rowfrog.com/v1",
            "-RWLanguage", "en", "-RWTutorialPage", "1",
        ]
        // Probe 7: do not mirror the app's log to the terminal (probe 6: stdout/stderr = /dev/ttys001,
        // OS_ACTIVITY_DT_MODE=YES, main thread waiting in writev).
        app.launchEnvironment["OS_ACTIVITY_DT_MODE"] = "NO"
        app.launchEnvironment["OS_ACTIVITY_MODE"] = "disable"
        app.launch()
        let springboard = XCUIApplication(bundleIdentifier: "com.apple.springboard")
        let no = springboard.buttons.matching(NSPredicate(format: "label BEGINSWITH 'Don'")).firstMatch
        if no.waitForExistence(timeout: 30) { no.tap() }
        let search = app.textFields["tour-search-1"]
        XCTAssertTrue(search.waitForExistence(timeout: 30))
        let start = Date()
        search.tap()
        let tapped = Date().timeIntervalSince(start)
        let keyboard = app.keyboards.firstMatch.waitForExistence(timeout: 20)
        let total = Date().timeIntervalSince(start)
        print("PROBE tap=\(String(format: "%.1f", tapped))s keyboard=\(keyboard) total=\(String(format: "%.1f", total))s")
        let shot = XCTAttachment(screenshot: XCUIScreen.main.screenshot())
        shot.name = "after-tap"; shot.lifetime = .keepAlways; add(shot)
        XCTAssertTrue(keyboard, "No keyboard 20 s after tapping the search")
        search.typeText("MRC")
        // Second focus in the same app: dismiss by dragging the list, tap again.
        app.swipeDown()
        _ = app.keyboards.firstMatch.waitForNonExistence(timeout: 10)
        let again = Date()
        search.tap()
        let tapped2 = Date().timeIntervalSince(again)
        let keyboard2 = app.keyboards.firstMatch.waitForExistence(timeout: 20)
        print("PROBE2 tap=\(String(format: "%.1f", tapped2))s keyboard=\(keyboard2)")
    }
}
