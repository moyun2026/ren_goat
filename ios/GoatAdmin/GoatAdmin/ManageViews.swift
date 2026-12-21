import SwiftUI

// MARK: - 新增訂房

struct NewBookingView: View {
    var onCreated: (Booking) -> Void

    @Environment(AppSession.self) private var session
    @Environment(\.dismiss) private var dismiss
    @State private var roomTypes: [RoomType] = []
    @State private var isLoading = true
    @State private var isSaving = false
    @State private var error: String?

    @State private var guestName = ""
    @State private var guestPhone = ""
    @State private var guestEmail = ""
    @State private var checkIn = Fmt.taipeiCalendar.startOfDay(for: .now.addingTimeInterval(7 * 86400))
    @State private var nights = 1
    @State private var roomTypeID: Int?
    @State private var roomCount = 1
    @State private var guestCount = 2
    @State private var totalAmount = ""
    @State private var depositAmount = ""
    @State private var expiresAt = Date.now.addingTimeInterval(72 * 3600)
    @State private var customFreeCancel = false
    @State private var freeCancelUntil = Date.now
    @State private var freeCancelDays = 7
    @State private var guestNote = ""
    @State private var internalNote = ""

    private var checkOut: Date {
        Fmt.taipeiCalendar.date(byAdding: .day, value: nights, to: checkIn) ?? checkIn
    }

    private var canSave: Bool {
        !guestName.trimmingCharacters(in: .whitespaces).isEmpty && guestEmail.contains("@") && roomTypeID != nil
            && Int(totalAmount) != nil && Int(depositAmount) != nil && !isSaving
    }

    var body: some View {
        NavigationStack {
            Form {
                if isLoading {
                    ProgressView()
                } else if roomTypes.isEmpty {
                    Text("請先到「房型」分頁新增至少一個啟用中的房型。").foregroundStyle(.secondary)
                } else {
                    Section("客人") {
                        TextField("姓名", text: $guestName).textContentType(.name)
                        TextField("電話", text: $guestPhone).keyboardType(.phonePad)
                        TextField("Email（確認信寄到這裡）", text: $guestEmail)
                            .keyboardType(.emailAddress)
                            .textInputAutocapitalization(.never)
                            .autocorrectionDisabled()
                    }
                    Section("日期與房型") {
                        DatePicker("入住", selection: $checkIn, displayedComponents: .date)
                        Stepper("住 \(nights) 晚", value: $nights, in: 1...90)
                        LabeledContent("退房", value: Fmt.day(checkOut))
                        Picker("房型", selection: $roomTypeID) {
                            ForEach(roomTypes) { room in
                                Text("\(room.name)（\(room.capacity) 人）").tag(Optional(room.id))
                            }
                        }
                        Stepper("\(roomCount) 間", value: $roomCount, in: 1...20)
                        Stepper("\(guestCount) 人", value: $guestCount, in: 1...60)
                    }
                    Section("金額（新台幣）") {
                        LabeledContent("總金額") {
                            TextField("0", text: $totalAmount).keyboardType(.numberPad).multilineTextAlignment(.trailing)
                        }
                        LabeledContent("訂金") {
                            TextField("0", text: $depositAmount).keyboardType(.numberPad).multilineTextAlignment(.trailing)
                        }
                    }
                    Section {
                        DatePicker("連結有效期限", selection: $expiresAt, in: Date.now...)
                        Toggle("自訂免費取消期限", isOn: $customFreeCancel)
                        if customFreeCancel {
                            DatePicker("免費取消期限", selection: $freeCancelUntil)
                        }
                    } footer: {
                        Text(customFreeCancel ? "時間皆為台灣時間。" : "未自訂時為入住前 \(freeCancelDays) 天的 23:59。時間皆為台灣時間。")
                    }
                    Section("給客人的備註（顯示在頁面與確認信）") {
                        TextField("例如：含早餐", text: $guestNote, axis: .vertical).lineLimit(2...5)
                    }
                    Section("內部備註（客人看不到）") {
                        TextField("", text: $internalNote, axis: .vertical).lineLimit(2...5)
                    }
                }
            }
            .scrollDismissesKeyboard(.immediately)  // 數字鍵盤沒有收合鍵，捲動時收起
            .navigationTitle("新增訂房")
            .navigationBarTitleDisplayMode(.inline)
            .toolbar {
                ToolbarItem(placement: .cancellationAction) { Button("取消") { dismiss() } }
                ToolbarItem(placement: .confirmationAction) {
                    Button("建立") { Task { await save() } }.disabled(!canSave)
                }
            }
            .task { await load() }
            .errorAlert($error)
        }
    }

