import CoreGraphics
import CoreLocation
import XCTest

@testable import RowFrog

final class LakeViewTests: XCTestCase {
    /// A 2 x 3 grid with four water cells, two forecast points and two parts.
    private let json = """
        {"lakeId": "test-see", "name": "Test See", "generatedAt": "2026-10-20T12:00:00+00:00", "sample": false,
         "attribution": [],
         "grid": {"south": 47.80, "west": 11.30, "dLat": 0.01, "dLon": 0.01, "cols": 2, "rows": 3, "cellM": 1000,
                  "cells": [0, 1, 3, 5], "cellPoint": [1, 1, 0, 0], "cellZone": [1, 1, 0, 0]},
         "zones": ["north", "south"],
         "outline": [[[11.295, 47.795], [11.315, 47.795], [11.315, 47.825], [11.295, 47.825]]],
         "points": [{"lat": 47.82, "lon": 11.31}, {"lat": 47.80, "lon": 11.305}],
         "clubs": [{"id": "c", "shortName": "Club", "launchPoint": {"lat": 47.80, "lon": 11.30}}],
         "hours": [{"time": "2026-10-20T12:00:00+00:00",
                    "lakeWide": {"light": "green", "reasons": []},
                    "lights": "0012", "wavesMm": [30, 50, 200, 340],
                    "wind": [{"speedMs": 5.0, "gustMs": 7.5, "fromDeg": 180}, {"speedMs": 4.0, "gustMs": 6.0, "fromDeg": 190}],
                    "zones": [{"light": "red", "maxWaveM": 0.34}, {"light": "green", "maxWaveM": 0.05}]}]}
        """

    private func decode() throws -> LakeView {
        try APIClient.decoder.decode(LakeView.self, from: Data(json.utf8))
    }

    /// Screenshot comparison of 27 Dec 2026: the lake map's panel had no "Forecast out of date"
    /// line while the website's had. Tile, map panel and route summary share this line.
    func testAnOldLakeViewSaysItIsOutOfDate() throws {
        let view = try decode()
        XCTAssertNil(view.staleNote(at: view.generatedAt.addingTimeInterval(2 * 3600)))
        let note = try XCTUnwrap(view.staleNote(at: view.generatedAt.addingTimeInterval(4.5 * 3600)))
        XCTAssertTrue(note.hasPrefix("Forecast out of date: from "), note)
        XCTAssertTrue(note.contains(Format.dayTime(view.dataTime)), note)
    }

    /// Stale copies audit #12 (12 Dec 2026): a lake view loaded again while the map is open
    /// keeps the picked time, not its place in the list.
    func testAReloadedLakeViewKeepsThePickedTime() {
        let t = { (h: Int) in Date(timeIntervalSince1970: 1_800_000_000 + Double(h) * 3600) }
        // The newer file starts an hour later: the picked 3 o'clock moves from place 3 to 2.
        XCTAssertEqual(LakeView.hourIndex(keeping: t(3), in: (1...6).map(t), else: 3), 2)
        // The picked hour is over and gone: the first hour.
        XCTAssertEqual(LakeView.hourIndex(keeping: t(0), in: (1...6).map(t), else: 0), 0)
        // Not in the new file (3-hour steps later on): the hour running at that time.
        XCTAssertEqual(LakeView.hourIndex(keeping: t(4), in: [t(1), t(3), t(6)], else: 5), 1)
        // No time known: the old place, kept inside the list.
        XCTAssertEqual(LakeView.hourIndex(keeping: nil, in: (1...3).map(t), else: 7), 2)
        XCTAssertEqual(LakeView.hourIndex(keeping: t(2), in: [], else: 1), 0)
    }

    /// Stale copies audit #12: a newer file for the same hour redraws the lake's colours.
    func testANewerFileForTheSameHourIsDrawnAgain() throws {
        let old = try decode()
        let later = json.replacingOccurrences(
            of: "\"generatedAt\": \"2026-10-20T12:00:00+00:00\"", with: "\"generatedAt\": \"2026-10-20T12:30:00+00:00\"")
        let newer = try APIClient.decoder.decode(LakeView.self, from: Data(later.utf8))
        XCTAssertNotEqual(old.generatedAt, newer.generatedAt)
        XCTAssertNotEqual(
            LakeMapView.shownKey(old, hour: old.hours[0], layer: .light, land: false),
            LakeMapView.shownKey(newer, hour: newer.hours[0], layer: .light, land: false))
        XCTAssertEqual(
            LakeMapView.shownKey(old, hour: old.hours[0], layer: .light, land: false),
            LakeMapView.shownKey(old, hour: old.hours[0], layer: .light, land: false))
    }

    func testStripesCrossTheLakesLongSide() {
        /// A course 3 km long and 100 m wide near Oberschleißheim, turned `degrees` from east.
        func course(_ degrees: Double) -> [[[Double]]] {
            let lat = 48.25, squeeze = cos(lat * .pi / 180), c = cos(degrees * .pi / 180), s = sin(degrees * .pi / 180)
            let corners = [(-0.0135, -0.00045), (0.0135, -0.00045), (0.0135, 0.00045), (-0.0135, 0.00045)]
            return [corners.map { x, y in [11.5 + (x * c - y * s) / squeeze, lat + x * s + y * c] }]
        }
        XCTAssertTrue(LakeView.stripesFall(course(45)), "lies along the usual stripes")
        XCTAssertTrue(LakeView.stripesFall(course(60)))
        XCTAssertFalse(LakeView.stripesFall(course(135)), "already crosses them")
        XCTAssertFalse(LakeView.stripesFall(course(90)), "north-south keeps the usual stripes")
        XCTAssertFalse(LakeView.stripesFall(course(0)), "east-west keeps the usual stripes")
        let round = [[[11.49, 48.24], [11.51, 48.24], [11.51, 48.253], [11.49, 48.253]]]
        XCTAssertFalse(LakeView.stripesFall(round))
        XCTAssertFalse(LakeView.stripesFall([]))
    }

