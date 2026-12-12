import Observation
import XCTest

@testable import RowFrog

final class AppSettingsTests: XCTestCase {
    private var defaults: UserDefaults!

    override func setUp() {
        defaults = UserDefaults(suiteName: "AppSettingsTests")
        defaults.removePersistentDomain(forName: "AppSettingsTests")
    }

    /// The widget on a German phone: its own locale is English (no German
    /// localization), the texts are German, so the dates must be German too.
    func testDeviceDatesFollowTheTextsLanguage() {
        let friday = Date(timeIntervalSince1970: 1_793_959_200)  // Fri 6 Nov 2026, 12:00 Berlin
        let widget = AppSettings.deviceLocale(current: Locale(identifier: "en_DE"), language: .german)
        XCTAssertEqual(widget.identifier, "de_DE")
        XCTAssertTrue(DateFormat.device.string(from: friday, locale: widget).contains("Freitag"))
        // The app itself, already German: the phone's locale stays as it is.
        let app = Locale(identifier: "de_AT")
        XCTAssertEqual(AppSettings.deviceLocale(current: app, language: .german).identifier, "de_AT")
        XCTAssertEqual(AppSettings.deviceLocale(current: Locale(identifier: "de_CH"), language: .english).identifier, "en_CH")
    }

    func testFactoryDefaults() {
        let settings = AppSettings(defaults: defaults)
        XCTAssertEqual(settings.appearance, .device)
        XCTAssertEqual(settings.language, .device)
        XCTAssertEqual(settings.windUnit, .metersPerSecond)
        XCTAssertEqual(settings.allPagesBackground, .noPicture)
        XCTAssertEqual(settings.background(for: .clubPages, clubID: "mrc-1880"), .noPicture)
    }

    func testChoicesAreKept() {
        let settings = AppSettings(defaults: defaults)
        settings.windUnit = .knots
        settings.language = .german
        settings.allPagesBackground = .sample("lake-waves")
        settings.pageBackgrounds[.list] = .noPicture
        settings.clubBackgrounds["tutzinger-rv"] = .sample("alpine-lake")

        let again = AppSettings(defaults: defaults)
        XCTAssertEqual(again.windUnit, .knots)
        XCTAssertEqual(again.language, .german)
        XCTAssertEqual(again.allPagesBackground, .sample("lake-waves"))
        XCTAssertEqual(again.pageBackgrounds[.list], .noPicture)
        XCTAssertEqual(again.clubBackgrounds["tutzinger-rv"], .sample("alpine-lake"))
    }

    func testLikeTheDeviceSwitches() {
        let settings = AppSettings(defaults: defaults)
        XCTAssertTrue(settings.languageLikeDevice)
        XCTAssertTrue(settings.dateTimeLikeDevice)

        // Off starts with what the phone gives now, so nothing changes at once.
        settings.languageLikeDevice = false
        XCTAssertEqual(settings.language, AppSettings.deviceLanguage)
        settings.dateTimeLikeDevice = false
        XCTAssertNotEqual(settings.timeFormat, .device)
        XCTAssertEqual(settings.dateFormat, .long)

        // A choice made while off stays when the switch is touched again off.
        settings.dateFormat = .iso
        settings.dateTimeLikeDevice = false
        XCTAssertEqual(settings.dateFormat, .iso)

        settings.languageLikeDevice = true
        settings.dateTimeLikeDevice = true
        XCTAssertEqual(settings.language, .device)
        XCTAssertEqual(settings.timeFormat, .device)
        XCTAssertEqual(settings.dateFormat, .device)
    }

    /// Option B (4 Nov 2026): the header opens the launch point and its card leaves the page;
    /// switched off, the card is back in its saved place.
    func testLaunchPointMovesIntoTheHeaderUntilTurnedOff() {
        let settings = AppSettings(defaults: defaults)
        XCTAssertTrue(settings.launchPointInHeader)
        XCTAssertFalse(settings.pageCards(for: "mrc-1880").contains(.launchPoint))
        XCTAssertTrue(settings.pageLayout(for: "mrc-1880").order.contains(.launchPoint))

        settings.launchPointInHeader = false
        let again = AppSettings(defaults: defaults)
        XCTAssertFalse(again.launchPointInHeader)
        // Current conditions still sits in the top tile, which has its own switch.
        XCTAssertEqual(again.pageCards(for: "mrc-1880"), PageLayout.standard.visible.filter { $0 != .conditions })

        again.resetToFactorySettings()
        XCTAssertTrue(again.launchPointInHeader)
    }

