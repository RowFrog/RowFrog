import XCTest

@testable import RowFrog

/// The cards a fresh start holds back until its first frame is on screen (FirstFrameCards,
/// decision 0102): the rule, keeping the places between runs, and that it ends with the frame.
@MainActor
final class FirstFrameCardsTests: XCTestCase {
    private var defaults: UserDefaults!
    private let suite = "FirstFrameCardsTests"

    override func setUp() {
        defaults = UserDefaults(suiteName: suite)
        defaults.removePersistentDomain(forName: suite)
        FirstFrameCards.reset()
    }

    override func tearDown() {
        defaults.removePersistentDomain(forName: suite)
        FirstFrameCards.reset()
    }

    func testInFrontOnlyCardsBelowTheScreenAreHeld() {
        let onScreen = CGRect(x: 0, y: 300, width: 0, height: 400)
        let below = CGRect(x: 0, y: 900, width: 0, height: 260)
        XCTAssertNil(FirstFrameCards.holdHeight(frame: onScreen, inFront: true, screenHeight: 852))
        XCTAssertEqual(FirstFrameCards.holdHeight(frame: below, inFront: true, screenHeight: 852), 260)
    }

    func testBesideTheFrontEveryKnownCardIsHeld() {
        let onScreen = CGRect(x: 0, y: 300, width: 0, height: 400)
        XCTAssertEqual(FirstFrameCards.holdHeight(frame: onScreen, inFront: false, screenHeight: 852), 400)
    }

    func testACardWithoutAKeptPlaceIsBuiltAtOnce() {
        XCTAssertNil(FirstFrameCards.holdHeight(frame: nil, inFront: false, screenHeight: 852))
        XCTAssertNil(FirstFrameCards.holdHeight(frame: .zero, inFront: true, screenHeight: 852))
    }

    func testPlacesSurviveAsPlainNumbers() {
        let all: [String: [PageCard: CGRect]] = ["mrc-1880|1": [.hourly: CGRect(x: 0, y: 1200, width: 0, height: 900)]]
        let decoded = FirstFrameCards.decode(FirstFrameCards.encode(all))
        XCTAssertEqual(decoded["mrc-1880|1"]?[.hourly]?.minY, 1200)
        XCTAssertEqual(decoded["mrc-1880|1"]?[.hourly]?.height, 900)
    }

    func testUnreadableEntriesAreLeftOut() {
        let stored: [String: Any] = ["a|1": ["hourly": [1.0], "nonsense": [1.0, 2.0], "radar": [10.0, 0.0]], "b|1": 5]
        let decoded = FirstFrameCards.decode(stored)
        XCTAssertEqual(decoded["a|1"]?.count, 0)
        XCTAssertNil(decoded["b|1"])
    }

    func testANotedPlaceIsHeldOnTheNextStartUntilTheFirstFrame() {
        FirstFrameCards.note(.satellite, at: CGRect(x: 0, y: 1500, width: 350, height: 300), club: "mrc-1880", columns: 1)
        FirstFrameCards.save(to: defaults)
        FirstFrameCards.reset()  // as a new launch
        let held = { FirstFrameCards.holdHeight(for: .satellite, club: "mrc-1880", columns: 1, inFront: true, screenHeight: 852, defaults: self.defaults) }
        XCTAssertEqual(held(), 300)
        // Another column count has places of its own.
        XCTAssertNil(FirstFrameCards.holdHeight(for: .satellite, club: "mrc-1880", columns: 2, inFront: true, screenHeight: 852, defaults: defaults))
        FirstFrameCards.firstFrameDrawn()
        XCTAssertNil(held())
    }
}
