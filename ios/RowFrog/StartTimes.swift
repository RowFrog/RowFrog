import Foundation
import SwiftUI

/// How long a start and a return to the app take on the phone itself, written to the diagnosis
/// log (decision 0097). Until now the only start-up numbers came from the Mac's simulator
/// (Instruments, 4 Dec 2026), which exaggerates library loading and runs Debug code; this
/// measures the owner's iPhone in normal use. Nothing on screen changes.
///
/// A fresh start writes, in milliseconds since iOS started the process:
/// `start: our code begins after 412 ms`, `start: kept page read after 470 ms (58 ms)`,
/// `start: first frame after 690 ms`, `start: club page with forecast after 690 ms`,
/// `start: new forecast shown after 1320 ms`, then after 15 s one summary line with the
/// longest main-thread block. A return does the same from "UIKit will enter foreground":
/// `back: active after …`, `back: new forecast shown after …` (or none, when the forecast was
/// younger than 10 minutes and nothing loaded), and the summary.
@MainActor
enum StartTimes {
    enum Kind: String {
        case start, back
    }

    /// The steps, each written once per start or return.
    enum Step: String {
        case codeBegins = "our code begins"
        /// The end of RowFrogApp.init; the kept files are read ahead from its start (decision 0120).
        case appSetUp = "app set up"
        /// RootView's first init; the time before it is SwiftUI's own scene setup.
        case rootView = "root view begins"
        case keptPageRead = "kept page read"
        case firstFrame = "first frame"
        case active
        case pageWithForecast = "club page with forecast"
        case newForecast = "new forecast shown"
    }

    /// What the club page in front shows, as far as the timings care.
    struct PageState: Equatable {
        var hasForecast = false
        var loadedAt: Date?
        var updating = false

        init(hasForecast: Bool = false, loadedAt: Date? = nil, updating: Bool = false) {
            self.hasForecast = hasForecast
            self.loadedAt = loadedAt
            self.updating = updating
        }

        init(_ load: ForecastLoad?) {
            self.init(hasForecast: load?.value != nil, loadedAt: load?.loadedAt, updating: load?.isLoading ?? false)
        }
    }

    /// How long the main thread was held, from the watcher's samples.
    struct BlockTally: Equatable {
        static let longBlock: TimeInterval = 0.25
        private(set) var longest: TimeInterval = 0
        private(set) var longCount = 0
        private(set) var longTotal: TimeInterval = 0

        mutating func add(_ delay: TimeInterval) {
            longest = max(longest, delay)
            if delay >= Self.longBlock {
                longCount += 1
                longTotal += delay
            }
        }

        var summary: String {
            "longest main-thread block \(StartTimes.ms(longest)) ms, \(longCount) over \(StartTimes.ms(Self.longBlock)) ms"
                + (longCount > 0 ? " (\(StartTimes.ms(longTotal)) ms together)" : "")
        }
    }

    /// How long after a start or return the summary is written.
    nonisolated static let window: TimeInterval = 15

    private struct Phase {
        let kind: Kind
        let began: Date
        var done: Set<Step> = []
        let id = UUID()
    }

    private static var phase: Phase?
    private static var watch: MainThreadWatch?

    // MARK: Calls from the app

    /// RowFrogApp.init, first thing: the time before it is iOS's (libraries, Swift runtime).
    static func beginStart() {
        begin(.start, at: Date.now.addingTimeInterval(-(processAge() ?? 0)))
        reach(.codeBegins)
    }

    /// "UIKit will enter foreground" (DiagnosisLog). iOS sends it on a fresh start too, before the
    /// app is active; that one belongs to the start and must not restart the clock (owner's iPhone
    /// and iPad logs, 5-7 Dec 2026: every fresh start was written as `back:`).
    static func beginReturn() {
        guard !isPartOfStart(phase?.kind, activeReached: phase?.done.contains(.active) ?? false) else { return }
        begin(.back, at: .now)
    }

    /// "UIKit did enter background": the window ends early, so the time iOS spends taking the app
    /// switcher's picture and the time away are not counted as blocks.
    static func leaving() {
        guard let current = phase, let watching = watch else { return }
        let tally = watching.finishNow()
        DiagnosisLog.note(summaryLine(current.kind, done: current.done, tally: tally, leftAfter: Date.now.timeIntervalSince(current.began)))
        phase = nil
        watch = nil
    }

    /// A "will enter foreground" while a fresh start has not yet become active is part of that start.
    nonisolated static func isPartOfStart(_ kind: Kind?, activeReached: Bool) -> Bool {
        kind == .start && !activeReached
    }

    /// One step reached; written only the first time in this start or return.
    static func reach(_ step: Step, extra: String = "") {
        guard var current = phase, !current.done.contains(step) else { return }
        current.done.insert(step)
        phase = current
        DiagnosisLog.note(line(current.kind, step, after: Date.now.timeIntervalSince(current.began), extra: extra))
    }

    /// The club page in front changed what it shows.
    static func pageChanged(_ state: PageState) {
        guard let current = phase else { return }
        for step in steps(for: state, began: current.began) { reach(step) }
    }

    /// The steps a page state stands for: a forecast on the page, and a new one when it reached
    /// the phone after the start or return began and nothing more is loading.
    nonisolated static func steps(for state: PageState, began: Date) -> [Step] {
        guard state.hasForecast else { return [] }
        var steps: [Step] = [.pageWithForecast]
        if !state.updating, let loaded = state.loadedAt, loaded >= began { steps.append(.newForecast) }
        return steps
    }

