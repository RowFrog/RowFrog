import XCTest

/// Screenshots from a plan file, for the weekly screenshot set on the Mac (owner, 21 Dec 2026).
/// The UI test turns the device by code (`XCUIDevice.shared.orientation`), so sideways shots of the
/// app and of Mobile Safari need no Simulator window. Without `RW_SHOT_PLAN` (CI, normal test runs)
/// it is skipped. Run it with `TEST_RUNNER_RW_SHOT_PLAN=<plan.json> xcodebuild test-without-building
/// -only-testing:RowFrogUITests/ShotPlanTests` (see "Screenshot matrix" in docs/handbook.md).
final class ShotPlanTests: XCTestCase {
    /// One picture: the app with launch arguments, or Mobile Safari with a URL.
    struct Shot: Decodable {
        let name: String
        let safari: Bool?
        let args: [String]?
        let url: String?
        let wait: Double?
    }

    /// `orientation` is `landscape` or `portrait`; pictures go to `out/<name>.png`.
    struct Plan: Decodable {
        let orientation: String
        let out: String
        let items: [Shot]
    }

    func testShotsFromPlan() throws {
        guard let path = ProcessInfo.processInfo.environment["RW_SHOT_PLAN"] else {
            throw XCTSkip("No RW_SHOT_PLAN: screenshots only on request")
        }
        let plan = try JSONDecoder().decode(Plan.self, from: Data(contentsOf: URL(fileURLWithPath: path)))
        let turn: UIDeviceOrientation = plan.orientation == "landscape" ? .landscapeLeft : .portrait
        defer { XCUIDevice.shared.orientation = .portrait }
        for shot in plan.items {
            XCUIDevice.shared.orientation = turn
            launch(shot)
            XCUIDevice.shared.orientation = turn
            _ = XCTWaiter.wait(for: [XCTestExpectation(description: "settle")], timeout: shot.wait ?? 8)
            let file = URL(fileURLWithPath: plan.out).appendingPathComponent(shot.name + ".png")
            try XCUIScreen.main.screenshot().pngRepresentation.write(to: file)
        }
    }

    private func launch(_ shot: Shot) {
        if shot.safari == true, let link = shot.url.flatMap(URL.init(string:)) {
            let safari = XCUIApplication(bundleIdentifier: "com.apple.mobilesafari")
            safari.terminate()
            safari.launch()
            safari.open(link)
        } else {
            let app = XCUIApplication()
            app.terminate()
            app.launchArguments = shot.args ?? []
            app.launchEnvironment = ["TZ": "Europe/Berlin"]
            app.launch()
        }
    }
}
