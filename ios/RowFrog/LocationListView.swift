import SwiftUI

/// All saved locations with overview data, like the Weather app's list.
/// The search finds more clubs the backend can serve and adds them.
struct LocationListView: View {
    let locations: LocationStore
    let forecasts: ForecastStore
    /// The page on screen when the list sits beside the pages; nil when it is a full-screen cover.
    var selectedID: String?
    /// Beside the club page (iPad): slides the list away, from the sidebar button at its top left.
    var hideList: (() -> Void)?
    /// Beside the club page on a wide iPad: the shown club's picture fills the
    /// whole screen behind both, so the list draws none of its own.
    var sharedPicture = false
    let select: (Club) -> Void
    @State private var search: String
    @State private var showingSettings = false
    /// The country chip picked above the results; nil searches every country.
    @State private var countryFilter: String?
    @State private var addingPlace = false
    @State private var browsing = false
    /// Cards under the top bar: the title is small and centred, as on the club pages.
    @State private var scrolled = false
    /// Edit list from the "…" menu, as in the Weather app; Done ends it.
    @State private var editMode = EditMode.inactive
    /// Screenshot hook `-RWBrowse YES` (the country list) or `-RWBrowse <code>` (one country).
    @State private var browseHook: String?

    init(
        locations: LocationStore, forecasts: ForecastStore, initialSearch: String = "", selectedID: String? = nil,
        hideList: (() -> Void)? = nil, sharedPicture: Bool = false, select: @escaping (Club) -> Void
    ) {
        self.locations = locations
        self.forecasts = forecasts
        self.selectedID = selectedID
        self.hideList = hideList
        self.sharedPicture = sharedPicture
        self.select = select
        _search = State(initialValue: initialSearch)
    }

