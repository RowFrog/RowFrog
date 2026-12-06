import XCTest

@testable import RowFrog

final class RainRadarTests: XCTestCase {
    private func radar(_ values: [Double]) -> RainRadar {
        let start = ISO8601DateFormatter().date(from: "2026-10-20T20:30:00Z")!
        let steps = values.enumerated().map { RadarStep(time: start.addingTimeInterval(Double($0.offset) * 900), mmPerHour: $0.element) }
        return RainRadar(reference: start, steps: steps)
    }

    /// DWD gives the rain of 5 minutes; 0.487 mm is drawn yellow (5-7.5 mm/h) on its map.
    func testReadingIsPerHour() throws {
        let body = #"{"features":[{"properties":{"RV_ANALYSIS":0.487,"TIME":"2026-12-06T18:50:00Z","REFERENCE_TIME":"2026-12-06T18:50:00Z"}}]}"#
        let reading = try RadarClient.reading(from: Data(body.utf8))
        XCTAssertEqual(reading.step.mmPerHour, 5.844, accuracy: 0.0001)
        let dry = #"{"features":[{"properties":{"RV_ANALYSIS":-0.0003,"TIME":"2026-12-06T18:50:00Z","REFERENCE_TIME":"2026-12-06T18:50:00Z"}}]}"#
        XCTAssertEqual(try RadarClient.reading(from: Data(dry.utf8)).step.mmPerHour, 0)
    }

    func testDry() {
        XCTAssertNil(radar([0, 0, 0.05, 0]).firstRain)
        XCTAssertEqual(radar([0, 0, 0.05, 0]).summary, "No rain in the next 2 hours")
    }

    func testRainLater() {
        let r = radar([0, 0, 0, 0, 1.2, 3.0])
        XCTAssertFalse(r.rainingNow)
        XCTAssertEqual(r.firstRain?.mmPerHour, 1.2)
        XCTAssertTrue(r.summary.hasPrefix("Rain from "))
    }

    func testRainNowThenDry() {
        let r = radar([0.5, 0.8, 0, 0])
        XCTAssertTrue(r.rainingNow)
        XCTAssertNotNil(r.dryAgain)
        XCTAssertTrue(r.summary.hasPrefix("Light rain now, dry from "))
    }

    func testWhatFallsNowAndWhereTheNowcastEnds() {
        XCTAssertNil(radar([0, 0, 1.2]).rainNow)
        XCTAssertEqual(radar([0.5, 0.8, 0]).rainNow, "Light rain")
        XCTAssertEqual(radar([12, 3, 0]).rainNow, "Heavy rain")
        let r = radar([0, 0, 0, 0, 0, 0, 0, 0, 0])
        XCTAssertEqual(r.end, r.steps.last?.time)
        XCTAssertEqual(r.end.timeIntervalSince(r.reference), 2 * 3600)
    }

    private func hours(code: Int, mm: [Double]) -> [ForecastHour] {
        let start = ISO8601DateFormatter().date(from: "2026-10-20T20:00:00Z")!
        return mm.enumerated().map { i, v in
            var hour = ForecastHour(
                time: start.addingTimeInterval(Double(i) * 3600), light: .green, reasons: [],
                windSpeedMs: 2, windGustMs: 4, windFromDeg: 180, waveHeightM: 0, fetchM: nil,
                visibilityM: 20_000, temperatureC: 1, cloudCoverPct: 100, sunUp: true
            )
            hour.weatherCode = code
            hour.precipitationMm = v
            return hour
        }
    }

    func testTheOutlookNamesSnowFromTheForecast() {
        let outlook = RainOutlook(radar: radar([0, 0, 1.2, 1.5]), hours: hours(code: 73, mm: [0, 1, 1]))
        XCTAssertNil(outlook.now)
        XCTAssertTrue(outlook.next!.text.hasPrefix("Snow from "), outlook.next!.text)
        XCTAssertTrue(outlook.next!.fromRadar)
    }

