import Foundation
import Observation
import Security

// MARK: - 資料模型（對應後端 /api/admin 的 JSON）

struct Staff: Codable {
    let id: Int
    let username: String
    let displayName: String
}

struct LoginResponse: Decodable {
    let token: String
    let staff: Staff
}

struct Booking: Decodable, Identifiable {
    let id: Int
    let code: String
    let guestName: String
    let guestPhone: String
    let guestEmail: String
    let checkIn: String
    let checkOut: String
    let roomTypeId: Int
    let roomCount: Int
    let guestCount: Int
    let totalAmount: Int
    let depositAmount: Int
    let balanceAmount: Int
    let guestNote: String
    let internalNote: String
    let status: String
    let statusLabel: String
    let closeReason: String?
    let expiresAt: String
    let freeCancelUntil: String?
    let agreedAt: String?
    let paymentMethod: String?
    let bankLast5: String?
    let linepayPayerName: String?
    let linepayPaidAt: String?
    let reportedAt: String?
    let confirmedAt: String?
    let link: String
    let roomTypeName: String
    let nights: Int
    // 以下只有明細或建立時才有
    let events: [BookingEvent]?
    let emails: [OutboxEmail]?
    let overlapping: [OverlappingBooking]?
    let warnings: [String]?
}

struct BookingEvent: Decodable, Identifiable {
    let id: Int
    let actorType: String
    let event: String
    let detail: String
    let createdAt: String
    let staffName: String?
}

struct OutboxEmail: Decodable, Identifiable {
    let id: Int
    let toEmail: String
    let subject: String
    let status: String
    let lastError: String
    let sentAt: String?
}

struct OverlappingBooking: Decodable, Identifiable {
    let id: Int
    let code: String
    let guestName: String
    let statusLabel: String
    let checkIn: String
    let checkOut: String
}

struct RoomType: Decodable, Identifiable {
    let id: Int
    let name: String
    let capacity: Int
    let basePrice: Int
    let quantity: Int
    let isActive: Int
}

struct Notice: Decodable {
    let id: Int
    let body: String
}

struct APIError: LocalizedError {
    let message: String
    var errorDescription: String? { message }
}

// MARK: - 登入狀態與 API 連線

@MainActor
@Observable
final class AppSession {
    #if DEBUG
    static let defaultServer = "http://localhost:8765"
    #else
    static let defaultServer = "https://www.goathostel.com"
    #endif

    private(set) var staff: Staff?
    private(set) var isRestoring = true
    var serverURL: String {
        didSet { UserDefaults.standard.set(serverURL, forKey: "serverURL") }
    }

    private var token: String?
    private let urlSession: URLSession = {
        let config = URLSessionConfiguration.ephemeral
        config.httpShouldSetCookies = false  // APP 只用 Bearer 權杖，不收 cookie
        config.httpCookieAcceptPolicy = .never
        config.timeoutIntervalForRequest = 20
        return URLSession(configuration: config)
    }()
    private let decoder: JSONDecoder = {
        let decoder = JSONDecoder()
        decoder.keyDecodingStrategy = .convertFromSnakeCase
        return decoder
    }()

    init() {
        serverURL = UserDefaults.standard.string(forKey: "serverURL") ?? Self.defaultServer
        token = Keychain.load()
        #if DEBUG
        // 僅除錯版：自動化測試可用啟動環境變數帶入測試權杖，免經過登入畫面。正式版不含這段。
        if let debugToken = ProcessInfo.processInfo.environment["GOAT_DEBUG_TOKEN"], !debugToken.isEmpty {
            token = debugToken
        }
        #endif
    }

    var isLoggedIn: Bool { staff != nil }

    /// 啟動時用鑰匙圈裡的權杖確認登入是否仍有效。
    func restore() async {
        defer { isRestoring = false }
        guard token != nil else { return }
        do {
            staff = try await get("/me")
        } catch let error as APIError where error.message == Self.unauthorized {
            // 權杖已失效，send() 已清除
        } catch {
            // 網路問題：保留權杖，讓使用者在登入畫面重試
        }
    }

    func login(username: String, password: String) async throws {
        let response: LoginResponse = try await send("POST", "/login", body: ["username": username, "password": password])
        token = response.token
        Keychain.save(response.token)
        staff = response.staff
    }

    func logout() async {
        let _: [String: Bool]? = try? await send("POST", "/logout", body: [:])
        clearLogin()
    }

    private func clearLogin() {
        token = nil
        staff = nil
        Keychain.delete()
    }

    func get<T: Decodable>(_ path: String, query: [String: String] = [:]) async throws -> T {
        try await send("GET", path, query: query)
    }

    private static let unauthorized = "登入已失效，請重新登入"