    var body: some View {
        NavigationStack {
            ScrollViewReader { proxy in
                List {
                    if search.isEmpty {
                        ForEach(locations.saved) { club in
                            Button {
                                select(club)
                            } label: {
                                LocationSummaryRow(
                                    club: club,
                                    lake: locations.lake(of: club),
                                    isHome: club.id == locations.homeID,
                                    forecast: forecasts.forecasts[club.id]
                                )
                            }
                            .buttonStyle(.plain)
                            .accessibilityIdentifier("list-club-\(club.id)")
                            .listRowSeparator(.hidden)
                            .listRowInsets(EdgeInsets(top: 5, leading: 16, bottom: 5, trailing: 16))
                            .listRowBackground(
                                RoundedRectangle(cornerRadius: 18)
                                    .fill(club.id == selectedID ? Color.accentColor.opacity(0.18) : Color.clear)
                                    .padding(.horizontal, 10)
                            )
                            .swipeActions(edge: .trailing) {
                                if club.id != locations.homeID {
                                    Button(role: .destructive) {
                                        locations.remove(club)
                                    } label: {
                                        Label(tr("Remove"), systemImage: "trash")
                                    }
                                }
                            }
                            .swipeActions(edge: .leading) {
                                if club.id != locations.homeID {
                                    Button {
                                        locations.makeHome(club)
                                    } label: {
                                        Label(tr("Home base"), systemImage: "house.fill")
                                    }
                                    .tint(.blue)
                                }
                            }
                            .task { await forecasts.load(club.id) }
                            .moveDisabled(club.id == locations.homeID)
                            .deleteDisabled(club.id == locations.homeID)
                        }
                        // Touch and hold a row to drag it, or use Edit, as in the Weather app.
                        .onMove { locations.move(fromOffsets: $0, toOffset: $1) }
                        .onDelete { offsets in
                            let saved = locations.saved
                            offsets.map { saved[$0] }.forEach(locations.remove)
                        }
                        if let updated = locations.saved.compactMap({ forecasts.forecasts[$0.id]?.generatedAt }).min() {
                            // The oldest update: what the whole list is at least as new as. Only the
                            // time, as the widget: clubs can come from different model runs (decision 0039).
                            Text(LocationPageView.updatedLine(run: nil, updated: updated))
                                .font(.caption)
                                .foregroundStyle(.secondary)
                                .multilineTextAlignment(.center)
                                .frame(maxWidth: .infinity)
                                .listRowSeparator(.hidden)
                                .listRowBackground(Color.clear)
                        }
                    } else {
                        if locations.countries.count > 1 {
                            CountryChips(countries: locations.countries, selection: $countryFilter)
                                .listRowInsets(EdgeInsets(top: 4, leading: 0, bottom: 4, trailing: 0))
                                .listRowSeparator(.hidden)
                                .listRowBackground(Color.clear)
                        }
                        let results = locations.search(search, country: countryFilter, near: KnownLocation.coordinate)
                        let showsFlags = locations.loadedCountries.count > 1 && countryFilter == nil
                        if results.isEmpty {
                            if locations.loadingCountries.isEmpty {
                                ContentUnavailableView.search(text: search)
                                    .listRowBackground(Color.clear)
                            } else {
                                ProgressView().frame(maxWidth: .infinity).listRowBackground(Color.clear)
                            }
                        }
                        ForEach(results) { club in
                            SearchResultRow(
                                club: club, lake: locations.lake(of: club), saved: locations.isSaved(club),
                                flag: showsFlags ? Country.flag(club.countryCode) : nil
                            ) {
                                locations.add(club)
                                search = ""
                            }
                        }
                        Button {
                            addingPlace = true
                        } label: {
                            VStack(alignment: .leading, spacing: 2) {
                                Label(tr("Not in the list? Add a place"), systemImage: "mappin.and.ellipse")
                                Text(tr("Put your club, boathouse or spot on the map yourself."))
                                    .font(.caption)
                                    .foregroundStyle(.secondary)
                            }
                        }
                        .listRowBackground(Color.clear)
                    }
                }
                .listStyle(.plain)
                .scrollContentBackground(.hidden)
                .pageBackground(sharedPicture ? .clubPages : .list, clubID: sharedPicture ? selectedID : nil, drawsPicture: !sharedPicture)
                .modifier(ClearNavigationBackground(active: sharedPicture))
                .navigationTitle(tr("Locations"))
                .titleShrinksOnScroll($scrolled)
                .clubSearch($search, prompt: Text(tr("Club, lake or town")), besidePage: hideList != nil)
                .onChange(of: search) { if !search.isEmpty { editMode = .inactive } }
                .environment(\.editMode, $editMode)
                // As in the Weather app: no way back but the clubs' cards, the
                // list's other tasks behind "…" at the top, and the cog beside
                // the search at the bottom, where the club pages have it too.
                // Beside the page (iPad) the sidebar button sits level with the title
                // and the cog is on the club page.
                .sideListHeader(hideList, search: $search, scrolled: scrolled) {
                    Group {
                        if editMode.isEditing {
                            Button(tr("Done")) { withAnimation { editMode = .inactive } }
                                .fontWeight(.semibold)
                                .padding(.horizontal, 14)
                                .frame(height: 44)
                                .floatingControl(Capsule())
                        } else {
                            moreMenu
                                .font(.title3)
                                .frame(width: 44, height: 44)
                                .floatingControl(Circle())
                        }
                    }
                }
                .toolbar {
                    ToolbarItem(placement: .topBarTrailing) {
                        if editMode.isEditing {
                            Button(tr("Done")) { withAnimation { editMode = .inactive } }
                                .fontWeight(.semibold)
                        } else {
                            moreMenu
                        }
                    }
                }
                .settingsBesideSearch(hideList == nil) { showingSettings = true }
                .navigationDestination(isPresented: $browsing) { CountryListView(locations: locations) }
                // Searching all countries, or one, loads the clubs not loaded yet.
                .task(id: "\(search.isEmpty)|\(countryFilter ?? "all")") {
                    guard !search.isEmpty else { return }
                    await locations.ensureLoaded(countryFilter.map { [$0] } ?? locations.unloadedCountries)
                }
                .navigationDestination(item: $browseHook) { code in
                    if let country = locations.country(code) {
                        CountryWatersView(locations: locations, country: country)
                    } else {
                        CountryListView(locations: locations)
                    }
                }
                .task {
                    // Screenshot hooks: `-RWAddPlace YES` opens "Add a place", `-RWBrowse` browses.
                    let args = UserDefaults.standard
                    guard args.bool(forKey: DefaultsKey.addPlace) || args.string(forKey: DefaultsKey.browse) != nil else { return }
                    try? await Task.sleep(for: .seconds(1))
                    if args.bool(forKey: DefaultsKey.addPlace) { addingPlace = true }
                    browseHook = args.string(forKey: DefaultsKey.browse)
                }
                .sheet(isPresented: $addingPlace) {
                    AddPlaceView(locations: locations, name: search) { place in
                        search = ""
                        select(place.club)
                    }
                    .environment(\.locale, AppSettings.shared.locale)
                }
                .sheet(isPresented: $showingSettings) {
                    SettingsView(locations: locations)
                        .environment(\.locale, AppSettings.shared.locale)
                }
                // Pull down to reload every saved location at once, as in Mail.
                .refreshable { await forecasts.refresh(locations.saved.map(\.id)) }
                .task {
                    // Screenshot hook: `-RWEditList YES` starts with the list in edit mode.
                    guard UserDefaults.standard.bool(forKey: DefaultsKey.editList) else { return }
                    try? await Task.sleep(for: .seconds(1))
                    editMode = .active
                }
                .task {
                    // Screenshot hook: `-RWShowSettings YES` opens the settings once the list is up.
                    guard UserDefaults.standard.bool(forKey: DefaultsKey.showSettings) else { return }
                    try? await Task.sleep(for: .seconds(1))
                    showingSettings = true
                }
                .task {
                    // Screenshot hook: `-RWScrollPage n` (n > 0) scrolls to the end of the list.
                    guard UserDefaults.standard.integer(forKey: DefaultsKey.scrollPage) > 0, let last = locations.saved.last else { return }
                    try? await Task.sleep(for: .seconds(3))
                    withAnimation { proxy.scrollTo(last.id, anchor: .bottom) }
                }
            }
        }
    }

