import XCTest

@testable import RowFrog

/// Runs testdata/states/first-start.json, the cases the website's tests run too,
/// through the first-start chart (Charts/first-start.json), so the safety notice,
/// the tour and What's new come in the same order in the app and on rowfrog.com.
final class FirstStartGateTests: XCTestCase {
    private struct Table: Decodable {
        struct Stored: Decodable {
            var safetyAccepted: Bool
            var tourSeen: Bool
            var whatsNewSeen: Bool
            var clubs: Int
        }
        struct Expect: Decodable {
            let taken: Bool?
            let page: String?
            let actions: [String]?
        }
        struct Step: Decodable {
            let send: String
            let clubs: Int?
            let expect: Expect?
        }
        struct Case: Decodable {
            let name: String
            let start: Stored
            let steps: [Step]
        }
        let cases: [Case]
    }

    /// What the device has stored, with the table's guards and actions on it.
    private final class Device {
        var stored: Table.Stored
        var ran: [String] = []
        init(_ start: Table.Stored) { stored = start }

        func allows(_ name: String) -> Bool {
            switch name {
            case "safetyNeeded": return !stored.safetyAccepted
            case "tourNeeded": return !stored.tourSeen
            case "whatsNewReady": return stored.tourSeen && !stored.whatsNewSeen && stored.clubs > 0
            default:
                XCTFail("no guard \(name)")
                return false
            }
        }

        func perform(_ name: String) {
            ran.append(name)
            switch name {
            case "acceptSafety": stored.safetyAccepted = true
            case "markTourSeen":
                stored.tourSeen = true
                stored.whatsNewSeen = true
            case "markWhatsNewSeen": stored.whatsNewSeen = true
            default: XCTFail("no action \(name)")
            }
        }
    }

    private static let root = URL(fileURLWithPath: #filePath)
        .deletingLastPathComponent().deletingLastPathComponent().deletingLastPathComponent()

    private func read<T: Decodable>(_ type: T.Type, _ path: String) throws -> T {
        try JSONDecoder().decode(type, from: Data(contentsOf: Self.root.appending(path: path)))
    }

    func testTheChartNamesOnlyGuardsAndActionsTheAppWrites() throws {
        let chart = try read(Statechart.self, "ios/RowFrog/Charts/first-start.json")
        XCTAssertEqual(chart.guardNames, FirstStartGate.guardNames)
        XCTAssertEqual(chart.actionNames, FirstStartGate.actionNames)
        XCTAssertEqual(chart.initial, ["checking"])
        for (path, node) in chart.paths {
            for (event, list) in node.on {
                for target in list.compactMap(\.target) {
                    XCTAssertNotNil(chart.resolve(target, from: path), "\(event) on \(path): \(target)")
                }
            }
        }
        // Every page but "checking" is one the app can show.
        for name in chart.root.states.keys where name != "checking" {
            XCTAssertNotNil(FirstStartGate.Page(rawValue: name), name)
        }
    }

    func testTheAppShipsTheChart() throws {
        XCTAssertNotNil(Bundle.main.url(forResource: "first-start", withExtension: "json"), "Charts/first-start.json in the app")
        XCTAssertEqual(FirstStartGate.chart.id, try read(Statechart.self, "ios/RowFrog/Charts/first-start.json").id)
    }

    func testEveryCaseInTheSharedTable() throws {
        let chart = try read(Statechart.self, "ios/RowFrog/Charts/first-start.json")
        let table = try read(Table.self, "testdata/states/first-start.json")
        XCTAssertGreaterThanOrEqual(table.cases.count, 5)
        for c in table.cases {
            let device = Device(c.start)
            var gate = FirstStartGate(chart: chart)
            for (i, step) in c.steps.enumerated() {
                let at = "\(c.name), step \(i + 1) (\(step.send))"
                if let clubs = step.clubs { device.stored.clubs = clubs }
                device.ran = []
                let taken = gate.send(step.send, allowed: device.allows, perform: device.perform)
                let want = step.expect
                XCTAssertEqual(taken, want?.taken ?? true, "\(at): taken")
                if let page = want?.page { XCTAssertEqual(gate.page.rawValue, page, "\(at): page") }
                if let actions = want?.actions { XCTAssertEqual(device.ran, actions, "\(at): actions") }
            }
        }
    }
}