    func testDecodesCellLightsAndWaves() throws {
        let view = try decode()
        let hour = try XCTUnwrap(view.hours.first)
        XCTAssertEqual(hour.lights, [.green, .green, .amber, .red])
        XCTAssertEqual(hour.wave(ofCell: 3), 0.34, accuracy: 0.001)
        XCTAssertEqual(hour.shares[.green] ?? 0, 0.5, accuracy: 0.001)
        XCTAssertEqual(hour.windRange?.max, 5.0)
        XCTAssertEqual(hour.windRange?.gust, 7.5)
    }

    func testFindsTheCellAtACoordinate() throws {
        let grid = try decode().grid
        // Cell 5 is row 2, column 1.
        XCTAssertEqual(grid.cell(at: CLLocationCoordinate2D(latitude: 47.821, longitude: 11.309)), 3)
        XCTAssertEqual(grid.coordinate(ofCell: 3).latitude, 47.82, accuracy: 1e-9)
        // Row 1, column 0 is land.
        XCTAssertNil(grid.cell(at: CLLocationCoordinate2D(latitude: 47.81, longitude: 11.30)))
    }

    func testHeadlineNamesTheCalmestAndRoughestPart() throws {
        let view = try decode()
        XCTAssertEqual(view.headline(for: view.hours[0]), "Calmest in the south, roughest in the north")
    }

    /// Starnberger See, 7 Dec 2026 08:22 (owner's shot): an amber DWD fog warning
    /// for the whole lake, fog only in the north. Every square and part is at least
    /// amber, the north stays red, and the headline names the fog, not "roughest".
    func testAnAmberOfficialWarningMakesTheWholeLakeAtLeastAmber() throws {
        let source = """
            {"lakeId": "warn-see", "name": "Warn See", "generatedAt": "2026-12-07T07:00:00+00:00", "sample": false,
             "attribution": [],
             "grid": {"south": 47.80, "west": 11.30, "dLat": 0.01, "dLon": 0.01, "cols": 1, "rows": 3, "cellM": 1000,
                      "cells": [0, 1, 2], "cellPoint": [1, 1, 0], "cellZone": [0, 0, 1]},
             "zones": ["south", "north"],
             "outline": [[[11.295, 47.795], [11.305, 47.795], [11.305, 47.825], [11.295, 47.825]]],
             "points": [],
             "clubs": [],
             "hours": [{"time": "2026-12-07T07:00:00+00:00",
                        "lakeWide": {"light": "amber", "reasons": [{"condition": "weather_warning", "topic": "fog", "light": "amber"}]},
                        "lights": "002", "wavesMm": [10, 10, 20],
                        "wind": [{"speedMs": 1.0, "gustMs": 2.0, "fromDeg": 315, "other": 2, "visM": 400, "storm": 0},
                                 {"speedMs": 1.0, "gustMs": 2.0, "fromDeg": 315, "other": 0, "visM": 4900, "storm": 0}],
                        "zones": [{"light": "green", "maxWaveM": 0.01}, {"light": "red", "maxWaveM": 0.02}]}]}
            """
        let view = try APIClient.decoder.decode(LakeView.self, from: Data(source.utf8))
        let hour = view.hours[0]
        XCTAssertEqual(hour.lakeWide.floor, .amber)
        XCTAssertEqual(hour.lights, [.amber, .amber, .red])
        XCTAssertEqual(hour.zones.map(\.light), [.amber, .red])
        XCTAssertEqual(view.headline(for: hour), "Fog in the north, row with care elsewhere")
        // The last hour before sunset and cold water leave the squares their own colours.
        let sunset = LakeWide(light: .amber, reasons: [Reason(condition: "sunset_soon", light: .amber)])
        XCTAssertEqual(sunset.floor, .green)
        XCTAssertEqual(LakeWide(light: .amber, reasons: [Reason(condition: "cold_water", light: .amber)]).floor, .green)
    }

    /// Decision 0130: a warning of the northern shore towns only colours the north,
    /// gets its own banner line and is named in the headline.
    func testAPartsOwnWarningColoursOnlyThatPart() throws {
        let source = """
            {"lakeId": "warn-see", "name": "Warn See", "generatedAt": "2026-12-07T07:00:00+00:00", "sample": false,
             "attribution": [],
             "grid": {"south": 47.80, "west": 11.30, "dLat": 0.01, "dLon": 0.01, "cols": 1, "rows": 3, "cellM": 1000,
                      "cells": [0, 1, 2], "cellPoint": [1, 1, 0], "cellZone": [0, 0, 1]},
             "zones": ["south", "north"],
             "outline": [[[11.295, 47.795], [11.305, 47.795], [11.305, 47.825], [11.295, 47.825]]],
             "points": [],
             "clubs": [],
             "hours": [{"time": "2026-12-07T07:00:00+00:00",
                        "lakeWide": {"light": "green", "reasons": []},
                        "zoneWide": [{"light": "green", "reasons": []},
                                     {"light": "amber", "reasons": [{"condition": "weather_warning", "topic": "fog", "light": "amber"}]}],
                        "lights": "000", "wavesMm": [10, 10, 20],
                        "wind": [{"speedMs": 1.0, "gustMs": 2.0, "fromDeg": 315, "other": 0, "visM": 4900, "storm": 0},
                                 {"speedMs": 1.0, "gustMs": 2.0, "fromDeg": 315, "other": 0, "visM": 4900, "storm": 0}],
                        "zones": [{"light": "green", "maxWaveM": 0.01}, {"light": "green", "maxWaveM": 0.02}]}]}
            """
        let view = try APIClient.decoder.decode(LakeView.self, from: Data(source.utf8))
        let hour = view.hours[0]
        XCTAssertNil(hour.warning(ofZone: 0))
        XCTAssertEqual(hour.warning(ofZone: 1)?.reasons.first?.label, "Fog warning")
        XCTAssertEqual(hour.zones.map(\.light), [.green, .amber])
        XCTAssertEqual(view.headline(for: hour), "Fog warning in the north, good to row elsewhere")
        // With a boat's own limits the squares are worked out again, and the north keeps its warning.
        var hourCells = hour
        hourCells.lights = [.green, .green, .green]
        hourCells.applyWarningFloor(cellZone: view.grid.cellZone)
        XCTAssertEqual(hourCells.lights, [.green, .green, .amber])
    }