    // MARK: Lines

    nonisolated static func ms(_ seconds: TimeInterval) -> Int { Int((seconds * 1000).rounded()) }

    nonisolated static func line(_ kind: Kind, _ step: Step, after seconds: TimeInterval, extra: String = "") -> String {
        "\(kind.rawValue): \(step.rawValue) after \(ms(seconds)) ms" + (extra.isEmpty ? "" : " (\(extra))")
    }

    nonisolated static func summaryLine(_ kind: Kind, done: Set<Step>, tally: BlockTally, leftAfter: TimeInterval? = nil) -> String {
        let forecast = done.contains(.newForecast) ? "" : ", no new forecast shown"
        let span = leftAfter.map { "until leaving after \(String(format: "%.1f", $0)) s" } ?? "first \(Int(window)) s"
        return "\(kind.rawValue): \(span): \(tally.summary)\(forecast)"
    }

    // MARK: Inside

    private static func begin(_ kind: Kind, at began: Date) {
        watch?.stop()
        let current = Phase(kind: kind, began: began)
        phase = current
        let newWatch = MainThreadWatch()
        watch = newWatch
        newWatch.start(for: window) { tally in
            DispatchQueue.main.async {
                MainActor.assumeIsolated {
                    guard let ended = phase, ended.id == current.id else { return }
                    DiagnosisLog.note(summaryLine(ended.kind, done: ended.done, tally: tally))
                    phase = nil
                    watch = nil
                }
            }
        }
    }

    /// Seconds since iOS started this process, from the kernel; nil when it can't be read.
    nonisolated static func processAge(now: Date = .now) -> TimeInterval? {
        var info = kinfo_proc()
        var size = MemoryLayout<kinfo_proc>.stride
        var mib: [Int32] = [CTL_KERN, KERN_PROC, KERN_PROC_PID, getpid()]
        guard sysctl(&mib, u_int(mib.count), &info, &size, nil, 0) == 0 else { return nil }
        let start = info.kp_proc.p_un.__p_starttime
        let started = Date(timeIntervalSince1970: TimeInterval(start.tv_sec) + TimeInterval(start.tv_usec) / 1_000_000)
        let age = now.timeIntervalSince(started)
        return age >= 0 ? age : nil
    }
}

/// Asks the main thread every 20 ms to run a tiny block and notes how late it ran: a late
/// block means the main thread was busy (drawing, decoding) and a tap would have waited as long.
/// The tests watch a queue of their own instead, so a busy test host can't hold up the result.
final class MainThreadWatch: @unchecked Sendable {
    private let queue = DispatchQueue(label: "com.rowfrog.mainwatch", qos: .userInitiated)
    private let watched: DispatchQueue
    private let lock = NSLock()
    private var tally = StartTimes.BlockTally()
    /// When the block on its way to the main thread was sent; nil while none is.
    private var sentAt: Date?
    private var timer: DispatchSourceTimer?

    init(watching watched: DispatchQueue = .main) {
        self.watched = watched
    }

    /// Watches for `seconds`, then hands the tally to `done` on the watcher's own queue.
    func start(for seconds: TimeInterval, done: @escaping @Sendable (StartTimes.BlockTally) -> Void) {
        let timer = DispatchSource.makeTimerSource(queue: queue)
        let end = Date.now.addingTimeInterval(seconds)
        timer.schedule(deadline: .now(), repeating: .milliseconds(20))
        // Holds the watcher until its time is up or it is stopped: cancelling the timer lets go of it.
        timer.setEventHandler {
            if Date.now >= end {
                self.stop()
                // A block still waiting counts too: the main thread may have been busy the whole time.
                let result = self.lock.withLock { () -> StartTimes.BlockTally in
                    var tally = self.tally
                    if let sentAt = self.sentAt { tally.add(Date.now.timeIntervalSince(sentAt)) }
                    return tally
                }
                done(result)
                return
            }
            let sent = Date.now
            let send = self.lock.withLock { () -> Bool in
                if self.sentAt != nil { return false }
                self.sentAt = sent
                return true
            }
            guard send else { return }
            self.watched.async {
                let delay = Date.now.timeIntervalSince(sent)
                self.lock.withLock {
                    self.tally.add(delay)
                    self.sentAt = nil
                }
            }
        }
        lock.withLock { self.timer = timer }
        timer.resume()
    }

    /// Stops now and returns the tally so far, with the wait of a block still on its way.
    func finishNow() -> StartTimes.BlockTally {
        stop()
        return lock.withLock { () -> StartTimes.BlockTally in
            var tally = self.tally
            if let sentAt = self.sentAt { tally.add(Date.now.timeIntervalSince(sentAt)) }
            return tally
        }
    }

    func stop() {
        let timer = lock.withLock { () -> DispatchSourceTimer? in
            defer { self.timer = nil }
            return self.timer
        }
        timer?.cancel()
    }
}

/// The root view's part: the first frame, and what the club page in front shows.
struct StartTimesSteps: ViewModifier {
    let forecasts: ForecastStore
    let clubID: String

    func body(content: Content) -> some View {
        content
            .onAppear {
                // onAppear runs while the first frame is being built; the next turn of the main
                // loop comes after it is handed to the screen.
                DispatchQueue.main.async { MainActor.assumeIsolated { StartTimes.reach(.firstFrame) } }
            }
            .onChange(of: StartTimes.PageState(forecasts.state(clubID)), initial: true) { _, page in
                StartTimes.pageChanged(page)
            }
    }
}