    func testWhileItRainsTheOutlookSaysWhatComesNext() {
        let rain = hours(code: 61, mm: [1, 1, 1, 1, 0])
        // Ends within the radar's reach.
        let ends = RainOutlook(radar: radar([0.5, 0.8, 0, 0]), hours: rain)
        XCTAssertEqual(ends.now, "Light rain")
        XCTAssertTrue(ends.next!.text.hasPrefix("Dry from "))
        // Gets heavier first.
        let heavier = RainOutlook(radar: radar([0.5, 4, 4, 0]), hours: rain)
        XCTAssertTrue(heavier.next!.text.hasPrefix("Heavier from "))
        // Outlasts the radar: the forecast's end, not marked as radar.
        let long = RainOutlook(radar: radar([0.5, 0.8, 0.8, 0.8, 0.8, 0.8, 0.8, 0.8, 0.8]), hours: rain)
        XCTAssertTrue(long.next!.text.hasPrefix("Until about "), long.next!.text)
        XCTAssertFalse(long.next!.fromRadar)
    }

    func testTheHeadlineFollowsTheRadarLikeTheRainTile() {
        func data(code: Int, mm: Double, radar values: [Double]) -> ConditionData {
            let hours = hours(code: code, mm: [mm, mm, mm])
            let forecast = ClubForecast(
                clubId: "mrc-1880", lakeId: "starnberger-see", generatedAt: hours[0].time, waterTemperature: nil,
                attribution: [], daylight: nil, hours: hours
            )
            return ConditionData(forecast: forecast, now: hours[0], radar: radar(values))
        }
        // The model says rain, the radar sees none: cloudy, as the rain tile says dry.
        let dry = data(code: 61, mm: 0.3, radar: [0, 0, 0, 1.2])
        XCTAssertEqual(dry.rainLines.value, "Dry")
        XCTAssertEqual(dry.sky, .cloudy)
        // The model is dry, the radar sees rain: rain (snow when it freezes; these hours are at 1 °C).
        XCTAssertEqual(data(code: 3, mm: 0, radar: [0.8, 0.8, 0]).sky, .rain)
        // Both agree: the model's own word stays.
        XCTAssertEqual(data(code: 73, mm: 1, radar: [0.8, 0.8, 0]).sky, .snow)
        XCTAssertEqual(data(code: 2, mm: 0, radar: [0, 0, 0]).sky, .partlyCloudy)
    }

    func testDrizzleUnderATenthOfAMillimetreIsNamedNeverCalledDry() {
        func data(_ hours: [ForecastHour], radar values: [Double]? = nil) -> ConditionData {
            let forecast = ClubForecast(
                clubId: "mrc-1880", lakeId: "starnberger-see", generatedAt: hours[0].time, waterTemperature: nil,
                attribution: [], daylight: nil, hours: hours
            )
            return ConditionData(forecast: forecast, now: hours[0], radar: values.map(radar))
        }
        let drizzle = hours(code: 51, mm: [0.04, 0, 0, 0, 0])
        XCTAssertEqual(data(drizzle).rainLines.value, "Drizzle")
        XCTAssertTrue(data(drizzle).rainLines.detail.hasPrefix("Under 0"), data(drizzle).rainLines.detail)
        // The radar sees no drizzle, so its dry hides neither the tile's word nor the symbol.
        let underRadar = data(drizzle, radar: [0, 0, 0, 0, 0, 0, 0, 0, 0])
        XCTAssertEqual(underRadar.rainLines.value, "Drizzle")
        XCTAssertEqual(underRadar.sky, .drizzle)
        // Drizzle later on counts as something coming, not "Dry next 24 h".
        var later = hours(code: 3, mm: [0, 0, 0, 0, 0])
        later[3].weatherCode = 53
        later[3].precipitationMm = 0.02
        XCTAssertEqual(data(later).rainLines.value, "Dry")
        XCTAssertTrue(data(later).rainLines.detail.hasPrefix("Drizzle from "), data(later).rainLines.detail)
    }