    /// MRC 1880, 24 Dec 2026 09:33 (owner's shot): a red DWD rain warning for the whole
    /// lake and red wind in every part. The headline names the wind first and the
    /// warning follows as an addition (decision 0136); with calm water it stays plain.
    func testARedLakeNamesItsOwnWindFirst() throws {
        func view(speed: Double, gust: Double, wavesMm: Int) throws -> LakeView {
            let source = """
                {"lakeId": "warn-see", "name": "Warn See", "generatedAt": "2026-12-24T08:00:00+00:00", "sample": false,
                 "attribution": [],
                 "grid": {"south": 47.80, "west": 11.30, "dLat": 0.01, "dLon": 0.01, "cols": 1, "rows": 3, "cellM": 1000,
                          "cells": [0, 1, 2], "cellPoint": [1, 1, 0], "cellZone": [0, 0, 1]},
                 "zones": ["south", "north"],
                 "outline": [[[11.295, 47.795], [11.305, 47.795], [11.305, 47.825], [11.295, 47.825]]],
                 "points": [],
                 "clubs": [],
                 "hours": [{"time": "2026-12-24T08:00:00+00:00",
                            "lakeWide": {"light": "red", "reasons": [{"condition": "weather_warning", "topic": "rain", "light": "red"}]},
                            "lights": "222", "wavesMm": [\(wavesMm), \(wavesMm), \(wavesMm)],
                            "wind": [{"speedMs": \(speed), "gustMs": \(gust), "fromDeg": 270, "other": 0, "visM": 30000, "storm": 0},
                                     {"speedMs": \(speed), "gustMs": \(gust), "fromDeg": 270, "other": 0, "visM": 30000, "storm": 0}],
                            "zones": [{"light": "red", "maxWaveM": 0.01}, {"light": "red", "maxWaveM": 0.01}]}]}
                """
            return try APIClient.decoder.decode(LakeView.self, from: Data(source.utf8))
        }
        let windy = try view(speed: 9, gust: 15, wavesMm: 20)
        XCTAssertEqual(windy.ownRedCause(for: windy.hours[0]), .wind)
        XCTAssertEqual(windy.headline(for: windy.hours[0]), "Too much wind on the whole lake: stay ashore")
        let calm = try view(speed: 1, gust: 2, wavesMm: 10)
        XCTAssertNil(calm.ownRedCause(for: calm.hours[0]))
        XCTAssertEqual(calm.headline(for: calm.hours[0]), "Stay ashore on the whole lake")
    }

    func testRasterHasOnePixelPerCell() throws {
        let view = try decode()
        let image = try XCTUnwrap(LakeRaster.image(view, hour: view.hours[0], layer: .light))
        XCTAssertEqual(image.width, 2)
        XCTAssertEqual(image.height, 3)
    }

    /// With fog and storms per point, the rowing light is drawn finer than the
    /// cells (owner's pick B, 12 Nov 2026): 8 pixels per cell side here, and a
    /// cell's centre keeps the cell's own light.
    func testRowingLightIsDrawnFinerThanTheCells() throws {
        let fine = json.replacingOccurrences(of: "\"fromDeg\": 180}", with: "\"fromDeg\": 180, \"other\": 0}")
            .replacingOccurrences(of: "\"fromDeg\": 190}", with: "\"fromDeg\": 190, \"other\": 0}")
        let view = try APIClient.decoder.decode(LakeView.self, from: Data(fine.utf8))
        let image = try XCTUnwrap(LakeRaster.image(view, hour: view.hours[0], layer: .light))
        XCTAssertEqual(image.width, 16)
        XCTAssertEqual(image.height, 24)
        let bytes = try XCTUnwrap(image.dataProvider?.data as Data?)
        func pixel(_ x: Int, _ y: Int) -> [UInt8] {
            let j = (y * image.width + x) * 4
            return Array(bytes[j..<j + 3])
        }
        // Cell 5 (top right, waves 0.34 m) is red at its centre; cell 0 (bottom left, 0.03 m) green.
        XCTAssertEqual(pixel(12, 4), [255, 59, 48])
        XCTAssertEqual(pixel(4, 20), [52, 199, 89])
        XCTAssertEqual(bytes[(12 * image.width + 12) * 4 + 3], 255, "cell 3 (middle right) is water and drawn")
        // The waves and wind layers stay one pixel per cell.
        XCTAssertEqual(LakeRaster.image(view, hour: view.hours[0], layer: .waves)?.width, 2)
    }