    private func load() async {
        defer { isLoading = false }
        do {
            let rooms: [RoomType] = try await session.get("/room-types")
            roomTypes = rooms.filter { $0.isActive == 1 }
            roomTypeID = roomTypes.first?.id
            let settings: [String: String] = try await session.get("/settings")
            if let hours = Double(settings["link_valid_hours"] ?? "") {
                expiresAt = Date.now.addingTimeInterval(hours * 3600)
            }
            if let days = Int(settings["free_cancel_days"] ?? "") { freeCancelDays = days }
        } catch {
            self.error = error.localizedDescription
        }
    }

    private func save() async {
        guard let roomTypeID, let total = Int(totalAmount), let deposit = Int(depositAmount) else { return }
        isSaving = true
        defer { isSaving = false }
        var body: [String: Any] = [
            "guest_name": guestName, "guest_phone": guestPhone, "guest_email": guestEmail,
            "check_in": Fmt.day(checkIn), "check_out": Fmt.day(checkOut),
            "room_type_id": roomTypeID, "room_count": roomCount, "guest_count": guestCount,
            "total_amount": total, "deposit_amount": deposit,
            "guest_note": guestNote, "internal_note": internalNote,
            "expires_at": Fmt.iso(expiresAt),
        ]
        if customFreeCancel { body["free_cancel_until"] = Fmt.iso(freeCancelUntil) }
        do {
            let created: Booking = try await session.send("POST", "/bookings", body: body)
            dismiss()
            onCreated(created)
        } catch {
            self.error = error.localizedDescription
        }
    }
}

// MARK: - 房型

struct RoomTypesView: View {
    @Environment(AppSession.self) private var session
    @State private var roomTypes: [RoomType] = []
    @State private var editing: RoomTypeDraft?
    @State private var error: String?

    var body: some View {
        NavigationStack {
            List(roomTypes) { room in
                Button {
                    editing = RoomTypeDraft(room)
                } label: {
                    VStack(alignment: .leading, spacing: 2) {
                        HStack {
                            Text(room.name).font(.headline)
                            if room.isActive == 0 { StatusBadge(status: "off", label: "已停用") }
                        }
                        Text("\(room.capacity) 人　\(room.quantity) 間　參考價 \(Fmt.money(room.basePrice))")
                            .font(.footnote).foregroundStyle(.secondary)
                    }
                }
                .tint(.primary)
            }
            .overlay {
                if roomTypes.isEmpty { ContentUnavailableView("尚未建立房型", systemImage: "bed.double", description: Text("按右上角的＋新增")) }
            }
            .navigationTitle("房型")
            .toolbar {
                ToolbarItem(placement: .primaryAction) {
                    Button { editing = RoomTypeDraft() } label: { Label("新增房型", systemImage: "plus") }
                }
            }
            .sheet(item: $editing) { draft in
                RoomTypeEditor(draft: draft) { await load() }
            }
            .task { await load() }
            .refreshable { await load() }
            .errorAlert($error)
        }
    }

    private func load() async {
        do {
            roomTypes = try await session.get("/room-types")
        } catch is CancellationError {
        } catch {
            self.error = error.localizedDescription
        }
    }
}

struct RoomTypeDraft: Identifiable {
    let id = UUID()
    var roomID: Int?
    var name = ""
    var capacity = 2
    var basePrice = ""
    var quantity = 1
    var isActive = true

