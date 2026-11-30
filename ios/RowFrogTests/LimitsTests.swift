import XCTest

@testable import RowFrog

final class LimitsTests: XCTestCase {
    private func hour(wind: Double, gust: Double, waves: Double, reasons: [Reason] = []) -> ForecastHour {
        ForecastHour(
            time: Date(timeIntervalSince1970: 1_800_000_000), light: reasons.map(\.light).max() ?? .green, reasons: reasons,
            windSpeedMs: wind, windGustMs: gust, windFromDeg: 180, waveHeightM: waves, fetchM: nil,
            visibilityM: 20_000, temperatureC: 15, cloudCoverPct: 20, sunUp: true
        )
    }

    func testStandardLimitsMatchTheBackend() {
        let limits = RowingLimits.standard
        let calm = hour(wind: 3, gust: 5, waves: 0.05).applying(limits, waterC: 18)
        XCTAssertEqual(calm.light, .green)
        let windy = hour(wind: 6, gust: 9, waves: 0.35).applying(limits, waterC: 12)
        XCTAssertEqual(windy.light, .red)
        XCTAssertEqual(Set(windy.reasons.map(\.condition)), ["wind", "gusts", "waves"])
        XCTAssertNil(windy.notes)
    }

    func testRiverCurrentCountsWithTheBoatsOwnLimits() {
        let river = hour(wind: 2, gust: 3, waves: 0.05, reasons: [Reason(condition: "current", light: .amber)])
        // The app's limits: amber from 1.5 m/s.
        XCTAssertEqual(river.applying(.standard, waterC: 15, currentMs: 1.8).light, .amber)
        // A crew that allows 2 m/s gets green, with a note that the app would say amber.
        let mine = RowingLimits(custom: [.currentAmber: 2.0])
        let looser = river.applying(mine, waterC: 15, currentMs: 1.8)
        XCTAssertEqual(looser.light, .green)
        XCTAssertEqual(looser.notes?.map(\.condition), ["current"])
        // A stricter crew: red above 1.2 m/s.
        let stricter = RowingLimits(custom: [.currentAmber: 0.8, .currentRed: 1.2])
        XCTAssertEqual(river.applying(stricter, waterC: 15, currentMs: 1.3).light, .red)
        // Past the gauge's hours the backend's reason stays as it is.
        XCTAssertEqual(river.applying(mine, waterC: 15).light, .amber)
    }

    func testBigBoatsAllowMore() {
        let h = hour(wind: 6, gust: 9, waves: 0.2).applying(RowingLimits(boat: .big), waterC: nil)
        XCTAssertEqual(h.light, .green)
        XCTAssertNil(h.notes, "the app's own big-boat limits need no note")
    }

    func testOwnLimitIsMarkedAndTheAppStillAdvises() {
        let limits = RowingLimits(custom: [.gustAmber: 14, .gustRed: 16, .windAmber: 3])
        let h = hour(wind: 4, gust: 13, waves: 0.05).applying(limits, waterC: nil)
        XCTAssertEqual(h.reasons, [Reason(condition: "wind", light: .amber, mine: true)])
        XCTAssertEqual(h.notes, [Reason(condition: "gusts", light: .red)])
    }

    func testEveryBoatTypeIsAtLeastAsLenientAsSmallRacingBoats() {
        for type in BoatType.allCases {
            for boatClass in BoatClass.allCases {
                let limits = RowingLimits(boat: Boat(id: type.rawValue, name: "", type: type, boatClass: boatClass))
                XCTAssertFalse(RowingLimits.standard.allowsMore(than: limits), "\(type.rawValue) \(boatClass.rawValue)")
                for (amber, red) in [(RowingLimit.windAmber, RowingLimit.windRed), (.gustAmber, .gustRed), (.waveAmber, .waveRed)] {
                    XCTAssertLessThan(limits.value(amber), limits.value(red), "\(type.rawValue) \(boatClass.rawValue) \(amber.rawValue)")
                }
            }
        }
    }

    func testOwnBoatWithTheSmallBoatLimitsChangesNothing() {
        let single = RowingLimits(boat: Boat(id: "x", name: "Flash", type: .racing, boatClass: .single))
        XCTAssertTrue(single.matchesStandard)
        let double = RowingLimits(boat: Boat(id: "d", name: "", type: .racing, boatClass: .double))
        XCTAssertFalse(double.matchesStandard, "same limits, but no partner-boat hint for a double")
        XCTAssertFalse(RowingLimits(boat: .big).matchesStandard)
        let quad = RowingLimits(boat: Boat(id: "q", name: "", type: .racing, boatClass: .quad))
        XCTAssertEqual(quad.value(.waveRed), RowingLimits(boat: .big).value(.waveRed), "a racing quad gets the big-boat limits")
    }

