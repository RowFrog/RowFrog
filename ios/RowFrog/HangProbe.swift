import QuartzCore
import UIKit

// No test needed: a CI probe switched on only by `-RWHangProbe YES`; it measures and decides nothing.

/// What keeps the app from going idle in the UI tests (thread "Speed up the club page in UI tests",
/// 4 Dec 2026). XCTest waits for the app to idle before every step; on the Intel runners the club
/// page opened from a kept forecast took 18 to 27 s (median) to get there, the tour up to 60 s.
/// With `-RWHangProbe YES` the app writes to Application Support/hang-probe.log:
/// - every main-thread stall over 250 ms (a background thread asks the main queue every 50 ms),
/// - once a second, the Core Animation animations running in its windows, and how often the
///   club page and its hour rows were drawn in that second,
/// - marks for the cold start and the downloads.
/// The CI job prints the file after the UI tests. Without the flag nothing runs.
enum HangProbe {
    static let enabled = UserDefaults.standard.bool(forKey: "RWHangProbe")
    static let url = FileManager.default.urls(for: .applicationSupportDirectory, in: .userDomainMask)[0]
        .appending(path: "hang-probe.log")
    private static let queue = DispatchQueue(label: "com.rowfrog.hangprobe", qos: .userInitiated)
    private static let stamps: ISO8601DateFormatter = {
        let formatter = ISO8601DateFormatter()
        formatter.formatOptions = [.withInternetDateTime, .withFractionalSeconds]
        return formatter
    }()

    static func start() {
        guard enabled else { return }
        try? FileManager.default.createDirectory(at: url.deletingLastPathComponent(), withIntermediateDirectories: true)
        log("start pid \(ProcessInfo.processInfo.processIdentifier) args \(ProcessInfo.processInfo.arguments.dropFirst().joined(separator: " "))")
        watchMainThread()
        Task { @MainActor in
            while true {
                sampleAnimations()
                try? await Task.sleep(for: .seconds(1))
            }
        }
    }

    /// One line with the time it was written.
    static func log(_ text: String, at date: Date = .now) {
        guard enabled else { return }
        let line = "\(stamps.string(from: date)) \(text)\n"
        queue.async {
            if let handle = try? FileHandle(forWritingTo: url) {
                handle.seekToEndOfFile()
                handle.write(Data(line.utf8))
                try? handle.close()
            } else {
                try? Data(line.utf8).write(to: url)
            }
        }
    }

    /// How long `work` took on the main thread, logged under `name`.
    static func measure<T>(_ name: String, _ work: () -> T) -> T {
        guard enabled else { return work() }
        let started = Date.now
        let result = work()
        log(String(format: "%@ took %.3f s", name, Date.now.timeIntervalSince(started)), at: started)
        return result
    }

    /// Counts a view's drawing (its body); the counts go out with the next animation line.
    @MainActor static func drew(_ name: String) {
        guard enabled else { return }
        bodies[name, default: 0] += 1
    }

    @MainActor private static var bodies: [String: Int] = [:]

    private static func watchMainThread() {
        let thread = Thread {
            while true {
                let sent = Date.now
                let answered = DispatchSemaphore(value: 0)
                DispatchQueue.main.async { answered.signal() }
                answered.wait()
                let late = Date.now.timeIntervalSince(sent)
                if late > 0.25 { log(String(format: "main thread stalled %.2f s", late), at: sent) }
                Thread.sleep(forTimeInterval: 0.05)
            }
        }
        thread.qualityOfService = .userInitiated
        thread.start()
    }

    @MainActor private static func sampleAnimations() {
        var found: [String] = []
        for scene in UIApplication.shared.connectedScenes {
            guard let windowScene = scene as? UIWindowScene else { continue }
            for window in windowScene.windows { collect(window.layer, into: &found) }
        }
        let counts = Dictionary(found.map { ($0, 1) }, uniquingKeysWith: +)
        let animations = counts.sorted { $0.value > $1.value }.prefix(12).map { "\($0.value)x \($0.key)" }
        let drawn = bodies.sorted { $0.key < $1.key }.map { "\($0.key) \($0.value)" }
        bodies = [:]
        log("animations \(found.count): \(animations.joined(separator: "; ")) | drawn: \(drawn.joined(separator: ", "))")
    }

    /// Each running animation as "owner.key", with "repeating" for those that never end by themselves.
    private static func collect(_ layer: CALayer, into found: inout [String]) {
        if let keys = layer.animationKeys() {
            let owner = layer.delegate.map { String(describing: type(of: $0)) } ?? String(describing: type(of: layer))
            for key in keys {
                let animation = layer.animation(forKey: key)
                let repeating = (animation?.repeatCount ?? 0) > 1 || (animation?.repeatDuration ?? 0) > 0
                found.append("\(owner).\(key)" + (repeating ? " repeating" : String(format: " %.1fs", animation?.duration ?? 0)))
            }
        }
        layer.sublayers?.forEach { collect($0, into: &found) }
    }
}