    /// Starnberger See, 12 Nov 2026, 23:00: cells at "25 cm" were red from the server
    /// (over the 0.25 m limit before rounding) but amber by the rounded waves, so each
    /// stayed red as a hard square on the zoomed-in map (owner's shot).
    func testACellRedOnlyByTheWavesRoundingIsNotKeptAsASquare() throws {
        let rounded = json.replacingOccurrences(of: "\"fromDeg\": 180}", with: "\"fromDeg\": 180, \"other\": 0}")
            .replacingOccurrences(of: "\"fromDeg\": 190}", with: "\"fromDeg\": 190, \"other\": 0}")
            .replacingOccurrences(of: "\"lights\": \"0012\", \"wavesMm\": [30, 50, 200, 340]", with: "\"lights\": \"0022\", \"wavesMm\": [30, 50, 250, 340]")
        let view = try APIClient.decoder.decode(LakeView.self, from: Data(rounded.utf8))
        let image = try XCTUnwrap(LakeRaster.image(view, hour: view.hours[0], layer: .light))
        let bytes = try XCTUnwrap(image.dataProvider?.data as Data?)
        // Cell 3 (middle right) is amber at its centre, as its 25 cm say, not a red square.
        let j = (12 * image.width + 12) * 4
        XCTAssertEqual(Array(bytes[j..<j + 3]), [255, 149, 0])
    }

    /// Starnberger See, 11 Dec 2026, 13:00 (owner's shots): gusts of exactly 7.0 m/s at a forecast point,
    /// the cold-water gust limit (8 − 1 m/s), made the cell on that point amber on the backend. The file gives
    /// the point to 5 decimals, 0.7 m off the cell's middle; blended there the gusts came to 6.9999, so the
    /// backend's amber was kept as one hard square in a green lake. A cell on a point now gets the point's
    /// own values, as on the backend, and the amber shrinks to the point itself.
    func testACellOnAPointAtTheLimitIsNotKeptAsASquare() throws {
        let dLat = 0.0021260176723606585, dLon = 0.003171711716630566
        func at(_ row: Int, _ col: Int) -> String {
            let lat = ((47.9 + Double(row) * dLat) * 1e5).rounded() / 1e5, lon = ((11.3 + Double(col) * dLon) * 1e5).rounded() / 1e5
            return "{\"lat\": \(lat), \"lon\": \(lon)}"
        }
        func wind(_ gust: Double) -> String {
            "{\"speedMs\": 2.5, \"gustMs\": \(gust), \"fromDeg\": 240, \"other\": 0, \"visM\": null, \"storm\": 0, \"rainMm\": 0.0, \"hail\": false}"
        }
        let source = """
            {"lakeId": "test-see", "name": "Test See", "generatedAt": "2026-12-11T12:00:50+00:00", "sample": false,
             "attribution": [], "waterC": 5.7,
             "grid": {"south": 47.9, "west": 11.3, "dLat": \(dLat), "dLon": \(dLon), "cols": 3, "rows": 3, "cellM": 236,
                      "cells": [0, 1, 2, 3, 4, 5, 6, 7, 8], "cellPoint": [1, 1, 2, 1, 0, 2, 3, 3, 4], "cellZone": [0, 0, 0, 0, 0, 0, 0, 0, 0]},
             "zones": ["middle"], "outline": [], "clubs": [],
             "points": [\(at(1, 1)), \(at(0, 0)), \(at(0, 2)), \(at(2, 0)), \(at(2, 2))],
             "hours": [{"time": "2026-12-11T12:00:00+00:00", "lakeWide": {"light": "green", "reasons": []},
                        "lights": "000010000", "wavesMm": [90, 90, 90, 90, 90, 90, 90, 90, 90],
                        "wind": [\(wind(7.0)), \(wind(6.2)), \(wind(6.2)), \(wind(6.2)), \(wind(6.2))],
                        "zones": [{"light": "amber", "maxWaveM": 0.09}]}]}
            """
        let view = try APIClient.decoder.decode(LakeView.self, from: Data(source.utf8))
        let image = try XCTUnwrap(LakeRaster.image(view, hour: view.hours[0], layer: .light))
        let bytes = try XCTUnwrap(image.dataProvider?.data as Data?)
        let k = image.width / 3
        // The middle cell's block: its corners and middle are green, no longer one amber square.
        for (x, y) in [(k, k), (2 * k - 1, k), (k, 2 * k - 1), (2 * k - 1, 2 * k - 1), (k + k / 2, k + k / 2)] {
            let j = (y * image.width + x) * 4
            XCTAssertEqual(Array(bytes[j..<j + 3]), [52, 199, 89], "pixel \(x),\(y)")
        }
    }

    /// Fog is judged per pixel from the blended visibility too, when the backend
    /// says what its combined light is made of (owner, 12 Nov 2026).
    func testFogIsDrawnFineFromTheVisibility() throws {
        let foggy = json.replacingOccurrences(of: "\"fromDeg\": 180}", with: "\"fromDeg\": 180, \"other\": 2, \"visM\": 300, \"storm\": 0}")
            .replacingOccurrences(of: "\"fromDeg\": 190}", with: "\"fromDeg\": 190, \"other\": 2, \"visM\": 300, \"storm\": 0}")
        let view = try APIClient.decoder.decode(LakeView.self, from: Data(foggy.utf8))
        let image = try XCTUnwrap(LakeRaster.image(view, hour: view.hours[0], layer: .light))
        XCTAssertEqual(image.width, 16)
        let bytes = try XCTUnwrap(image.dataProvider?.data as Data?)
        // Cell 0 (bottom left) has calm water but 300 m visibility: red.
        let j = (20 * image.width + 4) * 4
        XCTAssertEqual(Array(bytes[j..<j + 3]), [255, 59, 48])
    }