    func testSuggestsASteadierBoatOfYourOwn() {
        let defaults = UserDefaults(suiteName: "LimitsTests")!
        defaults.removePersistentDomain(forName: "LimitsTests")
        let settings = AppSettings(defaults: defaults)
        let rough = hour(wind: 6, gust: 9, waves: 0.28).applying(settings.limits, waterC: nil)
        XCTAssertEqual(rough.light, .red)
        XCTAssertNil(SteadierBoat.suggestion(for: rough, water: nil, at: nil, settings: settings), "no boats of your own, no suggestion")

        let gig = settings.addBoat(type: .gig, boatClass: .quad)
        settings.addBoat(type: .training, boatClass: .single)
        XCTAssertEqual(SteadierBoat.suggestion(for: rough, water: nil, at: nil, settings: settings), SteadierBoat(boat: gig, light: .green))

        let dark = rough.with(reasons: rough.reasons + [Reason(condition: "daylight", light: .red)], sunUp: false)
        XCTAssertNil(SteadierBoat.suggestion(for: dark, water: nil, at: nil, settings: settings), "no boat helps in the dark")
    }

    func testSuggestsOnlyBoatsKeptAtTheClub() {
        let defaults = UserDefaults(suiteName: "LimitsTestsClubs")!
        defaults.removePersistentDomain(forName: "LimitsTestsClubs")
        let settings = AppSettings(defaults: defaults)
        let rough = hour(wind: 6, gust: 9, waves: 0.28).applying(settings.limits, waterC: nil)
        let gig = settings.addBoat(type: .gig, boatClass: .quad, at: "mrc-1880")
        XCTAssertEqual(SteadierBoat.suggestion(for: rough, water: nil, at: "mrc-1880", settings: settings), SteadierBoat(boat: gig, light: .green))
        XCTAssertNil(SteadierBoat.suggestion(for: rough, water: nil, at: "tutzinger-rv", settings: settings), "the gig is not kept there")
    }

    func testColdWaterLowersTheAppsWindLimitsButNotTheUsers() {
        let warm = hour(wind: 5, gust: 7.5, waves: 0.05).applying(RowingLimits.standard, waterC: 12)
        XCTAssertEqual(warm.reasons, [], "cool water shows as the life-jacket badge, not in the light")
        let cold = hour(wind: 5, gust: 7.5, waves: 0.05).applying(RowingLimits(boat: .big), waterC: 8)
        XCTAssertEqual(cold.light, .green)
        XCTAssertFalse(cold.reasons.contains { $0.condition == "wind" }, "7 m/s is still fine for big boats")
        let small = hour(wind: 5, gust: 7.5, waves: 0.05).applying(RowingLimits(boat: Boat(id: "s", name: "", type: .racing, boatClass: .double)), waterC: 8)
        XCTAssertEqual(Set(small.reasons.map(\.condition)), ["wind", "gusts"], "the limits are 1 m/s lower in cold water")

        let mine = RowingLimits(custom: [.windAmber: 5.2])
        let h = hour(wind: 5, gust: 2, waves: 0.05).applying(mine, waterC: 8)
        XCTAssertFalse(h.reasons.contains { $0.condition == "wind" }, "your own limit stays as you set it")
        XCTAssertEqual(h.notes?.map(\.condition), ["wind", "cold_margin"])
    }

    func testOnlyNearFreezingWaterChangesTheLight() {
        let quad = RowingLimits(boat: Boat(id: "q", name: "", type: .gig, boatClass: .quad))
        let h = hour(wind: 1, gust: 2, waves: 0).applying(quad, waterC: 3)
        XCTAssertEqual(h.reasons.map(\.condition), ["freezing_water"])
        XCTAssertEqual(h.light, .amber, "near-freezing water is a strong warning, not red for all")
        let single = hour(wind: 1, gust: 2, waves: 0).applying(RowingLimits(boat: .small), waterC: 9)
        XCTAssertEqual(single.light, .green)
    }

