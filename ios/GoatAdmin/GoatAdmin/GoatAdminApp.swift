import SwiftUI

@main
struct GoatAdminApp: App {
    @State private var session = AppSession()

    var body: some Scene {
        WindowGroup {
            RootView()
                .environment(session)
                .environment(\.timeZone, Fmt.taipei)  // 所有日期選擇器都以台北時間操作
                .environment(\.locale, Locale(identifier: "zh-Hant-TW"))
        }
    }
}

struct RootView: View {
    @Environment(AppSession.self) private var session

    var body: some View {
        Group {
            if session.isRestoring {
                ProgressView()
            } else if session.isLoggedIn {
                TabView {
                    BookingListView()
                        .tabItem { Label("訂單", systemImage: "list.bullet.rectangle") }
                    RoomTypesView()
                        .tabItem { Label("房型", systemImage: "bed.double") }
                    SettingsView()
                        .tabItem { Label("設定", systemImage: "gearshape") }
                }
            } else {
                LoginView()
            }
        }
        .task { await session.restore() }
    }
}

struct LoginView: View {
    @Environment(AppSession.self) private var session
    @State private var username = ""
    @State private var password = ""
    @State private var error: String?
    @State private var isWorking = false

    var body: some View {
        @Bindable var session = session
        NavigationStack {
            Form {
                Section {
                    TextField("帳號", text: $username)
                        .textContentType(.username)
                        .textInputAutocapitalization(.never)
                        .autocorrectionDisabled()
                    SecureField("密碼", text: $password)
                        .textContentType(.password)
                }
                if let error {
                    Section { Text(error).foregroundStyle(.red) }
                }
                Section {
                    Button {
                        Task { await login() }
                    } label: {
                        HStack {
                            Text("登入")
                            if isWorking { Spacer(); ProgressView() }
                        }
                    }
                    .disabled(username.isEmpty || password.isEmpty || isWorking)
                }
                Section("伺服器") {
                    TextField("伺服器網址", text: $session.serverURL)
                        .keyboardType(.URL)
                        .textInputAutocapitalization(.never)
                        .autocorrectionDisabled()
                }
            }
            .navigationTitle("山羊青旅 訂房後台")
            .navigationBarTitleDisplayMode(.inline)
        }
    }

    private func login() async {
        isWorking = true
        defer { isWorking = false }
        do {
            try await session.login(username: username, password: password)
            password = ""
            error = nil
        } catch {
            self.error = error.localizedDescription
        }
    }
}

// MARK: - 共用小元件

struct StatusBadge: View {
    let status: String
    let label: String

    private var color: Color {
        switch status {
        case "pending": .orange
        case "reported": .red
        case "confirmed": .green
        default: .gray
        }
    }

    var body: some View {
        Text(label)
            .font(.caption.weight(.medium))
            .padding(.horizontal, 8)
            .padding(.vertical, 2)
            .background(color.opacity(0.18), in: Capsule())
            .foregroundStyle(color)
    }
}

extension View {
    /// 顯示錯誤訊息的共用提示框
    func errorAlert(_ message: Binding<String?>) -> some View {
        alert("發生錯誤", isPresented: Binding(get: { message.wrappedValue != nil }, set: { if !$0 { message.wrappedValue = nil } })) {
            Button("好", role: .cancel) {}
        } message: {
            Text(message.wrappedValue ?? "")
        }
    }
}
