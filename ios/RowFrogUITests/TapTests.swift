import XCTest

/// Taps the app as a rower would. The unit tests check the logic and the
/// screenshots the looks; neither notices a view that takes the taps meant
/// for the cards around it, as the frosted cards' picture did after #220.
final class TapTests: XCTestCase {
    override func setUp() {
        continueAfterFailure = false
    }

    override func tearDown() {
        UITestQuit.closeApp()
    }

    /// MRC 1880's page, as the only club, over a background picture with
    /// frosted cards, with the published forecasts (the Debug build otherwise asks the backend on the Mac).
    private func launchClubPage(_ extra: [String] = []) -> XCUIApplication {
        let app = XCUIApplication.quiet()
        app.launchArguments =
            [
                // MRC 1880 alone: with the demo's three clubs the pages beside it
                // made the page's accessibility tree too big to read in time on CI.
                "-RWSavedClubs", "(mrc-1880)", "-RWHomeClub", "mrc-1880",
                "-RWTutorialSeen", "YES", "-RWNoTips", "YES",
                "-RWSafetyAccepted", "YES", "-RWWhatsNewSeen", "1000",
                "-RWOpenClub", "mrc-1880",
                "-RWBackground", "sample:alpine-lake", "-RWTileStyle", "frosted",
                "-RWAPIBaseURL", "https://api.rowfrog.com/v1",
                "-RWLanguage", "en",
            ] + extra
        app.launch()
        return app
    }

    /// Waits up to `timeout` for `element`, the page's forecast having loaded. On the Intel runners the
    /// download from api.rowfrog.com now and then drops and the page shows "No forecast" with
    /// Try again (CI on 15 Nov 2026: a different test each run); a rower taps it, so this does too,
    /// up to three times.
    private func waitForForecast(_ element: XCUIElement, in app: XCUIApplication, timeout: TimeInterval = 180) -> Bool {
        let end = Date().addingTimeInterval(timeout)
        var retries = 0
        while Date() < end {
            if element.waitForExistence(timeout: 5) {
                // The forecast kept from the last run shows at once with "Updating…"
                // (decision 0044); the page moves up when that line goes, which
                // can make a tap miss, so the new forecast is waited for too.
                let updating = app.staticTexts["Updating…"]
                let gone = NSPredicate(format: "exists == false")
                _ = XCTWaiter().wait(for: [XCTNSPredicateExpectation(predicate: gone, object: updating)], timeout: max(1, end.timeIntervalSinceNow))
                return true
            }
            let again = app.buttons["Try again"]
            if retries < 3, again.exists, again.isHittable {
                again.tap()
                retries += 1
            }
        }
        return element.exists
    }

    /// Current conditions sits inside the top tile: its grip opens the tiles,
    /// and a tile opens its detail view (no card below covers it).
    func testConditionTileOpensItsDetailView() {
        let app = launchClubPage()
        let grip = app.buttons["top-tile-handle"]
        // The page waits for the published forecast. On the Intel runners of the
        // information-only jobs that took more than 60 s three times (#246, #272),
        // with the spinner still showing, so the wait is long; a fast run is no slower.
        XCTAssertTrue(waitForForecast(grip, in: app), "No All values grip; the page shows:\n\(app.debugDescription)")
        grip.tap()
        let tile = app.buttons["condition-wind"]
        XCTAssertTrue(tile.waitForExistence(timeout: 30), "The grip did not open the tiles; the page shows:\n\(app.debugDescription)")
        tile.tap()
        XCTAssertTrue(
            app.descendants(matching: .any)["condition-detail"].waitForExistence(timeout: 30),
            "Tapping the wind tile opened nothing; the page shows:\n\(app.debugDescription)")
    }