    func testClubPictureBeatsPagePictureBeatsAllPages() {
        let settings = AppSettings(defaults: defaults)
        settings.allPagesBackground = .sample("lake-waves")
        XCTAssertEqual(settings.background(for: .list), .sample("lake-waves"))

        settings.pageBackgrounds[.clubPages] = .sample("sunny-day")
        XCTAssertEqual(settings.background(for: .clubPages, clubID: "mrc-1880"), .sample("sunny-day"))
        XCTAssertEqual(settings.background(for: .list), .sample("lake-waves"))

        settings.clubBackgrounds["tutzinger-rv"] = .noPicture
        XCTAssertEqual(settings.background(for: .clubPages, clubID: "tutzinger-rv"), .noPicture)
        XCTAssertEqual(settings.background(for: .clubPages, clubID: "mrc-1880"), .sample("sunny-day"))
    }

    func testRemoveAllBackgroundsAndFactoryReset() {
        let settings = AppSettings(defaults: defaults)
        settings.allPagesBackground = .sample("lake-waves")
        settings.clubBackgrounds["mrc-1880"] = .sample("alpine-lake")
        settings.temperatureUnit = .fahrenheit
        settings.removeAllBackgrounds()
        XCTAssertEqual(settings.background(for: .clubPages, clubID: "mrc-1880"), .noPicture)
        XCTAssertEqual(settings.temperatureUnit, .fahrenheit)

        settings.appearance = .dark
        let gig = settings.addBoat(type: .gig)
        settings.boatID = gig.id
        settings.boatLimits[gig.id] = [.windAmber: 7]
        settings.boatLimits[Boat.small.id] = [.waveRed: 0.5]
        settings.resetToFactorySettings()
        XCTAssertEqual(settings.limits, .standard)
        XCTAssertEqual(AppSettings(defaults: defaults).limits, .standard)
        XCTAssertEqual(AppSettings(defaults: defaults).myBoats, [gig], "the user's boats stay, like the locations")
        XCTAssertEqual(AppSettings(defaults: defaults).limits(for: gig).custom, [:])
        XCTAssertEqual(settings.appearance, .device)
        XCTAssertEqual(settings.temperatureUnit, .celsius)
        XCTAssertNil(defaults.object(forKey: AppSettings.Keys.appearance))
        XCTAssertEqual(AppSettings(defaults: defaults).appearance, .device)
    }

    func testBoatsAndTheirLimitsAreKept() {
        let settings = AppSettings(defaults: defaults)
        XCTAssertEqual(settings.selectedBoat, .small, "small boats, the strictest limits, at first start")
        var anna = settings.addBoat(type: .gig)
        anna.name = "Anna"
        settings.myBoats[0] = anna
        settings.boatID = anna.id
        settings.boatLimits[anna.id] = [.waveAmber: 0.4]
        settings.boatLimits[Boat.big.id] = [.windAmber: 9]

        let again = AppSettings(defaults: defaults)
        XCTAssertEqual(again.selectedBoat, anna, "the last boat picked stays ticked")
        XCTAssertEqual(again.limits.value(.waveAmber), 0.4)
        XCTAssertEqual(again.limits.value(.waveRed), 0.5, "the gig's own limit where the user changed nothing")
        XCTAssertEqual(again.limits(for: .big).value(.windAmber), 9)
        XCTAssertEqual(again.limits(for: .small), .standard)
    }

    func testTheOldLakeMapBoatIsCleared() {
        defaults.set(Boat.big.id, forKey: AppSettings.Keys.mapBoat)
        let settings = AppSettings(defaults: defaults)
        XCTAssertNil(defaults.object(forKey: AppSettings.Keys.mapBoat), "the lake maps follow the ticked boat now")
        XCTAssertEqual(settings.selectedBoat, .small)
    }