    /// Edit list, browsing by country and adding an own place, in one menu.
    private var moreMenu: some View {
        Menu {
            Button {
                withAnimation { editMode = .active }
            } label: {
                Label(tr("Edit list"), systemImage: "pencil")
            }
            .disabled(!search.isEmpty || locations.saved.count < 2)
            Divider()
            if locations.countries.count > 1 {
                Button {
                    browsing = true
                } label: {
                    Label(tr("Browse clubs by country"), systemImage: "globe.europe.africa")
                }
            }
            Button {
                addingPlace = true
            } label: {
                Label(tr("Add a place yourself"), systemImage: "mappin.and.ellipse")
            }
        } label: {
            Image(systemName: "ellipsis")
        }
        .accessibilityLabel(tr("More"))
    }
}

/// A Weather-style card: name, lake and town, the rowing light and the key numbers now.
private struct LocationSummaryRow: View {
    let club: Club
    let lake: Lake?
    let isHome: Bool
    let forecast: ClubForecast?

    var body: some View {
        let now = forecast?.current()
        let stale = forecast?.isStale() ?? false
        VStack(alignment: .leading, spacing: 8) {
            HStack(alignment: .top) {
                VStack(alignment: .leading, spacing: 4) {
                    HStack(spacing: 6) {
                        if isHome {
                            Image(systemName: "house.fill").font(.footnote)
                        }
                        ClubTitle(club: club).font(.title3.bold())
                    }
                    Text(Lake.place(lake, town: club.town))
                        .font(.subheadline)
                        .foregroundStyle(.secondary)
                        .lineLimit(1)
                }
                Spacer()
                if let now {
                    VStack(alignment: .trailing, spacing: 0) {
                        HStack(spacing: 6) {
                            TrafficLightDot(light: now.light, size: 18, stale: stale)
                            SkyIcon(sky: Sky(hour: now), night: now.sunUp == false)
                                .font(.title3)
                            Image(systemName: Condition.temperature.symbol)
                                .symbolRenderingMode(.hierarchical)
                                .accessibilityLabel(tr("Air"))
                            Text(Format.degrees(now.temperatureC)).valueFont(size: 36)
                        }
                        // Right under the temperature, as on the club page and the widgets.
                        if let feels = now.apparentTemperatureC {
                            Label(tr("Feels like %@", Format.degrees(feels)), systemImage: Condition.feelsLike.symbol)
                                .font(.caption)
                                .symbolRenderingMode(.hierarchical)
                                .foregroundStyle(.secondary)
                        }
                    }
                } else {
                    ProgressView()
                }
            }
            HStack(alignment: .bottom) {
                VStack(alignment: .leading, spacing: 4) {
                    if let now {
                        Text(now.light.title(stale: stale)).font(.subheadline.weight(.semibold))
                        if let forecast, stale {
                            Label(tr("As of %@", Format.dayTime(forecast.generatedAt)), systemImage: "clock.badge.exclamationmark")
                                .font(.caption.weight(.semibold))
                                .foregroundStyle(.orange)
                        }
                        if now.reasons.isEmpty {
                            // Short enough for one line beside the widest numbers; shrinks a little rather than wrap.
                            Text(tr("All within the limits"))
                                .font(.caption)
                                .lineLimit(1)
                                .minimumScaleFactor(0.85)
                        } else {
                            Text(tr("Why: %@", now.shownReasons.map(\.label).joined(separator: ", ")))
                                .font(.caption)
                                .lineLimit(2)
                        }
                        if let kit = ColdWaterKit(
                            waterC: forecast?.waterTemperature?.celsius ?? forecast?.estimatedWaterC,
                            limits: AppSettings.shared.limits(at: forecast?.clubId))
                        {
                            Label(kit.title, systemImage: ColdWaterKit.symbol)
                                .font(.caption.weight(.semibold))
                                .foregroundStyle(ColdWaterKit.color)
                                .lineLimit(2)
                                .labelStyle(ListLineLabelStyle())
                                .accessibilityLabel(kit.explanation)
                        }
                    }
                    if let headline = forecast?.warnings?.headline() {
                        // Amber only for a warning that changes the light now or soon; later or frost-like ones grey.
                        let warning = headline.warning, info = headline.urgency == .info
                        // Grey ones as short as "Frost from 23:00": the column is narrow and the sign says it is a warning.
                        Label(
                            info ? warning.compactLabel(at: .now) : warning.shortLabel(at: .now),
                            systemImage: info ? "info.circle" : "exclamationmark.triangle.fill"
                        )
                        .font(.caption.weight(info ? .regular : .semibold))
                        .foregroundStyle(info ? Color.secondary : warning.severity == "minor" ? Color.orange : warning.color)
                        .lineLimit(1)
                        .labelStyle(ListLineLabelStyle())
                    }
                    if let forecast, let sun = forecast.sunState(at: .now) {
                        Group {
                            switch sun {
                            // Symbol and time only, like the numbers beside it; VoiceOver still says the word.
                            case let .up(_, sunset):
                                Label(Format.time(sunset), systemImage: "sunset.fill")
                                    .accessibilityLabel(tr("Sunset %@", Format.time(sunset)))
                            case let .down(sunrise, _):
                                Label(Format.time(sunrise), systemImage: "sunrise.fill")
                                    .accessibilityLabel(tr("Sunrise %@", Format.time(sunrise)))
                            }
                        }
                        .font(.caption)
                        .foregroundStyle(.secondary)
                        .labelStyle(SunLabelStyle())
                    }
                }
                Spacer(minLength: 8)
                if let now {
                    // Numbers first, e.g. "12–17 m/s" in full; the text on the left wraps instead.
                    ListMetrics(hour: now, water: forecast?.waterTemperature, estimatedWater: forecast?.estimatedWaterC, ice: forecast?.ice)
                        .layoutPriority(1)
                }
            }
        }
        .padding(14)
        .background { TintedCardBackground(tint: now?.light.color(stale: stale) ?? .gray, cornerRadius: 16) }
        .contentShape(RoundedRectangle(cornerRadius: 16))
    }
}

