import XCTest

@testable import RowFrog

/// 1 Dec 2026, MRC 1880 (owner's screenshots 07:22 and 07:44 CET): the top tile said
/// "Sunrise at 07:43: good to row from then." and "Rowing again from 07:43" while fog kept
/// 08:00 to 11:00 red in the 48-hour table. The sunrise sentence and the night's sun line now
/// read the light as the table's dots do. The website's twin is sunriseweather.test.mjs.
final class SunriseWeatherTests: XCTestCase {
    private let iso = ISO8601DateFormatter()
    private func at(_ utc: String) -> Date { iso.date(from: "2026-12-01T\(utc)Z")! }

    /// The morning of 1 Dec: the sunrise hour amber from fog, then `next` until 11:00 CET, then green.
    private func morning(_ next: String, sunriseFog: Bool = true, toEnd: Bool = true) throws -> ClubForecast {
        let fog = { (light: String) in #"{"condition": "fog", "light": "\#(light)"}"# }
        let dark = #"{"condition": "daylight", "light": "red"}"#
        let early = sunriseFog ? "\(dark), \(fog("amber"))" : dark
        let later = next == "green" ? "" : fog(next)
        var hours = [
            #"{"time": "2026-12-01T05:00:00+00:00", "light": "red", "reasons": [\#(dark), \#(fog("amber"))]}"#,
            #"{"time": "2026-12-01T06:00:00+00:00", "light": "red", "reasons": [\#(early)]}"#,
        ]
        hours += ["07", "08", "09", "10"].map { #"{"time": "2026-12-01T\#($0):00:00+00:00", "light": "\#(next)", "reasons": [\#(later)]}"# }
        if toEnd { hours.append(#"{"time": "2026-12-01T11:00:00+00:00", "light": "green", "reasons": []}"#) }
        let json = """
            {"clubId": "x", "lakeId": "y", "generatedAt": "2026-12-01T06:01:00+00:00", "attribution": [],
             "daylight": [{"date": "2026-12-01", "sunrise": "2026-12-01T06:43:00+00:00", "sunset": "2026-12-01T15:24:00+00:00"}],
             "hours": [\(hours.joined(separator: ", "))]}
            """
        return try APIClient.decoder.decode(ClubForecast.self, from: Data(json.utf8))
    }

    private func sunriseLine(_ forecast: ClubForecast) throws -> String {
        let hour = try XCTUnwrap(forecast.current(at: at("06:22:00")))
        let reason = try XCTUnwrap(hour.reasons.first { $0.condition == "daylight" })
        return forecast.explanation(reason, in: hour, now: at("06:22:00"))
    }

    func testTheSunriseSentenceNeverSaysGoodToRowAboveARedTable() throws {
        let sunrise = Format.time(at("06:43:00"))
        XCTAssertEqual(try sunriseLine(morning("red")), "Sunrise at \(sunrise), but stay ashore after it too.")
        XCTAssertEqual(try sunriseLine(morning("amber")), "Sunrise at \(sunrise): row with care from then.")
        XCTAssertEqual(try sunriseLine(morning("green", sunriseFog: false)), "Sunrise at \(sunrise): good to row from then.")
    }

    func testRowingAgainFromTheFirstTimeTheTableIsNotRed() throws {
        XCTAssertEqual(try morning("red").firstNotRed(from: at("06:22:00")), at("11:00:00"))
        // Amber after sunrise: the sunrise half of the 07:00 dot is amber, so the sunrise.
        XCTAssertEqual(try morning("amber").firstNotRed(from: at("06:22:00")), at("06:43:00"))
        // Red to the end of the table: no time to row again.
        XCTAssertNil(try morning("red", toEnd: false).firstNotRed(from: at("06:22:00")))
    }

    /// At 07:44 CET the top tile was amber (fog), the "Now" row red (the hour's strictest minute,
    /// held to the red 08:00): the "Now" row now takes the light of this minute.
    func testTheNowRowTakesTheTopTilesLight() throws {
        let forecast = try morning("red")
        XCTAssertEqual(forecast.current(at: at("06:44:00"))?.light, .amber)
        XCTAssertNil(forecast.dotHalves(for: forecast.hours[1]))
        XCTAssertEqual(forecast.hours[1].light, .red)
    }
}