    func testBoatsShowOnlyAtTheClubsWhereTheyAreKept() throws {
        let settings = AppSettings(defaults: defaults)
        let gig = settings.addBoat(type: .gig, at: "mrc-1880")
        settings.boatID = gig.id
        XCTAssertEqual(settings.boat(at: "mrc-1880"), gig)
        XCTAssertEqual(settings.boat(at: "tutzinger-rv"), .small, "elsewhere small boats, the strictest limits")
        XCTAssertEqual(settings.limits(at: "tutzinger-rv"), .standard)
        XCTAssertEqual(settings.boat(at: nil), gig, "the settings show the ticked boat")
        XCTAssertEqual(settings.boats(keptAt: "tutzinger-rv"), [])

        settings.keep(gig.id, at: "tutzinger-rv")
        XCTAssertEqual(settings.boat(at: "tutzinger-rv").id, gig.id, "taken along to the regatta")
        XCTAssertEqual(AppSettings(defaults: defaults).myBoats[0].clubs, ["mrc-1880", "tutzinger-rv"])

        settings.unkeep(gig.id, at: "mrc-1880")
        settings.unkeep(gig.id, at: "tutzinger-rv")
        XCTAssertEqual(settings.myBoats[0].clubs, ["tutzinger-rv"], "the last club stays")
        settings.boatID = Boat.big.id
        XCTAssertEqual(settings.boat(at: "tutzinger-rv"), .big, "small and big boats are everywhere")
    }

    func testAClubUsesABoatKeptThereBeforeSmallBoats() {
        let settings = AppSettings(defaults: defaults)
        let anna = settings.addBoat(type: .gig, at: "mrc-1880")
        let flash = settings.addBoat(type: .training, boatClass: .single, at: "tutzinger-rv")
        let berta = settings.addBoat(type: .gig, at: "tutzinger-rv")
        settings.pick(anna.id, at: "mrc-1880")
        XCTAssertEqual(settings.boat(at: "tutzinger-rv"), flash, "a boat kept there, not small boats")
        XCTAssertEqual(settings.boat(at: "seeclub-starnberg"), .small, "no boat kept there")

        settings.pick(berta.id, at: "tutzinger-rv")
        settings.pick(anna.id, at: "mrc-1880")
        XCTAssertEqual(settings.boat(at: "tutzinger-rv"), berta, "the boat last picked there")
        XCTAssertEqual(AppSettings(defaults: defaults).boat(at: "tutzinger-rv"), berta)

        settings.removeBoat(berta.id)
        XCTAssertEqual(settings.boat(at: "tutzinger-rv"), flash)
    }

