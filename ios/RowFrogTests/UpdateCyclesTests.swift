import XCTest

@testable import RowFrog

/// "How often data is updated" at a club page's end (UpdateCyclesSheet): the times it
/// shows and the list of values (combined test plan row 2).
@MainActor
final class UpdateCyclesTests: XCTestCase {
    func testATimeFromAnotherDayNamesTheDay() {
        let calendar = Calendar.current
        let now = Date.now
        XCTAssertEqual(UpdateCyclesSheet.timeWithDay(now, calendar: calendar), Format.time(now), "today: the time alone")
        // Two days back: a run that old must not read like today's (Open-Meteo stood still 30 Nov to 2 Dec 2026).
        let old = now.addingTimeInterval(-2 * 86_400)
        XCTAssertEqual(UpdateCyclesSheet.timeWithDay(old, calendar: calendar), Format.dayTime(old, calendar: calendar))
        XCTAssertNotEqual(UpdateCyclesSheet.timeWithDay(old, calendar: calendar), Format.time(old))
    }

    func testEveryKindOfValueHasASymbolASourceAndAFetch() {
        let cycles = UpdateCyclesSheet.cycles
        XCTAssertEqual(cycles.count, 11)
        XCTAssertEqual(Set(cycles.map(\.id)).count, cycles.count, "titles are the list's ids, so they must differ")
        for cycle in cycles {
            XCTAssertFalse(cycle.symbol.isEmpty, cycle.title)
            XCTAssertFalse(cycle.source.isEmpty, cycle.title)
            XCTAssertFalse(cycle.fetched.isEmpty, cycle.title)
        }
        XCTAssertEqual(cycles.first?.title, tr("Weather forecast"))
    }
}