    func testColdWaterKitSaysWhatToBring() {
        let single = RowingLimits(boat: .small)
        let quad = RowingLimits(boat: Boat(id: "q", name: "", type: .gig, boatClass: .quad))
        XCTAssertNil(ColdWaterKit(waterC: 16, limits: single))
        XCTAssertNil(ColdWaterKit(waterC: nil, limits: single))
        XCTAssertEqual(ColdWaterKit(waterC: 12, limits: single), .lifeJacket)
        XCTAssertEqual(ColdWaterKit(waterC: 8, limits: single), .partnerBoat)
        XCTAssertEqual(ColdWaterKit(waterC: 8, limits: quad), .nearShore)
        // The badge follows the user's own life-jacket limit.
        XCTAssertNil(ColdWaterKit(waterC: 12, limits: RowingLimits(custom: [.lifeJacket: 11])))
        XCTAssertEqual(ColdWaterKit(waterC: 15.5, limits: RowingLimits(custom: [.lifeJacket: 16])), .lifeJacket)
    }

    func testStrongWindLightIsRedOnlyForSmallRacingAndTrainingBoats() {
        let strong = Reason(condition: "lake_strong_wind", light: .red)
        let base = hour(wind: 1, gust: 2, waves: 0, reasons: [strong])
        XCTAssertEqual(base.applying(RowingLimits(boat: .big), waterC: nil).light, .amber)
        let training = RowingLimits(boat: Boat(id: "t", name: "", type: .training, boatClass: .single))
        XCTAssertEqual(training.strongWindLight, .red)
        XCTAssertEqual(base.applying(training, waterC: nil).light, .red)
        let gig = RowingLimits(boat: Boat(id: "g", name: "", type: .gig, boatClass: .double))
        XCTAssertEqual(base.applying(gig, waterC: nil).light, .amber)
        let storm = Reason(condition: "lake_warning", light: .red)
        XCTAssertEqual(hour(wind: 1, gust: 2, waves: 0, reasons: [storm]).applying(RowingLimits(boat: .big), waterC: nil).light, .red)
    }

    func testOtherReasonsStay() {
        let dark = Reason(condition: "daylight", light: .red)
        let h = hour(wind: 1, gust: 2, waves: 0, reasons: [dark, Reason(condition: "wind", light: .amber)])
            .applying(RowingLimits(boat: .big), waterC: nil)
        XCTAssertEqual(h.reasons, [dark])
        XCTAssertEqual(h.light, .red)
    }

    func testNearbyWaterFollowsTheBoatsLimits() {
        // Option C (owner, 6 Nov 2026): the water within 1 km counts where it is worse than the Steg.
        var h = hour(wind: 2, gust: 3, waves: 0.05)
        h.nearby = NearbyWater(light: .amber, windMs: 7, gustMs: 8.5, waveM: 0.1, visM: 20_000, rainMm: 0, other: .green)
        let small = h.applying(RowingLimits(custom: [.waveAmber: 0.2]), waterC: 18)
        XCTAssertEqual(small.light, .amber)
        XCTAssertEqual(small.reasons.first, Reason(condition: "nearby_water", light: .amber, topic: "wind", value: 7))
        XCTAssertEqual(h.applying(RowingLimits(boat: .big), waterC: 18).light, .green, "a big boat is fine with that wind")
        // Fog nearby sets the light whatever the boat, and names its visibility.
        h.nearby = NearbyWater(light: .red, windMs: 1, gustMs: 2, waveM: 0, visM: 300, other: .red, otherCause: "fog")
        let foggy = h.applying(RowingLimits(boat: .big), waterC: 18)
        XCTAssertEqual(foggy.light, .red)
        XCTAssertEqual(foggy.reasons.first, Reason(condition: "nearby_water", light: .red, topic: "fog", value: 300))
    }

    func testTheTileShowsTheWorstNearbyValueThatSetsTheLight() {
        // Owner, 6 Nov 2026: no 15 km visibility at the Steg when there is fog 300 m out.
        var h = hour(wind: 2, gust: 3, waves: 0.05)
        h.nearby = NearbyWater(light: .red, windMs: 1, gustMs: 2, waveM: 0, visM: 300, other: .red, otherCause: "fog")
        let foggy = h.applying(RowingLimits(boat: .big), waterC: 18)
        XCTAssertEqual(foggy.nearbyCondition, .visibility)
        XCTAssertEqual(foggy.shownVisibilityM, 300)
        XCTAssertEqual(foggy.shownWind.speed, 2, "wind does not set the light, so it stays the Steg's")
        XCTAssertEqual(Condition.visibility.cause(in: foggy), .red)
        XCTAssertNil(h.nearbyCondition, "without the nearby reason the tile shows the Steg's own values")
    }
}