    /// Fog along both shores turns every part red while the open water is
    /// clear: the lines say why and where (owner, 12 Nov 2026).
    func testZoneNotesSayFogNearTheShoreWhileOpenWaterIsClear() throws {
        // 5 x 4 squares, all water: the outer ring (distance 1) red from fog, the six inner ones green.
        let lights = (0..<20).map { i in [6, 7, 8, 11, 12, 13].contains(i) ? "0" : "2" }.joined()
        let foggy = """
            {"lakeId": "fog-see", "name": "Fog See", "generatedAt": "2026-11-12T09:00:00+00:00", "sample": false,
             "attribution": [],
             "grid": {"south": 47.80, "west": 11.30, "dLat": 0.01, "dLon": 0.01, "cols": 5, "rows": 4, "cellM": 1000,
                      "cells": [\((0..<20).map(String.init).joined(separator: ", "))],
                      "cellPoint": [\(Array(repeating: "0", count: 20).joined(separator: ", "))],
                      "cellZone": [1, 1, 1, 1, 1, 1, 1, 1, 1, 1, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0]},
             "zones": ["north", "south"],
             "outline": [[[11.295, 47.795], [11.345, 47.795], [11.345, 47.835], [11.295, 47.835]]],
             "points": [{"lat": 47.815, "lon": 11.32}],
             "clubs": [],
             "hours": [{"time": "2026-11-12T09:00:00+00:00",
                        "lakeWide": {"light": "green", "reasons": []},
                        "lights": "\(lights)", "wavesMm": [\(Array(repeating: "10", count: 20).joined(separator: ", "))],
                        "wind": [{"speedMs": 1.0, "gustMs": 2.0, "fromDeg": 315, "other": 2, "visM": 300, "storm": 0}],
                        "zones": [{"light": "red", "maxWaveM": 0.01}, {"light": "red", "maxWaveM": 0.01}]}]}
            """
        let view = try APIClient.decoder.decode(LakeView.self, from: Data(foggy.utf8))
        let hour = view.hours[0]
        XCTAssertEqual(view.shoreDistance(), [1, 1, 1, 1, 1, 1, 2, 2, 2, 1, 1, 2, 2, 2, 1, 1, 1, 1, 1, 1])
        let notes = view.zoneNotes(for: hour)
        XCTAssertEqual(notes.count, 3, "two parts and the whole lake")
        XCTAssertEqual(notes[0], LakeZoneNote(light: .red, cause: "Fog", place: .shore, rest: .green))
        XCTAssertEqual(notes[0].text, "Fog near the shore, open water clear")
        // The part's values: waves, wind, and the lowest visibility in red.
        let values = view.zoneValues(0, hour: hour)
        XCTAssertEqual(values.map(\.name), ["Waves", "Wind", "Visibility"])
        XCTAssertEqual(values.map(\.light), [.green, .green, .red])
        XCTAssertEqual(values[0].text, Format.waves(0.01))
        XCTAssertEqual(view.headline(for: hour), "Fog near the shore: stay ashore")
    }

    /// The lake tile's table shows each part's numbers and where its wind comes
    /// from (owner's H1, 12 Nov 2026); the values match the line layout's.
    func testZoneReadingGivesTheNumbersAndTheWindDirection() throws {
        let fogLights = String(repeating: "2", count: 20)
        let source = """
            {"lakeId": "dir-see", "name": "Dir See", "generatedAt": "2026-11-12T09:00:00+00:00", "sample": false,
             "attribution": [],
             "grid": {"south": 47.80, "west": 11.30, "dLat": 0.01, "dLon": 0.01, "cols": 5, "rows": 4, "cellM": 1000,
                      "cells": [\((0..<20).map(String.init).joined(separator: ", "))],
                      "cellPoint": [\(Array(repeating: "0", count: 20).joined(separator: ", "))],
                      "cellZone": [\(Array(repeating: "0", count: 20).joined(separator: ", "))]},
             "zones": ["whole"],
             "outline": [[[11.295, 47.795], [11.345, 47.795], [11.345, 47.835], [11.295, 47.835]]],
             "points": [{"lat": 47.815, "lon": 11.32}],
             "clubs": [],
             "hours": [{"time": "2026-11-12T09:00:00+00:00",
                        "lakeWide": {"light": "green", "reasons": []},
                        "lights": "\(fogLights)", "wavesMm": [\(Array(repeating: "60", count: 20).joined(separator: ", "))],
                        "wind": [{"speedMs": 3.0, "gustMs": 4.0, "fromDeg": 45, "other": 2, "visM": 300, "storm": 0}],
                        "zones": [{"light": "red", "maxWaveM": 0.06}]}]}
            """
        let view = try APIClient.decoder.decode(LakeView.self, from: Data(source.utf8))
        let r = try XCTUnwrap(view.zoneReading(0, hour: view.hours[0]))
        XCTAssertEqual(try XCTUnwrap(r.fromDeg), 45, accuracy: 0.5)
        XCTAssertEqual(r.speedMs, 3.0)
        XCTAssertEqual(r.gustMs, 4.0)
        XCTAssertEqual(r.visM, 300)
        XCTAssertEqual(r.visLight, .red)
        XCTAssertEqual(
            view.zoneValues(0, hour: view.hours[0]).map(\.text),
            [Format.waves(r.waveM), Format.windRange(3, 4), Format.distance(300)])
    }

