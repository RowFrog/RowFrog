import XCTest

@testable import RowFrog

/// The start-up and return timings for the diagnosis log (StartTimes, decision 0097): which page
/// states count as which step, the main-thread tally, the line wording and the process age.
@MainActor
final class StartTimesTests: XCTestCase {
    private let began = Date(timeIntervalSince1970: 1_000_000)

    func testNoForecastIsNoStep() {
        XCTAssertEqual(StartTimes.steps(for: .init(), began: began), [])
    }

    func testAKeptForecastStillUpdatingIsOnlyThePage() {
        let kept = StartTimes.PageState(hasForecast: true, loadedAt: began.addingTimeInterval(-3600), updating: true)
        XCTAssertEqual(StartTimes.steps(for: kept, began: began), [.pageWithForecast])
    }

    func testAnOldForecastNotUpdatingIsNotNew() {
        // Coming back within 10 minutes: nothing loads, the forecast from before stays.
        let old = StartTimes.PageState(hasForecast: true, loadedAt: began.addingTimeInterval(-60), updating: false)
        XCTAssertEqual(StartTimes.steps(for: old, began: began), [.pageWithForecast])
    }

    func testAForecastLoadedAfterTheStartIsNew() {
        let fresh = StartTimes.PageState(hasForecast: true, loadedAt: began.addingTimeInterval(1.2), updating: false)
        XCTAssertEqual(StartTimes.steps(for: fresh, began: began), [.pageWithForecast, .newForecast])
    }

    func testAForecastStillLoadingIsNotNewYet() {
        let loading = StartTimes.PageState(hasForecast: true, loadedAt: began.addingTimeInterval(1.2), updating: true)
        XCTAssertEqual(StartTimes.steps(for: loading, began: began), [.pageWithForecast])
    }

    func testTheTallyKeepsTheLongestAndCountsLongBlocks() {
        var tally = StartTimes.BlockTally()
        for delay in [0.001, 0.3, 0.02, 1.2, 0.25] { tally.add(delay) }
        XCTAssertEqual(tally.longest, 1.2, accuracy: 0.0001)
        XCTAssertEqual(tally.longCount, 3)
        XCTAssertEqual(tally.longTotal, 1.75, accuracy: 0.0001)
        XCTAssertEqual(tally.summary, "longest main-thread block 1200 ms, 3 over 250 ms (1750 ms together)")
    }

    func testAQuietTallySaysSoShortly() {
        var tally = StartTimes.BlockTally()
        tally.add(0.004)
        XCTAssertEqual(tally.summary, "longest main-thread block 4 ms, 0 over 250 ms")
    }

    func testLinesNameTheKindTheStepAndMilliseconds() {
        XCTAssertEqual(StartTimes.line(.start, .firstFrame, after: 0.6904), "start: first frame after 690 ms")
        XCTAssertEqual(
            StartTimes.line(.start, .keptPageRead, after: 0.47, extra: "58 ms"), "start: kept page read after 470 ms (58 ms)")
        XCTAssertEqual(StartTimes.line(.back, .active, after: 0.12), "back: active after 120 ms")
    }

    func testTheSummarySaysWhenNoNewForecastCame() {
        let tally = StartTimes.BlockTally()
        XCTAssertEqual(
            StartTimes.summaryLine(.back, done: [.active, .pageWithForecast], tally: tally),
            "back: first 15 s: longest main-thread block 0 ms, 0 over 250 ms, no new forecast shown")
        XCTAssertEqual(
            StartTimes.summaryLine(.start, done: [.newForecast], tally: tally),
            "start: first 15 s: longest main-thread block 0 ms, 0 over 250 ms")
    }

    func testAForegroundBeforeTheStartIsActiveBelongsToTheStart() {
        XCTAssertTrue(StartTimes.isPartOfStart(.start, activeReached: false))
        XCTAssertFalse(StartTimes.isPartOfStart(.start, activeReached: true))
        XCTAssertFalse(StartTimes.isPartOfStart(.back, activeReached: false))
        XCTAssertFalse(StartTimes.isPartOfStart(nil, activeReached: false))
    }

    func testTheSummarySaysWhenTheAppWasLeftEarly() {
        XCTAssertEqual(
            StartTimes.summaryLine(.start, done: [.newForecast], tally: StartTimes.BlockTally(), leftAfter: 3.14),
            "start: until leaving after 3.1 s: longest main-thread block 0 ms, 0 over 250 ms")
    }

    func testFinishingNowCountsABlockStillWaiting() {
        let watched = DispatchQueue(label: "start-times-test-finish")
        let watch = MainThreadWatch(watching: watched)
        watched.async { Thread.sleep(forTimeInterval: 0.6) }
        watch.start(for: 15) { _ in }
        Thread.sleep(forTimeInterval: 0.4)
        XCTAssertGreaterThanOrEqual(watch.finishNow().longest, 0.25)
    }

    func testTheProcessAgeIsReadFromTheKernel() throws {
        let age = try XCTUnwrap(StartTimes.processAge())
        // The test host started before this test and not days ago.
        XCTAssertGreaterThan(age, 0)
        XCTAssertLessThan(age, 24 * 3600)
        XCTAssertNil(StartTimes.processAge(now: .distantPast))
    }

    func testTheWatcherSeesABusyQueue() {
        // A queue of the test's own stands in for the main thread: on the CI simulators the test
        // host's main thread is itself busy for many seconds, which made the result late.
        let watched = DispatchQueue(label: "start-times-test")
        let watch = MainThreadWatch(watching: watched)
        let done = expectation(description: "tally")
        let box = TallyBox()
        watch.start(for: 1) { tally in
            box.set(tally)
            done.fulfill()
        }
        // Hold the watched queue for 0.4 s once the watcher has started asking.
        watched.asyncAfter(deadline: .now() + 0.1) { Thread.sleep(forTimeInterval: 0.4) }
        wait(for: [done], timeout: 10)
        XCTAssertGreaterThanOrEqual(box.tally?.longest ?? 0, 0.25)
        XCTAssertGreaterThanOrEqual(box.tally?.longCount ?? 0, 1)
    }

    func testTheWatcherCountsABlockStillWaitingAtTheEnd() {
        let watched = DispatchQueue(label: "start-times-test-busy")
        let watch = MainThreadWatch(watching: watched)
        let done = expectation(description: "tally")
        let box = TallyBox()
        // Busy for the whole window: no ping comes back before the end.
        watched.async { Thread.sleep(forTimeInterval: 0.8) }
        watch.start(for: 0.5) { tally in
            box.set(tally)
            done.fulfill()
        }
        wait(for: [done], timeout: 10)
        XCTAssertGreaterThanOrEqual(box.tally?.longest ?? 0, 0.25)
    }
}

/// The tally handed over on the watcher's queue, read on the test's.
private final class TallyBox: @unchecked Sendable {
    private let lock = NSLock()
    private var value: StartTimes.BlockTally?
    var tally: StartTimes.BlockTally? { lock.withLock { value } }
    func set(_ tally: StartTimes.BlockTally) { lock.withLock { value = tally } }
}