    init() {}

    init(_ room: RoomType) {
        roomID = room.id
        name = room.name
        capacity = room.capacity
        basePrice = String(room.basePrice)
        quantity = room.quantity
        isActive = room.isActive == 1
    }
}

struct RoomTypeEditor: View {
    @State var draft: RoomTypeDraft
    var onSaved: () async -> Void

    @Environment(AppSession.self) private var session
    @Environment(\.dismiss) private var dismiss
    @State private var error: String?
    @State private var isSaving = false

    var body: some View {
        NavigationStack {
            Form {
                Section {
                    TextField("房型名稱", text: $draft.name)
                    Stepper("可住 \(draft.capacity) 人", value: $draft.capacity, in: 1...30)
                    LabeledContent("參考價／晚") {
                        TextField("0", text: $draft.basePrice).keyboardType(.numberPad).multilineTextAlignment(.trailing)
                    }
                }
                Section {
                    Stepper("共 \(draft.quantity) 間", value: $draft.quantity, in: 1...50)
                } footer: {
                    Text("同日期「已回報＋已確認」的訂單達到這個數字後，其他客人的連結會自動關閉。")
                }
                Section {
                    Toggle("啟用", isOn: $draft.isActive)
                } footer: {
                    Text("停用後建立訂房時不會出現，既有訂單不受影響。")
                }
            }
            .scrollDismissesKeyboard(.immediately)  // 數字鍵盤沒有收合鍵，捲動時收起
            .navigationTitle(draft.roomID == nil ? "新增房型" : "編輯房型")
            .navigationBarTitleDisplayMode(.inline)
            .toolbar {
                ToolbarItem(placement: .cancellationAction) { Button("取消") { dismiss() } }
                ToolbarItem(placement: .confirmationAction) {
                    Button("儲存") { Task { await save() } }
                        .disabled(draft.name.trimmingCharacters(in: .whitespaces).isEmpty || isSaving)
                }
            }
            .errorAlert($error)
        }
    }

    private func save() async {
        isSaving = true
        defer { isSaving = false }
        let body: [String: Any] = [
            "name": draft.name, "capacity": draft.capacity, "base_price": Int(draft.basePrice) ?? 0,
            "quantity": draft.quantity, "is_active": draft.isActive,
        ]
        do {
            if let roomID = draft.roomID {
                let _: RoomType = try await session.send("PATCH", "/room-types/\(roomID)", body: body)
            } else {
                let _: RoomType = try await session.send("POST", "/room-types", body: body)
            }
            await onSaved()
            dismiss()
        } catch {
            self.error = error.localizedDescription
        }
    }
}

// MARK: - 設定

struct SettingsView: View {
    @Environment(AppSession.self) private var session
    @State private var values: [String: String] = [:]
    @State private var isLoaded = false
    @State private var isSaving = false
    @State private var savedAt: Date?
    @State private var error: String?
    @State private var confirmLogout = false

    private func field(_ key: String) -> Binding<String> {
        Binding(get: { values[key] ?? "" }, set: { values[key] = $0 })
    }