    /// The direction averages as vectors, so north-west and north-east give north, not south.
    func testZoneWindDirectionAveragesAsVectors() throws {
        let from = LakeZoneReading.meanFrom([
            LakeWind(speedMs: 3, gustMs: 4, fromDeg: 315, other: nil, visM: nil, storm: nil, rainMm: nil, hail: nil),
            LakeWind(speedMs: 3, gustMs: 4, fromDeg: 45, other: nil, visM: nil, storm: nil, rainMm: nil, hail: nil),
        ])
        let deg = try XCTUnwrap(from)
        XCTAssertTrue(deg < 0.5 || deg > 359.5, "\(deg)")
        XCTAssertNil(LakeZoneReading.meanFrom([]))
        // The lines' arrow points where the wind blows: from NE (45°) is ↙, from S is ↑.
        XCTAssertEqual(LakeZoneTable.arrowGlyph(towardDeg: 45 + 180), "↙")
        XCTAssertEqual(LakeZoneTable.arrowGlyph(towardDeg: 180 + 180), "↑")
        XCTAssertEqual(LakeZoneTable.arrowGlyph(towardDeg: 359), "↑")
    }

    /// The map draws pictures into its tiles without smoothing: once a pixel
    /// covers more than about 1.5 screen points it is smoothed first, so the
    /// finer rowing light shows no steps when zoomed in (owner, 12 Nov 2026).
    func testLakePictureIsSmoothedOnceAPixelIsWiderThanAPointAndAHalf() throws {
        let ctx = try XCTUnwrap(
            CGContext(
                data: nil, width: 4, height: 4, bitsPerComponent: 8, bytesPerRow: 0,
                space: CGColorSpace(name: CGColorSpace.sRGB)!, bitmapInfo: CGImageAlphaInfo.premultipliedLast.rawValue))
        let image = try XCTUnwrap(ctx.makeImage())
        let rect = CGRect(x: 0, y: 0, width: 400, height: 400)  // 100 map points a pixel
        // Zoomed out: a pixel is 1 screen point, drawn as it is.
        let (far, _) = LakeRenderer.part(of: image, in: rect, for: rect, zoomScale: 0.01)
        XCTAssertEqual(far?.width, 4)
        // Zoomed in: a pixel is 10 screen points, scaled up 7 times first.
        let (near, into) = LakeRenderer.part(of: image, in: rect, for: rect, zoomScale: 0.1)
        XCTAssertEqual(near?.width, 28)
        XCTAssertEqual(into, rect)
    }

    func testWaveColoursRiseWithTheLimits() {
        let small = RowingLimits(boat: .small)
        XCTAssertGreaterThan(LakeRaster.waveColor(0.3, small).r, LakeRaster.waveColor(0, small).r)
        XCTAssertEqual(LakeRaster.waveColor(0.25, small).g, LakeRaster.red.g, accuracy: 0.5)
    }

    func testWindRelationToTheBoat() {
        XCTAssertEqual(WindRelation(heading: 0, windFrom: 10), .head)
        XCTAssertEqual(WindRelation(heading: 0, windFrom: 180), .tail)
        XCTAssertEqual(WindRelation(heading: 350, windFrom: 80), .cross)
        XCTAssertEqual(WindRelation(heading: 270, windFrom: 100), .tail)
    }

    func testRoutePlanOutAndBack() throws {
        let view = try decode()
        let start = CLLocationCoordinate2D(latitude: 47.80, longitude: 11.30)
        let turn = CLLocationCoordinate2D(latitude: 47.82, longitude: 11.31)
        let once = try XCTUnwrap(RoutePlanner(view: view, waypoints: [start, turn], outAndBack: false))
        let both = try XCTUnwrap(RoutePlanner(view: view, waypoints: [start, turn], outAndBack: true))
        XCTAssertEqual(both.distanceM, 2 * once.distanceM, accuracy: 1)

        let plan = both.plan(start: view.hours[0].time, paceSecondsPer500: 150)
        // 500 m in 150 s is 3.33 m/s.
        XCTAssertEqual(plan.end.timeIntervalSince(plan.start), both.distanceM / (500.0 / 150), accuracy: 1)
        XCTAssertFalse(plan.beyondForecast)
        XCTAssertEqual(plan.worstLight, .red, "the route reaches the red cell at the turn")
        XCTAssertEqual(plan.maxWaveM, 0.34, accuracy: 0.001)
        XCTAssertEqual(plan.segments.first?.light, .green)
        XCTAssertGreaterThan(plan.segments.count, 1)
        // The way out heads north into a wind from the south: tailwind.
        XCTAssertEqual(plan.stops.first?.relation, .tail)
    }

    func testRoutePlanOnARiverCountsWithTheCurrent() throws {
        var view = try decode()
        // The river flows north along the route out.
        view.section = RiverSection(place: "Test", waterway: "river", lengthKm: 3, flow: [[[11.30, 47.80], [11.31, 47.82]]])
        view.currentMs = 1
        let start = CLLocationCoordinate2D(latitude: 47.80, longitude: 11.30)
        let turn = CLLocationCoordinate2D(latitude: 47.82, longitude: 11.31)
        let once = try XCTUnwrap(RoutePlanner(view: view, waypoints: [start, turn], outAndBack: false))
        let both = try XCTUnwrap(RoutePlanner(view: view, waypoints: [start, turn], outAndBack: true))
        let speed = 500.0 / 150
        let down = once.plan(start: view.hours[0].time, paceSecondsPer500: 150)
        XCTAssertEqual(down.end.timeIntervalSince(down.start), once.distanceM / (speed + 1), accuracy: 1)
        let round = both.plan(start: view.hours[0].time, paceSecondsPer500: 150)
        XCTAssertEqual(round.end.timeIntervalSince(round.start), once.distanceM / (speed + 1) + once.distanceM / (speed - 1), accuracy: 2)
        XCTAssertEqual(round.currentMs, 1)
        XCTAssertFalse(round.noHeadway)
        // Against a current faster than the boat.
        view.currentMs = 3.5
        let hard = try XCTUnwrap(RoutePlanner(view: view, waypoints: [start, turn], outAndBack: true)).plan(start: view.hours[0].time, paceSecondsPer500: 150)
        XCTAssertTrue(hard.noHeadway)
    }

