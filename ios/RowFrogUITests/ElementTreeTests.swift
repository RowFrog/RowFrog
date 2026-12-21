import XCTest

/// How big the club page's element tree is (combined test plan row 8). On the Intel runners
/// XCTest gives up reading the whole tree ("Timed out while evaluating UI query"), so the
/// tap tests fail before any of their own waits. This test reads the tree once, prints which
/// parts of the page hold the most elements and fails when the page grows past its limit.
/// On 4 Dec 2026 the page with every tile open had 555 to 561 elements (read in 1.7 s on the
/// newest Xcode, 3.6 s on Xcode 26 and 16.8 s on iOS 18), and the Xcode 26 job's audit of it ran
/// out of time three times. Each of the 48-hour table's rows still held its ten texts and icons;
/// with one sentence per row (HourRow's accessibility representation) the page has 357 to 362.
/// The limit leaves about a fifth for growth, so a card that adds many elements shows here first.
final class ElementTreeTests: XCTestCase {
    override func setUp() {
        continueAfterFailure = false
    }

    override func tearDown() {
        UITestQuit.closeApp()
    }

    func testClubPageElementTreeStaysSmall() throws {
        let app = XCUIApplication.quiet()
        app.launchArguments = [
            "-RWSavedClubs", "(mrc-1880)", "-RWHomeClub", "mrc-1880",
            "-RWTutorialSeen", "YES", "-RWNoTips", "YES",
            "-RWSafetyAccepted", "YES", "-RWWhatsNewSeen", "1000",
            "-RWOpenClub", "mrc-1880", "-RWTopTileOpen", "YES",
            "-RWBackground", "sample:alpine-lake", "-RWTileStyle", "frosted",
            "-RWAPIBaseURL", "https://api.rowfrog.com/v1",
            "-RWLanguage", "en",
        ]
        app.launch()
        XCTAssertTrue(app.buttons["condition-wind"].waitForExistence(timeout: 180), "No wind tile: the forecast did not load")
        let updating = app.staticTexts["Updating…"]
        let gone = XCTNSPredicateExpectation(predicate: NSPredicate(format: "exists == false"), object: updating)
        _ = XCTWaiter().wait(for: [gone], timeout: 60)

        let started = Date()
        let root = try app.snapshot()
        let seconds = Date().timeIntervalSince(started)

        // Each element counts towards the nearest element above it (or itself) that has an
        // identifier, so the table names the cards and tiles that hold the most.
        var total = 0
        var byPart: [String: Int] = [:]
        var byType: [String: Int] = [:]
        var stack: [(XCUIElementSnapshot, String)] = [(root, "(no identifier)")]
        while let item = stack.popLast() {
            let (node, part) = item
            total += 1
            let here = node.identifier.isEmpty ? part : node.identifier
            byPart[here, default: 0] += 1
            byType["\(node.elementType.rawValue)", default: 0] += 1
            stack.append(contentsOf: node.children.map { ($0, here) })
        }
        // The outline of the page: every element holding 4 or more, indented by depth.
        func size(_ node: XCUIElementSnapshot) -> Int { 1 + node.children.reduce(0) { $0 + size($1) } }
        var outline: [String] = []
        func walk(_ node: XCUIElementSnapshot, _ depth: Int) {
            let count = size(node)
            guard count >= 4 else { return }
            let name = node.identifier.isEmpty ? String(node.label.prefix(40)) : node.identifier
            outline.append(String(repeating: "  ", count: depth) + "\(count) type \(node.elementType.rawValue) \(name)")
            node.children.forEach { walk($0, depth + 1) }
        }
        walk(root, 0)
        let top = byPart.sorted { $0.value > $1.value }.prefix(40).map { "\($0.value)\t\($0.key)" }
        let types = byType.sorted { $0.value > $1.value }.map { "type \($0.key): \($0.value)" }
        let head = "Club page element tree: \(total) elements, read in \(String(format: "%.1f", seconds)) s"
        let report = ([head, ""] + top + [""] + types + [""] + outline).joined(separator: "\n")
        print(report)
        let attachment = XCTAttachment(string: report)
        attachment.name = "club-page-element-tree"
        attachment.lifetime = .keepAlways
        add(attachment)
        XCTAssertLessThan(total, 450, report)
    }
}
