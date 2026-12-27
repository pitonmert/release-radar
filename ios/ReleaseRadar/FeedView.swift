import SwiftUI

struct FeedView: View {
    let radar: Radar
    @State private var query = ""
    @State private var source: String?
    @State private var settings = false
    @Environment(\.scenePhase) private var phase

    private var filtered: [Release] {
        radar.items.filter { item in
            guard source == nil || source == item.source else { return false }
            if query.isEmpty { return true }
            if item.title.localizedStandardContains(query) { return true }
            guard let s = item.summary else { return false }
            return ([s.overview] + s.critical + s.features + s.fixes + s.changes)
                .contains { $0.localizedStandardContains(query) }
        }
    }

    var body: some View {
        @Bindable var model = radar
        NavigationStack(path: $model.path) {
            List {
                if let error = radar.error {
                    Button { Task { await radar.refresh() } } label: {
                        Label(error, systemImage: "arrow.clockwise")
                    }
                }
                if !radar.allowed {
                    Button("Bildirimleri aç") { Task { await radar.enable() } }
                }
                ForEach(filtered) { item in
                    NavigationLink(value: item.id) {
                        VStack(alignment: .leading, spacing: 6) {
                            Text(item.source).font(.caption).foregroundStyle(.secondary)
                            Text(item.title).font(.headline)
                            if let date = item.date { Text(date).font(.caption).foregroundStyle(.secondary) }
                        }.padding(.vertical, 4)
                    }
                }
                if filtered.isEmpty && !radar.loading && radar.error == nil {
                    ContentUnavailableView("Duyuru bulunamadı", systemImage: "tray")
                }
            }
            .navigationTitle("Release Radar")
            .searchable(text: $query, prompt: "Duyuru ara")
            .refreshable { await radar.refresh() }
            .toolbar {
                ToolbarItem(placement: .topBarLeading) {
                    Menu {
                        Picker("Kaynak", selection: $source) {
                            Text("Tümü").tag(nil as String?)
                            ForEach(radar.sources, id: \.self) { Text($0).tag(Optional($0)) }
                        }
                    } label: {
                        Label(source ?? "Tümü", systemImage: "line.3.horizontal.decrease.circle")
                    }
                }
                ToolbarItem(placement: .topBarTrailing) {
                    Button("Bildirim ayarları", systemImage: "bell") { settings = true }
                }
            }
            .sheet(isPresented: $settings) { NotificationSettings(radar: radar) }
            .navigationDestination(for: String.self) { id in
                if let item = radar.items.first(where: { $0.id == id }) {
                    Detail(item: item)
                } else if radar.loading {
                    ProgressView()
                } else {
                    Button("Duyuruyu tekrar yükle") { Task { await radar.refresh() } }
                }
            }
        }
        .task { await radar.refresh() }
        .onChange(of: phase) { _, new in
            if new == .active { Task { await radar.refresh() } }
        }
    }
}

struct NotificationSettings: View {
    let radar: Radar
    @Environment(\.dismiss) private var dismiss

    var body: some View {
        NavigationStack {
            Form {
                if !radar.allowed {
                    Button("Bildirimleri aç") { Task { await radar.enable() } }
                }
                ForEach(radar.sources, id: \.self) { source in
                    Toggle(source, isOn: Binding(
                        get: { !radar.disabled.contains(source) },
                        set: { enabled in
                            if enabled { radar.disabled.remove(source) }
                            else { radar.disabled.insert(source) }
                            Task { await radar.save() }
                        }
                    ))
                }
                if radar.preferenceError {
                    Button("Ayarlar kaydedilemedi. Tekrar dene.") { Task { await radar.save() } }
                }
            }
            .navigationTitle("Bildirimler")
            .toolbar { Button("Bitti") { dismiss() } }
        }
    }
}

struct Detail: View {
    let item: Release

    var body: some View {
        ScrollView {
            VStack(alignment: .leading, spacing: 16) {
                Text(item.title).font(.title2.bold())
                if let date = item.date { Text(date).foregroundStyle(.secondary) }
                if let s = item.summary {
                    if !s.overview.isEmpty { Text(s.overview) }
                    section("Kritik değişiklikler", s.critical)
                    section("Yeni özellikler", s.features)
                    section("Önemli hata düzeltmeleri", s.fixes)
                    section("Diğer değişiklikler", s.changes)
                    ForEach(s.code_examples.indices, id: \.self) { index in
                        ScrollView(.horizontal) { Text(s.code_examples[index]).font(.body.monospaced()) }
                    }
                } else { Text("Türkçe özet yok").foregroundStyle(.secondary) }
                if let url = item.url { Link("Resmî sürüm notları", destination: url) }
            }
            .frame(maxWidth: .infinity, alignment: .leading)
            .padding()
            .textSelection(.enabled)
        }
        .navigationTitle(item.source)
        .navigationBarTitleDisplayMode(.inline)
    }

    @ViewBuilder private func section(_ title: String, _ items: [String]) -> some View {
        if !items.isEmpty {
            Text(title).font(.headline)
            ForEach(items.indices, id: \.self) { index in Text("• " + items[index]) }
        }
    }
}
