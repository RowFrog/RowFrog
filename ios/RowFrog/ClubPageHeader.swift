import SwiftUI
import TipKit

/// The top of a club page: home base, the club's name, the lake and town, a
/// note while the launch point is not yet confirmed, and when the forecast is
/// from. With the launch point in the header (Settings > Club pages), the lake
/// and town line opens the launch point in a sheet instead of the Launch point card.
///
/// Split off LocationPageView.swift (owner rule on very large files, 4 Nov 2026).
struct ClubPageHeader: View {
    let club: Club
    let lake: Lake?
    let isHome: Bool
    let forecasts: ForecastStore
    @Environment(\.surface) private var surface
    @Environment(\.pageBarBottom) private var pageBarBottom
    /// The refresh failure explained after a tap on its line.
    @State private var showingFailure: RefreshFailure?
    @State private var showingLaunchPoint = false
    @Environment(\.isCurrentPage) private var isCurrentPage
    private var inHeader: Bool { AppSettings.shared.launchPointInHeader }

    var body: some View {
        VStack(spacing: 4) {
            if isHome {
                Label(tr("Home base"), systemImage: "house.fill")
                    .font(.caption.weight(.semibold))
                    .foregroundStyle(.secondary)
            }
            ClubTitle(club: club)
                .font(.largeTitle.bold())
                // Once the title is under the top bar, the bar shows the name instead.
                .onGeometryChange(for: Bool.self) { [bar = pageBarBottom] proxy in
                    bar > 0 && proxy.frame(in: .global).maxY < bar
                } action: {
                    PageScroll.shared.update(club.id, titleGone: $0)
                }
            placeLine
            if !club.launchPointVerified {
                notConfirmedLine
            }
            if forecasts.forecasts[club.id] == nil, forecasts.status(club.id) == .loading {
                // Nothing kept to show (first start, or a club never opened): the
                // update line says what the stand-in cards below wait for (decision 0046).
                Label {
                    Text(tr("Loading the forecast…"))
                } icon: {
                    ProgressView().controlSize(.mini)
                }
                .font(.caption)
                .foregroundStyle(.secondary)
            }
            if let forecast = forecasts.forecasts[club.id] {
                let updated = forecast.generatedAt
                // One state at a time, decided in ForecastStatus (shared with the website).
                let status = forecasts.status(club.id)
                if status.isOutOfDate {
                    // Old data must not look current: say so plainly, with the day.
                    Label(
                        tr("Forecast out of date: from %@. Pull down to refresh, and check the conditions yourself.", Format.dayTime(updated)),
                        systemImage: "clock.badge.exclamationmark"
                    )
                    .font(.caption.weight(.semibold))
                    .foregroundStyle(.orange)
                    .multilineTextAlignment(.center)
                }
                switch status {
                case let .updateFailed(failure, outOfDate):
                    // Also under an out-of-date line, so the reason never hides
                    // behind it (owner, 11 Nov 2026). Tap for why, whose side it is on, and what helps.
                    Button {
                        showingFailure = failure
                    } label: {
                        Label {
                            Text(tr("Could not update: %@. Showing data from %@.", failure.short, outOfDate ? Format.dayTime(updated) : Format.time(updated)))
                                + Text(" ") + Text(Image(systemName: "info.circle"))
                        } icon: {
                            Image(systemName: "wifi.exclamationmark")
                        }
                        .font(.caption)
                        .foregroundStyle(.orange)
                        .multilineTextAlignment(.center)
                    }
                    .buttonStyle(.plain)
                case .updating:
                    Label(tr("Updating…"), systemImage: "arrow.triangle.2.circlepath")
                        .font(.caption)
                        .foregroundStyle(.secondary)
                case .current:
                    // The model run by its name and when the server last updated the file (decision 0039).
                    // When it reached the phone is in the update cycles sheet. How often each value is renewed sits at the page's end (owner, 6 Nov 2026).
                    Text(LocationPageView.updatedLine(run: forecast.weatherRun, updated: forecast.generatedAt))
                        .font(.caption)
                        .foregroundStyle(.secondary)
                        .multilineTextAlignment(.center)
                case .outOfDate, .loading, .noForecast:
                    // The out-of-date line above says it all; the other two have no forecast here.
                    EmptyView()
                }
                if forecast.isSlowRefresh {
                    // Opening the club counts it as used; the next server run renews it every half hour.
                    Label(
                        tr(
                            "Nobody opened this club lately, so it updates less often. From the next server update, within about 30 minutes, it updates every half hour."
                        ), systemImage: "hourglass"
                    )
                    .font(.caption)
                    .foregroundStyle(.secondary)
                    .multilineTextAlignment(.center)
                }
            }
        }
        .padding(.horizontal, surface.hasPicture ? 16 : 0)
        .padding(.vertical, surface.hasPicture ? 10 : 0)
        .labelBackground(surface, in: RoundedRectangle(cornerRadius: 16))
        // On an iPad the page already starts below the line of top buttons.
        .padding(.top, PageScroll.shared.topButtons ? 0 : 24)
        .alert(
            tr("Could not update"), isPresented: Binding(get: { showingFailure != nil }, set: { if !$0 { showingFailure = nil } }),
            presenting: showingFailure
        ) { _ in
            Button(tr("Try again")) { Task { await forecasts.load(club.id, force: true) } }
            Button(tr("OK"), role: .cancel) {}
        } message: { failure in
            Text(failure.explanation)
        }
        .sheet(isPresented: $showingLaunchPoint) {
            LaunchPointSheet(club: club)
        }
        // Screenshot hook: `-RWOpenLaunchPoint YES` opens the launch point from the header
        // of the page in front.
        .task {
            guard UserDefaults.standard.bool(forKey: DefaultsKey.openLaunchPoint), inHeader, isCurrentPage else { return }
            try? await Task.sleep(for: .milliseconds(1500))
            showingLaunchPoint = true
        }
        // The club's Apple Maps place, for its pin on every map once zoomed in.
        .task(id: club.id) { await ClubMarks.lookUpPlaces(forIDs: [club.id]) }
    }