    func send<T: Decodable>(
        _ method: String, _ path: String, query: [String: String] = [:], body: [String: Any]? = nil
    ) async throws -> T {
        let base = serverURL.trimmingCharacters(in: .whitespacesAndNewlines).trimmingCharacters(in: CharacterSet(charactersIn: "/"))
        guard var components = URLComponents(string: base + "/api/admin" + path),
              let scheme = components.scheme, scheme == "https" || scheme == "http" else {
            throw APIError(message: "伺服器網址不正確")
        }
        if !query.isEmpty {
            components.queryItems = query.map { URLQueryItem(name: $0.key, value: $0.value) }
        }
        guard let url = components.url else { throw APIError(message: "伺服器網址不正確") }

        var request = URLRequest(url: url)
        request.httpMethod = method
        request.setValue("application/json", forHTTPHeaderField: "Accept")
        if let token { request.setValue("Bearer \(token)", forHTTPHeaderField: "Authorization") }
        if let body {
            request.setValue("application/json", forHTTPHeaderField: "Content-Type")
            request.httpBody = try JSONSerialization.data(withJSONObject: body)
        }

        let data: Data
        let response: URLResponse
        do {
            (data, response) = try await urlSession.data(for: request)
        } catch {
            throw APIError(message: "無法連線到伺服器：\(error.localizedDescription)")
        }
        guard let http = response as? HTTPURLResponse else { throw APIError(message: "伺服器回應異常") }
        if http.statusCode == 401 && path != "/login" {
            clearLogin()
            throw APIError(message: Self.unauthorized)
        }
        guard (200..<300).contains(http.statusCode) else {
            let detail = (try? JSONSerialization.jsonObject(with: data) as? [String: Any])?["detail"] as? String
            throw APIError(message: detail ?? "操作失敗（HTTP \(http.statusCode)）")
        }
        do {
            return try decoder.decode(T.self, from: data)
        } catch {
            throw APIError(message: "無法解讀伺服器回應")
        }
    }
}

// MARK: - 鑰匙圈（登入權杖只存在這裡）

enum Keychain {
    private static let query: [String: Any] = [
        kSecClass as String: kSecClassGenericPassword,
        kSecAttrService as String: "com.goathostel.admin",
        kSecAttrAccount as String: "session-token",
    ]

    static func save(_ token: String) {
        delete()
        var attributes = query
        attributes[kSecValueData as String] = Data(token.utf8)
        attributes[kSecAttrAccessible as String] = kSecAttrAccessibleAfterFirstUnlockThisDeviceOnly
        SecItemAdd(attributes as CFDictionary, nil)
    }

    static func load() -> String? {
        var search = query
        search[kSecReturnData as String] = true
        search[kSecMatchLimit as String] = kSecMatchLimitOne
        var item: CFTypeRef?
        guard SecItemCopyMatching(search as CFDictionary, &item) == errSecSuccess, let data = item as? Data else { return nil }
        return String(data: data, encoding: .utf8)
    }

    static func delete() {
        SecItemDelete(query as CFDictionary)
    }
}

// MARK: - 顯示格式（時間一律以台北時間顯示）

enum Fmt {
    static let taipei = TimeZone(identifier: "Asia/Taipei")!

    static var taipeiCalendar: Calendar {
        var calendar = Calendar(identifier: .gregorian)
        calendar.timeZone = taipei
        return calendar
    }

    private static let isoFormatter = ISO8601DateFormatter()

    private static let displayFormatter: DateFormatter = {
        let formatter = DateFormatter()
        formatter.locale = Locale(identifier: "en_US_POSIX")
        formatter.timeZone = taipei
        formatter.dateFormat = "yyyy/MM/dd HH:mm"
        return formatter
    }()

    private static let dayFormatter: DateFormatter = {
        let formatter = DateFormatter()
        formatter.locale = Locale(identifier: "en_US_POSIX")
        formatter.timeZone = taipei
        formatter.dateFormat = "yyyy-MM-dd"
        return formatter
    }()

    private static let moneyFormatter: NumberFormatter = {
        let formatter = NumberFormatter()
        formatter.numberStyle = .decimal
        formatter.locale = Locale(identifier: "en_US")
        return formatter
    }()

    static func money(_ amount: Int) -> String {
        "NT$ " + (moneyFormatter.string(from: NSNumber(value: amount)) ?? String(amount))
    }

    static func parse(_ iso: String) -> Date? { isoFormatter.date(from: iso) }

    /// 後端的 UTC 時間字串 → 台北時間
    static func dateTime(_ iso: String?) -> String {
        guard let iso, let date = parse(iso) else { return "—" }
        return displayFormatter.string(from: date)
    }

    static func iso(_ date: Date) -> String { isoFormatter.string(from: date) }

    static func day(_ date: Date) -> String { dayFormatter.string(from: date) }

    static let statusLabels: [(key: String, label: String)] = [
        ("", "全部"), ("pending", "待付款"), ("reported", "待對帳"), ("confirmed", "已確認"),
        ("closed", "已關閉"), ("expired", "逾期"), ("cancelled", "已取消"),
    ]

    static let eventLabels: [String: String] = [
        "created": "建立", "agreed": "客人同意須知", "reported": "客人回報付款", "confirmed": "確認訂金",
        "closed": "關閉付款", "reopened": "重新開啟", "expired": "逾期", "cancelled": "取消", "updated": "修改",
        "report_rejected": "退回回報", "email_sent": "確認信已寄出", "email_failed": "確認信寄送失敗",
        "email_requeued": "重寄確認信",
    ]
}