    /// The backend puts each hour's rain under the hour it fell, so a row is the hour
    /// from its time stamp (decision 0043); forecast rain never starts before the
    /// radar's end (owner's pick, 15 Nov 2026).
    func testForecastRainStartsAtItsRowNeverBeforeTheRadarsEnd() {
        func data(_ hours: [ForecastHour], radar values: [Double]? = nil) -> ConditionData {
            let forecast = ClubForecast(
                clubId: "mrc-1880", lakeId: "starnberger-see", generatedAt: hours[0].time, waterTemperature: nil,
                attribution: [], daylight: nil, hours: hours
            )
            return ConditionData(forecast: forecast, now: hours[0], radar: values.map(radar))
        }
        var later = hours(code: 3, mm: [0, 0, 0, 0, 0, 0])
        later[3].weatherCode = 61
        later[3].precipitationMm = 0.5
        XCTAssertEqual(data(later).forecastRain?.from, later[3].time)
        XCTAssertEqual(data(later).rainLines.detail, tr("%@ from %@", tr("Rain"), Format.time(later[3].time)))
        // The shown hour's own row says what falls in it.
        var falling = hours(code: 3, mm: [0, 0, 0, 0])
        falling[0].weatherCode = 61
        falling[0].precipitationMm = 0.4
        XCTAssertEqual(data(falling).rainLines.value, Format.rain(0.4))
        // A dry radar to 22:30 and rain from 22:00: it starts where the radar stops looking.
        var soon = hours(code: 3, mm: [0, 0, 0, 0, 0])
        soon[2].weatherCode = 61
        soon[2].precipitationMm = 0.5
        let radared = data(soon, radar: [0, 0, 0, 0, 0, 0, 0, 0, 0])
        XCTAssertEqual(radared.forecastRain?.from, radared.radarAhead?.end)
        XCTAssertEqual(radared.rainLines.detail, tr("%@ from %@", tr("Rain"), Format.time(radared.radarAhead!.end)))
        // Raining past the radar: the first dry row starts at its own time.
        let rain = hours(code: 61, mm: [1, 1, 1, 1, 0])
        let long = RainOutlook(radar: radar([0.8, 0.8, 0.8, 0.8, 0.8, 0.8, 0.8, 0.8, 0.8]), hours: rain)
        XCTAssertEqual(long.next?.text, tr("Until about %@", Format.time(rain[4].time)))
    }

    func testTheRainChartMarksTheRadarsEndAndPalesTheForecastAfterIt() {
        var rows = hours(code: 3, mm: [0, 0.4, 0, 0.8, 0])
        rows[1].weatherCode = 61
        let forecast = ClubForecast(
            clubId: "mrc-1880", lakeId: "starnberger-see", generatedAt: rows[0].time, waterTemperature: nil,
            attribution: [], daylight: nil, hours: rows
        )
        let r = radar([0.2, 0.4, 0, 0, 0, 0, 0, 0, 0])
        let d = ConditionData(forecast: forecast, now: rows[0], radar: r)
        let detail = ConditionDetail(.precipitation, d)
        // Half a quarter hour past the last radar step, as in the rain tile.
        XCTAssertEqual(detail.handover!, d.x(r.end) + 0.125, accuracy: 1e-9)
        XCTAssertEqual(detail.lines.first { $0.name == tr("Forecast") }?.fade, 0.6)
        XCTAssertEqual(detail.lines.first { $0.name == tr("Radar") }?.fade, 1)
        // Without the radar: no line, bars as usual.
        let plain = ConditionDetail(.precipitation, ConditionData(forecast: forecast, now: rows[0]))
        XCTAssertNil(plain.handover)
        XCTAssertEqual(plain.lines.first?.fade, 1)
    }

    @MainActor
    func testAFailedRadarReadIsTriedAgainSoonThenAtTheUsualPace() {
        XCTAssertEqual(RadarStore.retryDelay(after: 1), 30)
        XCTAssertEqual(RadarStore.retryDelay(after: 2), 60)
        XCTAssertEqual(RadarStore.retryDelay(after: 3), 120)
        XCTAssertEqual(RadarStore.retryDelay(after: 4), RadarStore.refresh)
    }
}
