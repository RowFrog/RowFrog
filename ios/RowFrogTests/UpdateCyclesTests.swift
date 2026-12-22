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

    func testTheRunListNamesEachModelWithItsHours() throws {
        // Decision 0135: the DWD ladder's runs, each with start and when DWD published it (unknown: none).
        let json = """
            {"model": "ICON-D2-RUC", "started": "2026-12-21T13:00:00+00:00", "available": "2026-12-21T13:47:00+00:00",
             "runs": [{"model": "ICON-D2-RUC", "started": "2026-12-21T13:00:00+00:00", "available": "2026-12-21T13:47:00+00:00", "fromHour": 0, "toHour": 27},
                      {"model": "ICON-D2", "started": "2026-12-21T09:00:00+00:00", "fromHour": 27, "toHour": 48},
                      {"model": "ICON-EU", "started": "2026-12-21T06:00:00+00:00", "available": "2026-12-21T09:10:00+00:00", "fromHour": 48, "toHour": 120},
                      {"model": "ICON global", "started": "2026-12-21T00:00:00+00:00", "available": "2026-12-21T03:22:00+00:00", "fromHour": 120, "toHour": 166}]}
            """
        let run = try APIClient.decoder.decode(WeatherRun.self, from: Data(json.utf8))
        XCTAssertEqual(run.parts.map(\.model), ["ICON-D2-RUC", "ICON-D2", "ICON-EU", "ICON global"])
        XCTAssertNil(run.parts[1].available)
        let hours = [
            tr("%@–%@ h", "0", "27"), tr("%@–%@ h", "27", "48"), tr("%@–%@ days", "2", "5"), tr("%@–%@ days", "5", "7"),
        ]
        XCTAssertEqual(run.parts.map(RunsSection.hoursLabel), hours)
        // Open-Meteo and picked models: the one run, without hours.
        let single = WeatherRun(model: "ICON-D2", started: run.started, available: run.available)
        XCTAssertEqual(single.parts.count, 1)
        XCTAssertEqual(single.parts[0].available, run.available)
        XCTAssertNil(RunsSection.hoursLabel(single.parts[0]))
        // Without DWD's ready time the server leaves "available" out: the sheet shows "–".
        let bare = Data(#"{"model": "ICON-D2-RUC", "started": "2026-12-21T13:00:00+00:00"}"#.utf8)
        let unknown = try APIClient.decoder.decode(WeatherRun.self, from: bare)
        XCTAssertNil(unknown.parts[0].available)
    }
}