    private var place: String {
        [lake?.title, club.town].compactMap { $0 }.joined(separator: " · ")
    }

    /// Lake and town on one line if they fit; otherwise broken where the dot sits,
    /// if each then fits on its own line; otherwise wrapped as the words fall (owner, 5 Nov 2026).
    private func placeText(chevron: Bool) -> some View {
        ViewThatFits(in: .horizontal) {
            placeLabel(place, chevron: chevron).fixedSize(horizontal: true, vertical: false)
            if let lake = lake?.title, let town = club.town {
                placeLabel(lake + "\n" + town, chevron: chevron).fixedSize(horizontal: true, vertical: false)
            }
            placeLabel(place, chevron: chevron)
        }
    }

    @ViewBuilder private func placeLabel(_ text: String, chevron: Bool) -> some View {
        if chevron {
            Label {
                Text(text) + Text(" ") + Text(Image(systemName: "chevron.right")).font(.footnote.weight(.semibold))
            } icon: {
                Image(systemName: "mappin.and.ellipse")
            }
            .multilineTextAlignment(.center)
        } else {
            Text(text).multilineTextAlignment(.center)
        }
    }

    /// The lake and town. With the launch point in the header, a button that opens
    /// the launch point's map, coordinates and Open in Maps.
    @ViewBuilder private var placeLine: some View {
        if inHeader {
            Button {
                showingLaunchPoint = true
                PlaceLineTip().invalidate(reason: .actionPerformed)
            } label: {
                placeText(chevron: true)
                    .tapArea(EdgeInsets(top: 6, leading: 8, bottom: 6, trailing: 8))
            }
            .buttonStyle(.plain)
            .foregroundStyle(Color.accentColor)
            .accessibilityLabel(place)
            .accessibilityHint(tr("Shows the club's location on a map, with directions"))
            // Once, when the page picks it (ClubPageTip: one tip on the page at a time).
            .bubbleAnchor(.place)
            .id("launchpoint")
        } else {
            placeText(chevron: false)
                .foregroundStyle(.secondary)
        }
    }

    /// The forecast may be for the wrong spot, so this stays at the top in both layouts;
    /// with the launch point in the header it opens the launch point too.
    @ViewBuilder private var notConfirmedLine: some View {
        let label = Label(tr("Launch point not yet confirmed"), systemImage: "mappin.slash")
            .font(.caption)
            .foregroundStyle(.orange)
        if inHeader {
            Button {
                showingLaunchPoint = true
            } label: {
                label.tapArea(EdgeInsets(top: 6, leading: 8, bottom: 6, trailing: 8))
            }
            .buttonStyle(.plain)
            .accessibilityHint(tr("Shows the launch point on a map, with directions"))
        } else {
            label
        }
    }
}
