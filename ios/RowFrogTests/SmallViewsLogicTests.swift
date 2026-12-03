import Accessibility
import CoreLocation
import XCTest

@testable import RowFrog

/// The small logic files that had no test of their own (combined test plan row 19): what
/// VoiceOver reads for a chart, matching a club's Apple Maps place, the route pins and when
/// the app may turn sideways.
@MainActor
final class SmallViewsLogicTests: XCTestCase {
    func testAChartReadsAsOneSeriesPerLineInItsUnit() {
        let start = Date(timeIntervalSince1970: 1_800_000_000)
        let chart = ChartDescription(
            title: "Wind", unit: "m/s",
            series: [
                .init(name: "Wind", points: [(start, 2), (start.addingTimeInterval(3600), 4.25)]),
                .init(name: "Rain", points: [(start, 0)], continuous: false),
            ], summary: "Light wind")
        let descriptor = chart.makeChartDescriptor()
        XCTAssertEqual(descriptor.title, "Wind")
        XCTAssertEqual(descriptor.summary, "Light wind")
        XCTAssertEqual(descriptor.series.map(\.name), ["Wind", "Rain"])
        XCTAssertEqual(descriptor.series.map(\.isContinuous), [true, false])
        XCTAssertEqual(descriptor.series[0].dataPoints.count, 2)
        let x = descriptor.xAxis as? AXNumericDataAxisDescriptor
        XCTAssertEqual(x?.range, start.timeIntervalSince1970...start.timeIntervalSince1970 + 3600)
        // Optional in newer SDKs; this cast compiles either way.
        let y = descriptor.yAxis as AXNumericDataAxisDescriptor?
        XCTAssertEqual(y?.range, 0...4.25)
        XCTAssertEqual(y?.valueDescriptionProvider(4.25), Format.number(4.25, digits: 1) + " m/s")
    }

    func testAChartWithOnePointStillHasAnAxisToPlay() {
        let at = Date(timeIntervalSince1970: 1_800_000_000)
        let descriptor = ChartDescription(title: "Rain", unit: "", series: [.init(name: "Rain", points: [(at, 3)])], digits: 0)
            .makeChartDescriptor()
        let y = descriptor.yAxis as AXNumericDataAxisDescriptor?
        XCTAssertEqual(y?.range, 3...4)
        XCTAssertEqual(y?.valueDescriptionProvider(3), Format.number(3, digits: 0), "no unit, no space")
        XCTAssertEqual((descriptor.xAxis as? AXNumericDataAxisDescriptor)?.range.upperBound, at.timeIntervalSince1970 + 1)
    }

    func testClubNamesMatchWithoutTheirLegalForm() {
        XCTAssertTrue(ClubPlaces.namesMatch("Münchener Ruder-Club v. 1880 e.V.", "Münchener Ruder-Club von 1880 e.V."))
        XCTAssertTrue(ClubPlaces.namesMatch("Münchener Ruder Club 1880", "Münchener Ruder-Club von 1880"), "upper case, hyphens and \"von\" aside")
        XCTAssertTrue(ClubPlaces.namesMatch("MÜNCHENER RUDER-CLUB", "Münchener Ruder-Club von 1880 e.V."), "most of the shorter name is enough")
        XCTAssertTrue(ClubPlaces.namesMatch("Tutzinger Ruderverein", "Tutzinger Ruderverein e.V."))
        XCTAssertFalse(ClubPlaces.namesMatch("Seehotel Tutzing", "Tutzinger Ruderverein"))
        XCTAssertFalse(ClubPlaces.namesMatch("e.V.", "Club"), "nothing left to compare")
    }

    func testAKeptPlaceIsReusedFor30Days() {
        let key = "RWClubPlaces"
        let kept = UserDefaults.standard.object(forKey: key)
        defer { UserDefaults.standard.set(kept, forKey: key) }
        let now = Date.now.timeIntervalSince1970
        UserDefaults.standard.set(
            [
                "found": ["checked": now - 3600, "name": "MRC", "at": [47.99, 11.34]],
                "none": ["checked": now - 3600],
                "old": ["checked": now - 31 * 86_400],
                "before-positions": ["checked": now - 3600, "name": "MRC"],
            ], forKey: key)
        XCTAssertEqual(ClubPlaces.savedLocation(forID: "found")?.latitude, 47.99)
        XCTAssertNil(ClubPlaces.savedLocation(forID: "none"))
        XCTAssertTrue(ClubPlaces.lookedUpRecently(forID: "found"))
        XCTAssertTrue(ClubPlaces.lookedUpRecently(forID: "none"), "found nothing counts as looked up")
        XCTAssertFalse(ClubPlaces.lookedUpRecently(forID: "old"))
        XCTAssertFalse(ClubPlaces.lookedUpRecently(forID: "before-positions"), "found before positions were kept: looked up again")
        XCTAssertFalse(ClubPlaces.lookedUpRecently(forID: "never"))
    }

    func testRoutePinsAreSmallerAtTheStart() {
        let start = RoutePin()
        start.isStart = true
        let turn = RoutePin()
        turn.index = 3
        XCTAssertEqual(RoutePinImage.make(start).size, CGSize(width: 22, height: 22))
        XCTAssertEqual(RoutePinImage.make(turn).size, CGSize(width: 24, height: 24))
        turn.isSelected = true
        XCTAssertEqual(RoutePinImage.make(turn, dark: true).size, CGSize(width: 24, height: 24))
    }

    func testTheAppTurnsSidewaysOnlyWithLandscapeOn() {
        if Orientation.isPad {
            XCTAssertEqual(Orientation.allowed, .all, "iPadOS ignores the lock in a resizable window")
        } else {
            XCTAssertEqual(Orientation.allowed, AppSettings.shared.activeAllowsLandscape ? .allButUpsideDown : .portrait)
        }
    }
}
