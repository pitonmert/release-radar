import SwiftUI
import UserNotifications

@MainActor
@Observable final class Radar {
    let api = RadarAPI()
    var items: [Release] = []
    var sources: [String] = []
    var disabled = Set(UserDefaults.standard.stringArray(forKey: "disabled") ?? [])
    var path: [String] = []
    var loading = false
    var error: String?
    var preferenceError = false
    var allowed = false
    var token: String?

    func refresh() async {
        guard !loading else { return }
        loading = true
        defer { loading = false }
        await permissions()
        do {
            let feed = try JSONDecoder().decode(Feed.self, from: await api.send("feed"))
            items = feed.items
            sources = feed.sources
            error = nil
            if token != nil { await save() }
        } catch RadarError.configuration {
            error = "Sunucu adresi henüz yapılandırılmadı."
        } catch {
            self.error = "Duyurular alınamadı. Bağlantını kontrol edip tekrar dene."
        }
    }

    func permissions() async {
        let center = UNUserNotificationCenter.current()
        let settings = await center.notificationSettings()
        allowed = settings.authorizationStatus == .authorized || settings.authorizationStatus == .provisional
        if allowed {
            UIApplication.shared.registerForRemoteNotifications()
        } else if settings.authorizationStatus == .denied {
            token = nil
            await save()
        }
    }

    func enable() async {
        let center = UNUserNotificationCenter.current()
        if await center.notificationSettings().authorizationStatus == .denied {
            if let url = URL(string: UIApplication.openSettingsURLString) {
                await UIApplication.shared.open(url)
            }
        } else {
            _ = try? await center.requestAuthorization(options: [.alert, .sound])
            await permissions()
        }
    }

    func save() async {
        guard !sources.isEmpty else { return }
        UserDefaults.standard.set(Array(disabled), forKey: "disabled")
        let preferences = Preferences(token: token, sources: sources.filter { !disabled.contains($0) })
        do {
            let body = String(decoding: try JSONEncoder().encode(preferences), as: UTF8.self)
            _ = try await api.send("preferences", body: body)
            preferenceError = false
        } catch {
            preferenceError = true
        }
    }
}

@MainActor final class AppDelegate: NSObject, UIApplicationDelegate, UNUserNotificationCenterDelegate {
    let radar = Radar()

    func application(_ application: UIApplication, didFinishLaunchingWithOptions options: [UIApplication.LaunchOptionsKey: Any]? = nil) -> Bool {
        UNUserNotificationCenter.current().delegate = self
        return true
    }

    func application(_ application: UIApplication, didRegisterForRemoteNotificationsWithDeviceToken data: Data) {
        radar.token = data.map { String(format: "%02x", $0) }.joined()
        Task { await radar.save() }
    }

    func application(_ application: UIApplication, didFailToRegisterForRemoteNotificationsWithError error: Error) {
        radar.preferenceError = true
    }

    nonisolated func userNotificationCenter(_ center: UNUserNotificationCenter, didReceive response: UNNotificationResponse) async {
        guard let id = response.notification.request.content.userInfo["releaseId"] as? String else { return }
        await MainActor.run { radar.path = [id] }
        await radar.refresh()
    }

    nonisolated func userNotificationCenter(_ center: UNUserNotificationCenter, willPresent notification: UNNotification) async -> UNNotificationPresentationOptions {
        await radar.refresh()
        return [.banner, .sound]
    }
}

@main struct ReleaseRadarApp: App {
    @UIApplicationDelegateAdaptor(AppDelegate.self) private var delegate

    var body: some Scene {
        WindowGroup { FeedView(radar: delegate.radar) }
    }
}