    /// The first start of a new install: the safety notice, the tour with the
    /// home base picked by search, then the home base's page.
    func testFirstStartLeadsToTheHomeBasePage() {
        let app = XCUIApplication.quiet()
        app.launchArguments = [
            "-RWFreshStart", "YES", "-RWNoTips", "YES",
            "-RWAPIBaseURL", "https://api.rowfrog.com/v1",
            "-RWLanguage", "en",
        ]
        app.launch()

        // The safety notice: agreeing needs the tick, the tick needs reading to the end.
        let agree = app.buttons["safety-agree"]
        XCTAssertTrue(agree.waitForExistence(timeout: 30), "No safety notice; the app shows:\n\(app.debugDescription)")
        XCTAssertFalse(agree.isEnabled, "Agree works before the notice was read")
        let tick = app.buttons["safety-tick"]
        for _ in 0..<15 where !tick.isEnabled { app.swipeUp() }
        XCTAssertTrue(tick.isEnabled, "Scrolling to the end did not enable the tick; the app shows:\n\(app.debugDescription)")
        tick.tap()
        XCTAssertTrue(agree.isEnabled, "The tick did not enable Agree")
        agree.tap()

        // The tour: welcome, then the home base, which needs a club before Next works.
        let next = app.buttons["tour-next"]
        XCTAssertTrue(next.waitForExistence(timeout: 30), "No tour after the safety notice; the app shows:\n\(app.debugDescription)")
        next.tap()
        answerLocationQuestion()
        let search = app.textFields["tour-search-1"]
        XCTAssertTrue(search.waitForExistence(timeout: 30), "No home base search; the app shows:\n\(app.debugDescription)")
        XCTAssertFalse(next.isEnabled, "Next works without a home base")
        // Skip stays on every page of the tour (owner, 4 Dec 2026); here it waits for the home base.
        let skip = app.buttons["tour-skip"]
        XCTAssertTrue(skip.exists, "No Skip on the home base page; the app shows:\n\(app.debugDescription)")
        XCTAssertFalse(skip.isEnabled, "Skip works without a home base")
        type("MRC 1880", into: search, in: app)
        let club = app.buttons["tour-club-1-mrc-1880"]
        // The club list comes from the backend.
        XCTAssertTrue(club.waitForExistence(timeout: 60), "MRC 1880 not found by search; the app shows:\n\(app.debugDescription)")
        club.tap()
        XCTAssertTrue(next.isEnabled, "Picking the home base did not enable Next")
        XCTAssertTrue(skip.exists && skip.isEnabled, "Skip went away or stayed off once the home base was picked")
        // Each Next waits for its page, read from the dots ("Page 3 of 12"). On the iOS 18 job the
        // tour twice ended after these two taps (21 Nov 2026); the pages seen say where it went.
        let dots = app.descendants(matching: .any)["tour-dots"]
        var seen = [tourPage(dots)]
        for target in ["Page 3 of", "Page 4 of"] {
            next.tap()
            let arrived = NSPredicate(format: "value BEGINSWITH %@", target)
            let ok = XCTWaiter().wait(for: [expectation(for: arrived, evaluatedWith: dots)], timeout: 15) == .completed
            seen.append(tourPage(dots))
            XCTAssertTrue(ok, "Next did not go to \(target) (pages seen: \(seen)); the app shows:\n\(app.debugDescription)")
            if !ok { return }
        }
        // More clubs is optional; the page after it can be skipped.
        XCTAssertTrue(
            skip.waitForExistence(timeout: 30) && skip.isEnabled, "No Skip after the club pages (pages seen: \(seen)); the app shows:\n\(app.debugDescription)")
        skip.tap()

        // The home base's page, with its forecast (see the wait in the test above).
        XCTAssertTrue(
            waitForForecast(app.buttons["top-tile-handle"], in: app),
            "The home base's page did not show; the app shows:\n\(app.debugDescription)")
    }