/// The row's numbers in two columns: water, wind and waves on the left;
/// visibility, rain and ice on the right.
struct ListMetrics: View {
    let hour: ForecastHour
    let water: WaterTemperature?
    /// Without a station, the estimate the club page shows: grey with "≈".
    var estimatedWater: Double? = nil
    var ice: IceEstimate? = nil
    var visibilitySymbol = Condition.visibility.symbol

    var body: some View {
        let rain = precipitationText(hour)
        Grid(alignment: .leading, horizontalSpacing: 12, verticalSpacing: 6) {
            GridRow {
                if water == nil, let estimatedWater {
                    Label("≈ " + Format.degrees(estimatedWater, digits: 1), systemImage: Condition.waterTemperature.symbol)
                        .foregroundStyle(.secondary)
                        .accessibilityLabel(tr("Water: %@", tr("Estimated: %@", Format.temperature(estimatedWater, digits: 1))))
                } else {
                    Label(Format.degrees(water?.celsius, digits: 1), systemImage: Condition.waterTemperature.symbol)
                        .accessibilityLabel(tr("Water: %@", water.map { Format.temperature($0.celsius, digits: 1) } ?? tr("no data")))
                }
                Label(Format.distance(hour.visibilityM), systemImage: visibilitySymbol)
                    .accessibilityLabel(tr("Visibility: %@", Format.distance(hour.visibilityM)))
            }
            GridRow {
                Label(Format.windRange(hour.windSpeedMs, hour.windGustMs), systemImage: Condition.wind.symbol)
                Label(rain ?? tr("Dry"), systemImage: Condition.precipitation.symbol)
                    .accessibilityLabel(tr("Precipitation: %@", rain ?? tr("None")))
            }
            GridRow {
                Label(Format.waves(hour.waveHeightM), systemImage: Condition.waves.symbol)
                if IceSeason.isOff(ice) {
                    Label(tr("Off season"), systemImage: Condition.ice.symbol)
                        .foregroundStyle(.secondary)
                        .accessibilityLabel(tr("Ice: off season"))
                } else if let ice, ice.status != "unavailable" {
                    Label(ice.title, systemImage: Condition.ice.symbol)
                        .accessibilityLabel(tr("Ice: %@", ice.title))
                } else {
                    Label("–", systemImage: Condition.ice.symbol)
                        .foregroundStyle(.secondary)
                        .accessibilityLabel(tr("Ice: no data yet"))
                }
            }
        }
        .font(.caption)
        .lineLimit(1)
        .labelStyle(ListLineLabelStyle())
    }
}