    var body: some View {
        NavigationStack {
            Form {
                if isLoaded {
                    Section {
                        TextField("銀行", text: field("bank_name"))
                        TextField("分行", text: field("bank_branch"))
                        TextField("帳號", text: field("bank_account")).keyboardType(.numbersAndPunctuation)
                        TextField("戶名", text: field("bank_holder"))
                    } header: {
                        Text("銀行轉帳")
                    } footer: {
                        Text("帳號留空時，客人頁面不會出現銀行轉帳。")
                    }
                    Section {
                        TextField("收款碼圖片網址", text: field("linepay_qr_url"))
                            .keyboardType(.URL).textInputAutocapitalization(.never).autocorrectionDisabled()
                    } header: {
                        Text("LINE Pay 收款碼")
                    } footer: {
                        Text("以 https:// 或 / 開頭。留空時客人頁面不會出現 LINE Pay。")
                    }
                    Section {
                        LabeledContent("連結有效時數") {
                            TextField("72", text: field("link_valid_hours")).keyboardType(.numberPad).multilineTextAlignment(.trailing)
                        }
                        LabeledContent("免費取消天數") {
                            TextField("7", text: field("free_cancel_days")).keyboardType(.numberPad).multilineTextAlignment(.trailing)
                        }
                        LabeledContent("LINE 官方帳號") {
                            TextField("@", text: field("contact_line")).textInputAutocapitalization(.never).multilineTextAlignment(.trailing)
                        }
                    } header: {
                        Text("預設值")
                    } footer: {
                        Text("免費取消天數：入住前幾天的 23:59 之前可免費取消。")
                    }
                    Section("取消方法（顯示在確認信與客人頁面）") {
                        TextField("", text: field("cancel_method"), axis: .vertical).lineLimit(2...6)
                    }
                    Section {
                        Button {
                            Task { await save() }
                        } label: {
                            HStack {
                                Text("儲存設定")
                                Spacer()
                                if isSaving { ProgressView() } else if savedAt != nil { Image(systemName: "checkmark").foregroundStyle(.green) }
                            }
                        }
                        .disabled(isSaving)
                    }
                    Section {
                        NavigationLink("訂房須知") { NoticeEditor() }
                    }
                }
                Section("帳號") {
                    LabeledContent("登入身分", value: session.staff?.displayName ?? "")
                    LabeledContent("伺服器", value: session.serverURL)
                    Button("登出", role: .destructive) { confirmLogout = true }
                }
            }
            .scrollDismissesKeyboard(.immediately)  // 數字鍵盤沒有收合鍵，捲動時收起
            .navigationTitle("設定")
            .task { await load() }
            .errorAlert($error)
            .confirmationDialog("確定要登出嗎？", isPresented: $confirmLogout, titleVisibility: .visible) {
                Button("登出", role: .destructive) { Task { await session.logout() } }
            }
        }
    }

    private func load() async {
        do {
            values = try await session.get("/settings")
            isLoaded = true
        } catch is CancellationError {
        } catch {
            self.error = error.localizedDescription
        }
    }

    private func save() async {
        isSaving = true
        defer { isSaving = false }
        do {
            values = try await session.send("PUT", "/settings", body: values)
            savedAt = .now
        } catch {
            savedAt = nil
            self.error = error.localizedDescription
        }
    }
}

struct NoticeEditor: View {
    @Environment(AppSession.self) private var session
    @State private var text = ""
    @State private var isLoaded = false
    @State private var isSaving = false
    @State private var saved = false
    @State private var error: String?

    var body: some View {
        VStack(alignment: .leading, spacing: 0) {
            Text("每一段以空行分隔，段落第一行是標題。已同意的客人仍會看到當時同意的版本。")
                .font(.footnote).foregroundStyle(.secondary).padding()
            TextEditor(text: $text)
                .padding(.horizontal, 12)
                .disabled(!isLoaded)
        }
        .navigationTitle("訂房須知")
        .navigationBarTitleDisplayMode(.inline)
        .toolbar {
            ToolbarItem(placement: .confirmationAction) {
                Button(saved ? "已儲存" : "儲存") { Task { await save() } }
                    .disabled(!isLoaded || isSaving || text.trimmingCharacters(in: .whitespacesAndNewlines).isEmpty)
            }
        }
        .onChange(of: text) { saved = false }
        .task {
            do {
                let notice: Notice = try await session.get("/notice")
                text = notice.body
                isLoaded = true
            } catch {
                self.error = error.localizedDescription
            }
        }
        .errorAlert($error)
    }

    private func save() async {
        isSaving = true
        defer { isSaving = false }
        do {
            let _: Notice = try await session.send("PUT", "/notice", body: ["body": text])
            saved = true
        } catch {
            self.error = error.localizedDescription
        }
    }
}