    func testOlderBoatsGoToTheHomeBase() throws {
        let old = try JSONDecoder().decode([Boat].self, from: Data(#"[{"id":"b1","name":"Anna","type":"gig","class":"4x"}]"#.utf8))
        XCTAssertEqual(old[0].clubs, [])
        defaults.set(try JSONEncoder().encode(old), forKey: AppSettings.Keys.myBoats)
        let settings = AppSettings(defaults: defaults)
        XCTAssertTrue(settings.isKept(settings.myBoats[0], at: "anywhere"), "until there is a home base")
        settings.keepUnplacedBoats(at: "mrc-1880")
        XCTAssertEqual(AppSettings(defaults: defaults).myBoats[0].clubs, ["mrc-1880"])
    }

    func testRemovingTheTickedBoatFallsBackToSmallBoats() {
        let settings = AppSettings(defaults: defaults)
        let gig = settings.addBoat()
        settings.boatID = gig.id
        settings.removeBoat(gig.id)
        XCTAssertEqual(settings.selectedBoat, .small)
        XCTAssertTrue(settings.myBoats.isEmpty)
    }

    func testLandscapeIsOnUntilTurnedOff() {
        let settings = AppSettings(defaults: defaults)
        XCTAssertTrue(settings.allowsLandscape)
        settings.allowsLandscape = false
        XCTAssertFalse(AppSettings(defaults: defaults).allowsLandscape)
        settings.resetToFactorySettings()
        XCTAssertTrue(AppSettings(defaults: defaults).allowsLandscape)
    }

    func testTopTileHoldsCurrentConditionsUntilTurnedOff() {
        let settings = AppSettings(defaults: defaults)
        XCTAssertTrue(settings.combinedTopTile)
        XCTAssertFalse(settings.isTopTileOpen("mrc-1880"))
        XCTAssertFalse(settings.pageCards(for: "mrc-1880").contains(.conditions))
        // The saved order keeps the card, so turning the switch off brings it back in its place.
        XCTAssertTrue(settings.pageLayout(for: "mrc-1880").order.contains(.conditions))

        settings.combinedTopTile = false
        let again = AppSettings(defaults: defaults)
        XCTAssertFalse(again.combinedTopTile)
        XCTAssertEqual(again.pageCards(for: "mrc-1880").first, .conditions)

        again.resetToFactorySettings()
        XCTAssertTrue(again.combinedTopTile)
    }

    /// "All values" opens per club, closed at first, and is forgotten when the
    /// app starts again (owner, 14 Nov 2026).
    func testAllValuesOpenPerClubUntilRestart() {
        let settings = AppSettings(defaults: defaults)
        settings.toggleTopTile("mrc-1880")
        XCTAssertTrue(settings.isTopTileOpen("mrc-1880"))
        XCTAssertFalse(settings.isTopTileOpen("mrsv-bayern"))
        settings.toggleTopTile("mrc-1880")
        XCTAssertFalse(settings.isTopTileOpen("mrc-1880"))
        settings.toggleTopTile("mrc-1880")
        XCTAssertFalse(AppSettings(defaults: defaults).isTopTileOpen("mrc-1880"))
        settings.resetToFactorySettings()
        XCTAssertFalse(settings.isTopTileOpen("mrc-1880"))
    }

    /// Light/Dark, rotation, language, time and date follow the iPhone; the app's own
    /// choices count only with the developer options, and come back with them.
    func testOwnChoicesCountOnlyWithDeveloperOptions() {
        let settings = AppSettings(defaults: defaults)
        settings.appearance = .dark
        settings.allowsLandscape = false
        settings.language = .german
        settings.timeFormat = .hours12
        settings.dateFormat = .iso
        settings.pageBackgrounds[.settings] = .sample("night-lake")
        XCTAssertEqual(settings.activeAppearance, .device)
        XCTAssertTrue(settings.activeAllowsLandscape)
        XCTAssertEqual(settings.activeLanguage, .device)
        XCTAssertEqual(settings.resolvedLanguage, AppSettings.deviceLanguage)
        XCTAssertEqual(settings.activeTimeFormat, .device)
        XCTAssertEqual(settings.activeDateFormat, .device)
        XCTAssertEqual(settings.background(for: .settings), .noPicture)

        settings.developerOptions = true
        XCTAssertEqual(settings.activeAppearance, .dark)
        XCTAssertFalse(settings.activeAllowsLandscape)
        XCTAssertEqual(settings.resolvedLanguage, .german)
        XCTAssertEqual(settings.activeTimeFormat, .hours12)
        XCTAssertEqual(settings.activeDateFormat, .iso)
        XCTAssertEqual(settings.background(for: .settings), .sample("night-lake"))
    }

    func testBackgroundChoiceRawValues() {
        for choice in [BackgroundChoice.noPicture, .sample("night-lake"), .custom("user-1.jpg")] {
            XCTAssertEqual(BackgroundChoice(rawValue: choice.rawValue), choice)
        }
        XCTAssertNil(BackgroundChoice(rawValue: "nonsense"))
    }

    func testEverySampleIsInTheBundle() {
        for sample in BackgroundLibrary.samples {
            XCTAssertNotNil(BackgroundLibrary.image(for: sample.choice, thumbnail: true), sample.id)
        }
    }

    /// Screens get the picture off the main thread: nil at first, then the
    /// picture once it is read, and nil for good when the file is missing.
    @MainActor
    func testBackgroundPicturesLoadOffTheMainThread() async throws {
        let choice = BackgroundLibrary.samples[1].choice
        let pictures = BackgroundPictures.shared
        if BackgroundLibrary.cachedImage(for: choice) == nil {
            XCTAssertNil(pictures.image(for: choice))
        }
        // Waits for the load to finish, not for a fixed time: 5 s were too short on the
        // iOS 18 Intel runner (7 failures, 6 Nov to 4 Dec 2026). Each arrival of a picture
        // wakes the loop; 60 s only stop a load that never ends.
        let end = Date().addingTimeInterval(60)
        while Date() < end {
            let arrived = expectation(description: "a picture arrived")
            arrived.assertForOverFulfill = false
            let image = withObservationTracking {
                pictures.image(for: choice)
            } onChange: {
                arrived.fulfill()
            }
            // Already there: the expectation is met at once, since XCTest fails on one left unwaited.
            if image != nil { arrived.fulfill() }
            await fulfillment(of: [arrived], timeout: max(1, end.timeIntervalSinceNow))
            if image != nil { break }
        }
        XCTAssertNotNil(pictures.image(for: choice))
        XCTAssertNil(pictures.image(for: .custom("no-such-picture.jpg")))
        XCTAssertNil(pictures.image(for: .noPicture))
    }

    func testUnitConversions() {
        XCTAssertEqual(TemperatureUnit.fahrenheit.convert(10), 50, accuracy: 0.001)
        XCTAssertEqual(SpeedUnit.kilometersPerHour.convert(10), 36, accuracy: 0.001)
        XCTAssertEqual(SpeedUnit.knots.convert(10), 19.438, accuracy: 0.001)
        XCTAssertEqual(SpeedUnit.beaufort(0.2), 0)
        XCTAssertEqual(SpeedUnit.beaufort(5.0), 3)
        XCTAssertEqual(SpeedUnit.beaufort(8.0), 5)
        XCTAssertEqual(SpeedUnit.beaufort(40), 12)
        XCTAssertEqual(WaveUnit.centimeters.convert(0.12), 12, accuracy: 0.001)
        XCTAssertEqual(RainUnit.inches.convert(25.4), 1, accuracy: 0.001)
        XCTAssertEqual(DistanceUnit.nauticalMiles.convert(1852), 1, accuracy: 0.001)
    }

    /// Stale copies audit #11 (12 Dec 2026): the phone's time format is made once, and again
    /// after the region, the 12/24-hour setting or the time zone changed.
    func testDeviceTimeFormatFollowsRegionAndTimeZone() {
        let date = ISO8601DateFormatter().date(from: "2026-10-19T13:05:00Z")!
        let utc = TimeZone(identifier: "UTC")!
        XCTAssertEqual(TimeFormat.deviceFormatter(locale: Locale(identifier: "de_DE"), timeZone: utc).string(from: date), "13:05")
        let american = TimeFormat.deviceFormatter(locale: Locale(identifier: "en_US"), timeZone: utc).string(from: date)
        XCTAssertNotNil(american.range(of: #"^1:05\sPM$"#, options: .regularExpression), american)
        let berlin = TimeFormat.deviceFormatter(locale: Locale(identifier: "de_DE"), timeZone: TimeZone(identifier: "Europe/Berlin")!)
        XCTAssertEqual(berlin.string(from: date), "15:05")
        // Made once; a change notice from the system makes a new one.
        let kept = TimeFormat.deviceFormatter()
        XCTAssertTrue(kept === TimeFormat.deviceFormatter(), "made once")
        NotificationCenter.default.post(name: NSLocale.currentLocaleDidChangeNotification, object: nil)
        XCTAssertFalse(kept === TimeFormat.deviceFormatter(), "made again after the region changed")
        let again = TimeFormat.deviceFormatter()
        NotificationCenter.default.post(name: .NSSystemTimeZoneDidChange, object: nil)
        XCTAssertFalse(again === TimeFormat.deviceFormatter(), "made again after the time zone changed")
    }

    func testTimeAndDateFormats() {
        let date = ISO8601DateFormatter().date(from: "2026-10-19T13:05:00Z")!
        XCTAssertNotNil(TimeFormat.hours24.string(from: date).range(of: #"^\d\d:05$"#, options: .regularExpression))
        XCTAssertNotNil(TimeFormat.hours12.string(from: date).range(of: #"^\d{1,2}:05 (AM|PM)$"#, options: .regularExpression))
        let english = Locale(identifier: "en_GB")
        XCTAssertTrue(DateFormat.iso.string(from: date, locale: english).hasSuffix("2026-10-19"))
        XCTAssertTrue(DateFormat.dayMonthYear.string(from: date, locale: english).hasSuffix("19.10.2026"))
        XCTAssertTrue(DateFormat.monthDayYear.string(from: date, locale: english).hasSuffix("10/19/2026"))
    }

    func testSmallNegativeValuesRoundToZeroWithoutAMinus() {
        XCTAssertFalse(Format.number(-0.3).contains("-"))
        XCTAssertFalse(Format.number(-0.04, digits: 1).contains("-"))
        XCTAssertTrue(Format.number(-0.6).hasPrefix("-") || Format.number(-0.6).hasPrefix("−"))
    }
}