/// A list card's symbol and text: the symbol in a 20 pt column, 8 pt before the text, as
/// the website's rows. The system label's wider gap left the numbers so wide that the vest
/// and warning lines beside them were cut ("Weste tragen · n…", "DWD-War…"; owner's iPad
/// screenshots and pick, 19 Nov 2026). Both grow with the text size.
struct ListLineLabelStyle: LabelStyle {
    @ScaledMetric(relativeTo: .caption) private var iconWidth: CGFloat = 20
    @ScaledMetric(relativeTo: .caption) private var spacing: CGFloat = 8

    func makeBody(configuration: Configuration) -> some View {
        HStack(alignment: .firstTextBaseline, spacing: spacing) {
            configuration.icon.frame(width: iconWidth)
            configuration.title
        }
    }
}

struct SearchResultRow: View {
    let club: Club
    let lake: Lake?
    let saved: Bool
    /// The country's flag, when the results mix countries.
    var flag: String? = nil
    let add: () -> Void

    var body: some View {
        HStack {
            if let flag {
                Text(flag).accessibilityHidden(true)
            }
            VStack(alignment: .leading, spacing: 2) {
                Text(club.name)
                Text(Lake.place(lake, town: club.town))
                    .font(.caption)
                    .foregroundStyle(.secondary)
                if !club.launchPointVerified {
                    Text(tr("Launch point not yet confirmed")).font(.caption2).foregroundStyle(.orange)
                }
            }
            Spacer()
            if saved {
                Image(systemName: "checkmark.circle.fill").foregroundStyle(.green)
                    .accessibilityLabel(tr("In your list"))
            } else {
                Button(action: add) {
                    Image(systemName: "plus.circle.fill").font(.title2)
                }
                .buttonStyle(.borderless)
                .accessibilityLabel(tr("Add %@", club.displayName))
            }
        }
    }
}

private extension View {
    /// As in the Weather app: the big title level with "…" at the top, small
    /// and centred in the bar once the list scrolls.
    func titleShrinksOnScroll(_ scrolled: Binding<Bool>) -> some View {
        onScrollGeometryChange(for: Bool.self) {
            $0.contentOffset.y + $0.contentInsets.top > 12
        } action: { _, now in
            withAnimation(.easeInOut(duration: 0.2)) { scrolled.wrappedValue = now }
        }
        .toolbarTitleDisplayMode(scrolled.wrappedValue ? .inline : .inlineLarge)
    }

    /// The settings cog at the bottom left: beside the search field from iOS 26,
    /// both on glass as in Mail; before, alone in the bottom bar. Not beside the
    /// club page, whose cog is level with the club's name.
    @ViewBuilder
    func settingsBesideSearch(_ shown: Bool, _ open: @escaping () -> Void) -> some View {
        if !shown {
            self
        } else {
            settingsBar(open)
        }
    }