    func testRouteNeedsTwoPoints() throws {
        let view = try decode()
        XCTAssertNil(RoutePlanner(view: view, waypoints: [CLLocationCoordinate2D(latitude: 47.8, longitude: 11.3)], outAndBack: true))
    }

    func testPaceFormat() {
        XCTAssertEqual(Format.pace(135), "2:15")
        XCTAssertEqual(Format.pace(90), "1:30")
    }

    func testRouteLegsSitSideBySide() {
        // Out east and back west: on screen (y down) the way out sits below, the way back above.
        let out = RouteLineRenderer.shifted([CGPoint(x: 0, y: 0), CGPoint(x: 10, y: 0)], by: 3)
        let back = RouteLineRenderer.shifted([CGPoint(x: 10, y: 0), CGPoint(x: 0, y: 0)], by: 3)
        XCTAssertEqual(out.map(\.y), [3, 3])
        XCTAssertEqual(back.map(\.y), [-3, -3])
        XCTAssertEqual(out.map(\.x), [0, 10])
    }

    func testRouteLoopClosesNearTheStart() {
        let start = CLLocationCoordinate2D(latitude: 47.99, longitude: 11.34)
        var points = [start]
        points = RouteEdit.add(CLLocationCoordinate2D(latitude: 47.98, longitude: 11.34), to: points)
        // Only one turning point yet: a point near the start is just another point.
        points = RouteEdit.add(CLLocationCoordinate2D(latitude: 47.9901, longitude: 11.3401), to: points)
        XCTAssertFalse(RouteEdit.isLoop(points))
        points.removeLast()
        points = RouteEdit.add(CLLocationCoordinate2D(latitude: 47.98, longitude: 11.35), to: points)
        // 30 m from the start closes the loop on the start itself.
        points = RouteEdit.add(CLLocationCoordinate2D(latitude: 47.99027, longitude: 11.34), to: points)
        XCTAssertTrue(RouteEdit.isLoop(points))
        XCTAssertEqual(points.count, 4)
        XCTAssertEqual(points.last?.latitude, start.latitude)
        // A closed loop takes no more points.
        XCTAssertEqual(RouteEdit.add(CLLocationCoordinate2D(latitude: 47.97, longitude: 11.34), to: points).count, 4)
        // Opened again (way back "one way" or "out and back"), it ends at the last turning point.
        let opened = RouteEdit.open(points)
        XCTAssertFalse(RouteEdit.isLoop(opened))
        XCTAssertEqual(opened.count, 3)
        XCTAssertEqual(RouteEdit.close(opened).count, 4)
        XCTAssertEqual(RouteEdit.open(opened).count, 3)
    }

    func testRouteEditRemoveAndMove() {
        let s = CLLocationCoordinate2D(latitude: 47.99, longitude: 11.34)
        let a = CLLocationCoordinate2D(latitude: 47.98, longitude: 11.34)
        let b = CLLocationCoordinate2D(latitude: 47.98, longitude: 11.35)
        let loop = RouteEdit.close([s, a, b])
        XCTAssertEqual(loop.count, 4)
        // Removing a turning point from a triangle leaves an open route.
        let open = RouteEdit.remove(at: 1, from: loop)
        XCTAssertEqual(open.count, 2)
        XCTAssertFalse(RouteEdit.isLoop(open))
        // The start can't be removed or moved.
        XCTAssertEqual(RouteEdit.remove(at: 0, from: loop).count, 4)
        XCTAssertEqual(RouteEdit.move(at: 0, to: a, in: loop)[0].latitude, s.latitude)
        XCTAssertEqual(RouteEdit.move(at: 2, to: a, in: loop)[2].longitude, a.longitude)
    }

