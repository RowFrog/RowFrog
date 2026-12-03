import TipKit
import XCTest

@testable import RowFrog

/// How the one-time tips are paced (TipPacing, ClubPageTip; owner, 12 Nov 2026; combined test
/// plan row 19). The website's pacing has the same rules (web/tests/tippacing.test.mjs).
@MainActor
final class TipPacingTests: XCTestCase {
    private let keys = [TipPacing.tourDayKey, TipPacing.offKey, DefaultsKey.clubTip, DefaultsKey.placeTip, DefaultsKey.riverTip,
                        DefaultsKey.nearbyTip, DefaultsKey.showTips, DefaultsKey.laterTips]
    private var kept: [String: Any] = [:]

    override func setUp() {
        super.setUp()
        for key in keys { kept[key] = UserDefaults.standard.object(forKey: key) }
        for key in keys { UserDefaults.standard.removeObject(forKey: key) }
    }

    override func tearDown() {
        for key in keys { UserDefaults.standard.set(kept[key], forKey: key) }
        TipPacing.update()
        super.tearDown()
    }

    func testTheTourDayIsTheCalendarDay() {
        let now = Date.now
        XCTAssertTrue(TipPacing.isTourDay(now, now))
        XCTAssertFalse(TipPacing.isTourDay(now.addingTimeInterval(-86_400), now))
        XCTAssertFalse(TipPacing.isTourDay(nil, now))
    }

    func testPacedTipsWaitForTheDayAfterTheTour() {
        let now = Date.now
        TipPacing.tourEnded(now)
        XCTAssertFalse(TipPacing.awake, "no paced tips on the day of the tour")
        XCTAssertTrue(TipPacing.on, "tips for a rare case still show")
        TipPacing.update(now.addingTimeInterval(86_400))
        XCTAssertTrue(TipPacing.awake)
    }

    func testNoMoreTipsStopsEveryTipUntilShownAgain() {
        TipPacing.update()
        XCTAssertTrue(TipPacing.awake && TipPacing.on, "without a tour day the paced tips may show")
        TipPacing.stop()
        XCTAssertFalse(TipPacing.on)
        XCTAssertFalse(TipPacing.awake)
        TipPacing.resume()
        TipPacing.update()
        XCTAssertTrue(TipPacing.on && TipPacing.awake)
    }

    func testEveryTipGetsGotItAndNoMoreTips() {
        XCTAssertEqual(TipPacing.actions(HourlyTip()).map(\.id), ["got-it", "no-more-tips"])
        XCTAssertEqual(ColdWaterTip().actions.map(\.id), ["got-it", "no-more-tips"])
    }

    func testTheClubPageShowsOneTipRareCasesFirst() {
        typealias Spot = ClubPageTip.Spot
        XCTAssertEqual(
            ClubPageTip.pick([Spot(tip: .satellite, shows: true, placed: true), Spot(tip: .topTile, shows: true, placed: true)]), .topTile)
        XCTAssertEqual(
            ClubPageTip.pick([Spot(tip: .topTile, shows: true, placed: true), Spot(tip: .riverCurrent, shows: true, placed: true)]),
            .riverCurrent)
        // A tip TipKit would not show today, or whose place is not on the page, leaves the turn to the next.
        XCTAssertEqual(
            ClubPageTip.pick([
                Spot(tip: .nearbyWater, shows: false, placed: true), Spot(tip: .topTile, shows: true, placed: false),
                Spot(tip: .hourly, shows: true, placed: true),
            ]), .hourly)
        XCTAssertNil(ClubPageTip.pick([]))
    }

    func testScreenshotHooksNameTheirTip() {
        XCTAssertNil(ClubPageTip.only)
        XCTAssertFalse(ClubPageTip.showsAll)
        UserDefaults.standard.set("lakeView", forKey: DefaultsKey.clubTip)
        XCTAssertEqual(ClubPageTip.only, .lakeView)
        UserDefaults.standard.set(true, forKey: DefaultsKey.riverTip)
        XCTAssertEqual(ClubPageTip.only, .riverCurrent, "a one-tip hook wins over the named tip")
        UserDefaults.standard.set(true, forKey: DefaultsKey.laterTips)
        XCTAssertTrue(ClubPageTip.showsAll)
    }
}
