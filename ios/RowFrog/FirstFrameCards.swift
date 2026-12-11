import SwiftUI

/// A fresh start draws only what is on screen in its first frame (decision 0102). The owner's
/// iPhone and iPad logs (5-7 Dec 2026, decision 0097) showed that building the club page for the
/// first frame is the largest part of a start: about 0.29 s on the iPhone and 0.52 s on the iPad
/// (from "club page with forecast" to "first frame"). Until that frame is on screen:
/// - the page in front builds the cards that were on screen the last time it was left, and holds
///   the place of the cards that were further down with empty space of their last height;
/// - the pages beside it (out of sight until a swipe) hold the place of all their cards.
/// Right after the first frame every card is built as before, so a card below the screen is there
/// long before it can be scrolled to. A card without a kept place is always built at once.
@MainActor
enum FirstFrameCards {
    /// The cards' places inside the page's content (not moved by scrolling). Nonisolated, because
    /// onGeometryChange reads it in a Sendable closure.
    nonisolated static let space = "clubPageContent"

    /// Set once the first frame of this launch is on screen; from then on every card is built.
    private(set) static var drawn = false

    /// The page's content places per club and column count, as last seen in this run.
    private static var places: [String: [PageCard: CGRect]] = [:]

    /// The places kept from the last run (read once, at the first ask).
    private static var kept: [String: [PageCard: CGRect]]?

    static let defaultsKey = "RWFirstFrameCards"

    /// The first frame is on screen.
    static func firstFrameDrawn() { drawn = true }

    static func key(club: String, columns: Int) -> String { "\(club)|\(columns)" }

    /// Notes where a card is inside its page's content.
    static func note(_ card: PageCard, at frame: CGRect, club: String, columns: Int) {
        guard frame.height > 0 else { return }
        places[key(club: club, columns: columns), default: [:]][card] = frame
    }

    /// Keeps the places for the next start (on leaving the app).
    static func save(to defaults: UserDefaults = .standard) {
        var all = keptPlaces(defaults)
        for (key, cards) in places { all[key] = cards }
        defaults.set(encode(all), forKey: defaultsKey)
    }

    /// The place to hold for a card in the first frame, or nil when it is built at once.
    static func holdHeight(
        for card: PageCard, club: String, columns: Int, inFront: Bool, screenHeight: CGFloat,
        defaults: UserDefaults = .standard
    ) -> CGFloat? {
        guard !drawn, !UserDefaults.standard.bool(forKey: DefaultsKey.stayLoading) else { return nil }
        let frame = keptPlaces(defaults)[key(club: club, columns: columns)]?[card]
        return holdHeight(frame: frame, inFront: inFront, screenHeight: screenHeight)
    }

    /// The rule: beside the page in front, hold every card with a kept place; in front, only those
    /// that started below the screen.
    nonisolated static func holdHeight(frame: CGRect?, inFront: Bool, screenHeight: CGFloat) -> CGFloat? {
        guard let frame, frame.height > 0 else { return nil }
        if !inFront || frame.minY >= screenHeight { return frame.height }
        return nil
    }

    /// Tests only: as a new launch.
    static func reset() {
        drawn = false
        places = [:]
        kept = nil
    }

    private static func keptPlaces(_ defaults: UserDefaults) -> [String: [PageCard: CGRect]] {
        if let kept { return kept }
        let read = decode(defaults.dictionary(forKey: defaultsKey) ?? [:])
        kept = read
        return read
    }

    // MARK: Stored as plain numbers: [key: [card: [minY, height]]]

    nonisolated static func encode(_ all: [String: [PageCard: CGRect]]) -> [String: [String: [Double]]] {
        all.mapValues { cards in
            Dictionary(uniqueKeysWithValues: cards.map { ($0.key.rawValue, [Double($0.value.minY), Double($0.value.height)]) })
        }
    }

    nonisolated static func decode(_ stored: [String: Any]) -> [String: [PageCard: CGRect]] {
        var all: [String: [PageCard: CGRect]] = [:]
        for (key, value) in stored {
            guard let cards = value as? [String: [Double]] else { continue }
            var places: [PageCard: CGRect] = [:]
            for (name, numbers) in cards {
                guard let card = PageCard(rawValue: name), numbers.count == 2, numbers[1] > 0 else { continue }
                places[card] = CGRect(x: 0, y: numbers[0], width: 0, height: numbers[1])
            }
            all[key] = places
        }
        return all
    }
}