    /// The tour fits the screen both ways (owner's pick A + C, 17 Nov 2026): Next stays in sight, and
    /// turning the device keeps the page, the search and the club picked.
    func testTourKeepsItsPageAndNextWhenTurned() {
        let app = XCUIApplication.quiet()
        app.launchArguments = [
            "-RWFreshStart", "YES", "-RWSafetyAccepted", "YES", "-RWNoTips", "YES",
            "-RWAPIBaseURL", "https://api.rowfrog.com/v1",
            "-RWLanguage", "en", "-RWTutorialPage", "1",
        ]
        app.launch()
        defer { XCUIDevice.shared.orientation = .portrait }
        answerLocationQuestion()
        let next = app.buttons["tour-next"]
        let search = app.textFields["tour-search-1"]
        XCTAssertTrue(search.waitForExistence(timeout: 30), "No home base search; the app shows:\n\(app.debugDescription)")
        type("MRC 1880", into: search, in: app)
        let club = app.buttons["tour-club-1-mrc-1880"]
        XCTAssertTrue(club.waitForExistence(timeout: 60), "MRC 1880 not found by search; the app shows:\n\(app.debugDescription)")
        club.tap()
        let window = app.windows.firstMatch
        for orientation in [UIDeviceOrientation.landscapeLeft, .portrait, .landscapeRight, .portrait] {
            XCUIDevice.shared.orientation = orientation
            // The turn animates; Next is then in the window, whole. (Frames only: isHittable is
            // unreliable just after a turn, with the keyboard's own window still around.)
            var inside = false
            for _ in 0..<20 where !inside {
                inside = next.waitForExistence(timeout: 2) && window.frame.contains(next.frame)
                if !inside { _ = XCTWaiter.wait(for: [XCTestExpectation(description: "turning")], timeout: 0.5) }
            }
            XCTAssertTrue(
                inside, "Next not in sight after turning to \(orientation.rawValue): \(next.frame) in \(window.frame); the app shows:\n\(app.debugDescription)")
            XCTAssertTrue(next.isEnabled, "The home base picked was lost on turning")
            XCTAssertEqual(search.value as? String, "MRC 1880", "The search was lost on turning")
        }
        // Typing in the search after the turns: this crashed the paged TabView on the iPad (20 Nov 2026).
        XCUIDevice.shared.orientation = .landscapeLeft
        XCUIDevice.shared.orientation = .portrait
        type(" ", into: search, in: app)
        XCTAssertTrue(next.waitForExistence(timeout: 10), "The tour went away after typing in the search; the app shows:\n\(app.debugDescription)")
        XCTAssertEqual(app.state, .runningForeground, "The app quit after typing in the search following a turn")
    }

    /// The settings and the club list open from a club page and close again.
    func testSettingsAndClubListOpenFromTheClubPage() {
        let app = launchClubPage()
        let settings = app.buttons["Settings"].firstMatch
        XCTAssertTrue(settings.waitForExistence(timeout: 30), "No settings button; the page shows:\n\(app.debugDescription)")
        settings.tap()
        XCTAssertTrue(
            app.navigationBars["Settings"].waitForExistence(timeout: 30),
            "Settings did not open; the app shows:\n\(app.debugDescription)")
        app.navigationBars["Settings"].buttons["close"].tap()
        XCTAssertTrue(app.navigationBars["Settings"].waitForNonExistence(timeout: 30), "Done did not close the settings")

        let list = app.buttons["All locations"]
        XCTAssertTrue(list.waitForExistence(timeout: 30), "No list button; the page shows:\n\(app.debugDescription)")
        list.tap()
        let row = app.buttons["list-club-mrc-1880"]
        XCTAssertTrue(row.waitForExistence(timeout: 30), "The list does not show MRC 1880; the app shows:\n\(app.debugDescription)")
        row.tap()
        XCTAssertTrue(row.waitForNonExistence(timeout: 30), "Picking the club did not close the list")
        XCTAssertTrue(app.buttons["Settings"].firstMatch.exists, "Not back on the club page")
    }