    @ViewBuilder
    private func settingsBar(_ open: @escaping () -> Void) -> some View {
        let cog = Button(action: open) { Image(systemName: "gearshape") }
            .accessibilityLabel(tr("Settings"))
        #if compiler(>=6.2)
            if #available(iOS 26.0, *) {
                toolbar {
                    ToolbarItem(placement: .bottomBar) { cog }
                    ToolbarSpacer(.fixed, placement: .bottomBar)
                    DefaultToolbarItem(kind: .search, placement: .bottomBar)
                }
            } else {
                toolbar {
                    ToolbarItem(placement: .bottomBar) {
                        HStack {
                            cog
                            Spacer()
                        }
                    }
                }
            }
        #else
            toolbar {
                ToolbarItem(placement: .bottomBar) {
                    HStack {
                        cog
                        Spacer()
                    }
                }
            }
        #endif
    }

    /// Beside the club page (iPad) the list draws its own top: the sidebar
    /// button, the title and "…" on one line, the search at the top of the
    /// list below them, as Apple's guide has it for a sidebar. In the
    /// navigation bar iPadOS put the sidebar button behind a second "…".
    @ViewBuilder
    func sideListHeader<Trailing: View>(
        _ hide: (() -> Void)?, search: Binding<String>, scrolled: Bool,
        @ViewBuilder trailing: () -> Trailing
    ) -> some View {
        if let hide {
            toolbar(.hidden, for: .navigationBar)
                .safeAreaInset(edge: .top, spacing: 0) {
                    SideListHeader(search: search, scrolled: scrolled, hide: hide, trailing: trailing())
                }
        } else {
            self
        }
    }

    /// From iOS 26 the search field sits at the bottom of the screen, within
    /// reach of the thumb, as in Mail, Notes and Weather; before, under the title.
    /// Beside the club page (iPad) the list's own top has the field.
    @ViewBuilder
    func clubSearch(_ text: Binding<String>, prompt: Text, besidePage: Bool = false) -> some View {
        if besidePage {
            self
        } else if #available(iOS 26.0, *) {
            searchable(text: text, prompt: prompt)
        } else {
            searchable(text: text, placement: .navigationBarDrawer(displayMode: .always), prompt: prompt)
        }
    }
}

/// The top of the list beside the club page (iPad): sidebar button, title and
/// "…" on one line, the title shrinking once the list scrolls while the
/// buttons stay; below them the search field.
private struct SideListHeader<Trailing: View>: View {
    @Binding var search: String
    let scrolled: Bool
    let hide: () -> Void
    let trailing: Trailing
    @FocusState private var focused: Bool

    var body: some View {
        VStack(spacing: 10) {
            HStack(spacing: 8) {
                Button(action: hide) {
                    Image(systemName: "sidebar.left")
                        .font(.title3)
                        .frame(width: 44, height: 44)
                }
                .floatingControl(Circle())
                .accessibilityLabel(tr("Hide the club list"))
                Text(tr("Locations"))
                    .font(scrolled ? .headline : .largeTitle.bold())
                    .lineLimit(1)
                    .frame(maxWidth: .infinity, alignment: scrolled ? .center : .leading)
                    .accessibilityAddTraits(.isHeader)
                trailing
            }
            // The club page's top buttons stay level with these (PageTopButtons).
            .onGeometryChange(for: CGFloat.self) {
                $0.frame(in: .global).midY
            } action: { y in
                PageScroll.shared.update(listButtonsMidY: y)
            }
            HStack(spacing: 6) {
                Image(systemName: "magnifyingglass").foregroundStyle(.secondary)
                TextField(tr("Club, lake or town"), text: $search)
                    .focused($focused)
                    .submitLabel(.search)
                    .autocorrectionDisabled()
                if !search.isEmpty {
                    Button {
                        search = ""
                        focused = false
                    } label: {
                        Image(systemName: "xmark.circle.fill").foregroundStyle(.secondary)
                    }
                    .accessibilityLabel(tr("Clear the search"))
                }
            }
            .padding(.horizontal, 14)
            .frame(height: 40)
            .floatingControl(Capsule())
        }
        .tint(.primary)
        .padding(.horizontal)
        .padding(.top, PageTopButtons.listHeaderTop)
        .padding(.bottom, 10)
        .background {
            // The rows blur under the top once the list scrolls, as under a bar.
            if scrolled { Rectangle().fill(.thinMaterial).ignoresSafeArea() }
        }
        .animation(.easeInOut(duration: 0.2), value: scrolled)
        .dynamicTypeSize(...DynamicTypeSize.xxxLarge)
    }
}

/// Lets the picture behind the whole screen show through the list's navigation stack.
private struct ClearNavigationBackground: ViewModifier {
    let active: Bool

    func body(content: Content) -> some View {
        if active {
            content.containerBackground(.clear, for: .navigation)
        } else {
            content
        }
    }
}