    func testWindArrowsOnWaterAndLand() {
        // A 100 x 100 lake in a 300 x 300 area, arrows 10 apart.
        let water = CGPath(rect: CGRect(x: 0, y: 0, width: 100, height: 100), transform: nil)
        let samples = [WindArrows.Sample(point: CGPoint(x: 50, y: 50), towardDeg: 90, speedMs: 4)]
        let area = CGRect(x: -100, y: -100, width: 300, height: 300)
        // With the weather map's wind on land, the whole area gets arrows: the lake's on the water, the map's on land.
        let arrows = WindArrows.arrows(in: area, spacing: 10, water: water, from: samples, land: { _ in (0, 3) })
        XCTAssertEqual(arrows.count, 900)
        XCTAssertTrue(arrows.contains { a in a.at.x < -80 && a.at.y < -80 })
        for a in arrows {
            // Points right on the shore line could count either way.
            if a.at.x == 0 || a.at.x == 100 { continue }
            let inside = a.at.x > 0 && a.at.x < 100 && a.at.y > 0 && a.at.y < 100
            XCTAssertEqual(a.ashore, !inside)
            XCTAssertEqual(a.towardDeg, inside ? 90 : 0, accuracy: 0.001)
        }
        // Without it, only the water.
        XCTAssertTrue(WindArrows.arrows(in: area, spacing: 10, water: water, from: samples).allSatisfy { !$0.ashore })
        // Near the shore the land's wind fades in from the lake's: halfway at half the blend distance.
        let shore = WindArrows.Shore(rings: [[CGPoint(x: 0, y: 0), CGPoint(x: 100, y: 0), CGPoint(x: 100, y: 100), CGPoint(x: 0, y: 100)]])
        XCTAssertEqual(shore.distance(to: CGPoint(x: -10, y: 50), within: 20) ?? 0, 10, accuracy: 0.001)
        XCTAssertNil(shore.distance(to: CGPoint(x: -30, y: 50), within: 20))
        let half = WindArrows.mix((90, 4), (0, 2), 0.5)
        XCTAssertEqual(half.towardDeg, 45, accuracy: 0.001)
        XCTAssertEqual(half.speedMs, 3, accuracy: 0.001)
        let blended = WindArrows.arrows(
            in: area, spacing: 10, water: water, from: samples, land: { _ in (0, 3) },
            shore: shore, blend: 20)
        for a in blended where a.ashore {
            guard let d = shore.distance(to: a.at, within: 20) else {
                XCTAssertEqual(a.towardDeg, 0, accuracy: 0.001)
                continue
            }
            XCTAssertEqual(a.speedMs, 4 + (3 - 4) * Double(d / 20), accuracy: 0.001)
        }
        // Opposite winds of equal weight don't make a strong wind sideways.
        let two = [
            WindArrows.Sample(point: CGPoint(x: 0, y: 0), towardDeg: 0, speedMs: 5),
            WindArrows.Sample(point: CGPoint(x: 10, y: 0), towardDeg: 10, speedMs: 5),
        ]
        XCTAssertEqual(WindArrows.wind(at: CGPoint(x: 5, y: 0), from: two)?.towardDeg ?? 0, 5, accuracy: 0.01)
    }

    func testWholeLakeStripes() {
        func wide(_ reasons: [(String, Light)]) -> LakeWide {
            let r = reasons.map { Reason(condition: $0.0, light: $0.1) }
            return LakeWide(light: r.map(\.light).max() ?? .green, reasons: r)
        }
        XCTAssertNil(wide([]).stripes)
        XCTAssertEqual(wide([("daylight", .red)]).stripes, .red)
        XCTAssertEqual(wide([("twilight", .amber)]).stripes, .amber)
        XCTAssertEqual(wide([("lake_strong_wind", .amber)]).stripes, .amber)
        XCTAssertEqual(wide([("weather_warning", .amber), ("cold_water", .amber)]).stripes, .amber)
        // Cold water alone stays in the panel: no stripes for months on end.
        XCTAssertNil(wide([("cool_water", .amber)]).stripes)
        XCTAssertNil(wide([("cold_water", .amber), ("single_cold", .amber), ("freezing_water", .amber)]).stripes)
    }

    /// The sunrise hour turns from "sun down" to green inside the hour: the tile, satellite card and
    /// lake map must not keep the greyed picture (owner's shot, 9 Dec 2026, 07:54 CET).
    func testSunriseRedrawsTheGreyedLake() throws {
        var hour = try XCTUnwrap(decode().hours.first)
        hour.lakeWide = LakeWide(light: .red, reasons: [Reason(condition: "daylight", light: .red)])
        let dark = LakeRaster.drawnFor(hour, layer: .light)
        hour.lakeWide = LakeWide(light: .green, reasons: [])
        XCTAssertNotEqual(dark, LakeRaster.drawnFor(hour, layer: .light))
        // The waves are not greyed, so their picture stays.
        XCTAssertEqual(LakeRaster.drawnFor(hour, layer: .waves), "")
    }

    /// One green everywhere: the tile, the satellite card and the lake map cover the map equally (owner, 9 Dec 2026).
    func testOneWaterOpacity() {
        XCTAssertEqual(LakeRaster.waterOpacity, 0.72)
    }

    func testRouteEditInsertOnAStretch() {
        let s = CLLocationCoordinate2D(latitude: 47.99, longitude: 11.34)
        let a = CLLocationCoordinate2D(latitude: 47.98, longitude: 11.34)
        let b = CLLocationCoordinate2D(latitude: 47.98, longitude: 11.35)
        let mid = CLLocationCoordinate2D(latitude: 47.985, longitude: 11.34)
        let route = RouteEdit.insert(mid, at: 1, in: [s, a, b])
        XCTAssertEqual(route.map(\.latitude), [s.latitude, mid.latitude, a.latitude, b.latitude])
        // On a loop the stretch back to the start takes a point too, and it stays a loop.
        let loop = RouteEdit.insert(mid, at: 3, in: RouteEdit.close([s, a, b]))
        XCTAssertEqual(loop.count, 5)
        XCTAssertTrue(RouteEdit.isLoop(loop))
        // Nothing goes before the start or after the end.
        XCTAssertEqual(RouteEdit.insert(mid, at: 0, in: [s, a]).count, 2)
        XCTAssertEqual(RouteEdit.insert(mid, at: 2, in: [s, a]).count, 2)
        // The distance from a touch to a drawn stretch.
        XCTAssertEqual(LakeMapView.Coordinator.distance(from: CGPoint(x: 5, y: 3), toSegment: .zero, CGPoint(x: 10, y: 0)), 3, accuracy: 0.001)
        XCTAssertEqual(LakeMapView.Coordinator.distance(from: CGPoint(x: 14, y: 3), toSegment: .zero, CGPoint(x: 10, y: 0)), 5, accuracy: 0.001)
    }
}