    /// Apple's accessibility audit of the club page: every control has a
    /// name VoiceOver can read, the right traits, a large enough tap area, and
    /// nothing that should be an element is hidden from VoiceOver. Contrast,
    /// clipped text and Dynamic Type are left out: they depend on the picture
    /// behind the cards and are checked on the screenshots instead.
    func testClubPagePassesTheAccessibilityAudit() throws {
        // Opened, so the audit sees the grip and every tile.
        let app = launchClubPage(["-RWTopTileOpen", "YES"])
        XCTAssertTrue(
            waitForForecast(app.buttons["condition-wind"], in: app),
            "No wind tile; the page shows:\n\(app.debugDescription)")
        // Small text links inside a card, known and kept on purpose: the
        // warnings line, the daylight line and Feels like are one text line
        // each, and a taller target would push the card apart. A new small
        // target fails.
        let smallOnPurpose = ["No DWD warning", "No official warning", "Feels like", "Rowing until", "Rowing again"]
        var issues: [String] = []
        // Without .elementDetection: it reads text off the screen picture and names
        // no element, so a finding can't be traced (it flagged text with nothing
        // to point at once the background picture was hidden from VoiceOver).
        try app.performAccessibilityAudit(for: [.sufficientElementDescription, .hitRegion, .trait]) { issue in
            if issue.auditType == .hitRegion, let label = issue.element?.label,
                smallOnPurpose.contains(where: { label.hasPrefix($0) })
            {
                return true
            }
            let element = issue.element.map { "\($0.elementType.rawValue) id='\($0.identifier)' label='\($0.label)' at \($0.frame)" } ?? "no element"
            issues.append("\(issue.auditType): \(issue.compactDescription) [\(element)]")
            return true  // collected, reported together below
        }
        XCTAssertTrue(
            issues.isEmpty,
            "Accessibility audit of the club page:\n" + issues.joined(separator: "\n")
                + "\n\nThe page shows:\n\(app.debugDescription)")
    }

    /// The tour page the dots show, or "no tour" once it is gone.
    private func tourPage(_ dots: XCUIElement) -> String {
        dots.exists ? (dots.value as? String ?? "?") : "no tour"
    }

    /// Taps the field and types once it has the keyboard. The location question can come
    /// late and take the keyboard away (newest Xcode, 17 Nov 2026); on 27 Nov the first-start
    /// test typed into a field without focus ("Neither element nor any descendant has keyboard
    /// focus", run 45990033848), so both tour tests wait for the keyboard before typing.
    private func type(_ text: String, into field: XCUIElement, in app: XCUIApplication) {
        field.tap()
        if !app.keyboards.firstMatch.waitForExistence(timeout: 5) {
            answerLocationQuestion()
            field.tap()
        }
        XCTAssertTrue(
            app.keyboards.firstMatch.waitForExistence(timeout: 10),
            "No keyboard after tapping \(field.identifier); the app shows:\n\(app.debugDescription)")
        // A keyboard on screen is not enough: right after the iPhone turns, the
        // tap can land before the field takes the keyboard, and typeText then
        // fails with "Neither element nor any descendant has keyboard focus"
        // (main, 6 Dec 2026). Wait for the field's own focus, tapping again once.
        if !hasFocus(field, within: 5) {
            field.tap()
        }
        XCTAssertTrue(hasFocus(field, within: 10), "\(field.identifier) has no keyboard focus; the app shows:\n\(app.debugDescription)")
        field.typeText(text)
    }

    private func hasFocus(_ field: XCUIElement, within seconds: TimeInterval) -> Bool {
        let focused = NSPredicate(format: "hasKeyboardFocus == true")
        return XCTWaiter.wait(for: [XCTNSPredicateExpectation(predicate: focused, object: field)], timeout: seconds) == .completed
    }

    /// The tour asks for the location on the home base page; the answer does
    /// not matter to the test, so it is no.
    private func answerLocationQuestion() {
        let springboard = XCUIApplication(bundleIdentifier: "com.apple.springboard")
        let no = springboard.buttons.matching(NSPredicate(format: "label BEGINSWITH 'Don'")).firstMatch
        if no.waitForExistence(timeout: 30) { no.tap() }
    }
}
