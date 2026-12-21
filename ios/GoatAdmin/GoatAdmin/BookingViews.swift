import SwiftUI

// MARK: - 訂單列表

struct BookingListView: View {
    @Environment(AppSession.self) private var session
    @State private var bookings: [Booking] = []
    @State private var status = ""
    @State private var query = ""
    @State private var error: String?
    @State private var hasLoaded = false
    @State private var showNew = false
    @State private var path: [Int] = []

    var body: some View {
        NavigationStack(path: $path) {
            List {
                Section {
                    ScrollView(.horizontal, showsIndicators: false) {
                        HStack(spacing: 8) {
                            ForEach(Fmt.statusLabels, id: \.key) { item in
                                Button(item.label) { status = item.key }
                                    .buttonStyle(.bordered)
                                    .buttonBorderShape(.capsule)
                                    .tint(status == item.key ? .accentColor : .gray)
                                    .font(.subheadline)
                            }
                        }
                        .padding(.horizontal)
                    }
                    .listRowInsets(EdgeInsets())
                    .listRowBackground(Color.clear)
                }
                Section {
                    ForEach(bookings) { booking in
                        NavigationLink(value: booking.id) { BookingRow(booking: booking) }
                    }
                    if hasLoaded && bookings.isEmpty {
                        Text("沒有符合的訂單").foregroundStyle(.secondary)
                    }
                }
            }
            .navigationTitle("訂單")
            .navigationDestination(for: Int.self) { BookingDetailView(bookingID: $0) }
            .searchable(text: $query, prompt: "姓名、電話、Email、訂單編號")
            .onSubmit(of: .search) { Task { await load() } }
            .onChange(of: query) { _, newValue in
                if newValue.isEmpty { Task { await load() } }
            }
            .refreshable { await load() }
            .task(id: status) { await load() }
            .onChange(of: path) { _, newPath in
                if newPath.isEmpty { Task { await load() } }  // 從明細返回時更新狀態
            }
            .toolbar {
                ToolbarItem(placement: .primaryAction) {
                    Button { showNew = true } label: { Label("新增訂房", systemImage: "plus") }
                }
            }
            .sheet(isPresented: $showNew) {
                NewBookingView { created in path.append(created.id) }
            }
            .errorAlert($error)
        }
    }

    private func load() async {
        var parameters: [String: String] = [:]
        if !status.isEmpty { parameters["status"] = status }
        let trimmed = query.trimmingCharacters(in: .whitespaces)
        if !trimmed.isEmpty { parameters["q"] = trimmed }
        do {
            bookings = try await session.get("/bookings", query: parameters)
            hasLoaded = true
        } catch is CancellationError {
        } catch {
            self.error = error.localizedDescription
        }
    }
}

struct BookingRow: View {
    let booking: Booking

    var body: some View {
        VStack(alignment: .leading, spacing: 4) {
            HStack {
                Text(booking.guestName).font(.headline)
                Spacer()
                StatusBadge(status: booking.status, label: booking.statusLabel)
            }
            Text("\(booking.checkIn) → \(booking.checkOut)（\(booking.nights) 晚）")
                .font(.subheadline)
            Text("\(booking.roomTypeName)　訂金 \(Fmt.money(booking.depositAmount))")
                .font(.footnote)
                .foregroundStyle(.secondary)
            if booking.status == "pending" {
                Text("連結期限 \(Fmt.dateTime(booking.expiresAt))")
                    .font(.footnote)
                    .foregroundStyle(.secondary)
            }
        }
        .padding(.vertical, 2)
    }
}

// MARK: - 訂單明細與操作

struct BookingAction: Identifiable {
    let id: String  // 後端的 action 名稱
    let title: String
    let message: String
    let asksReason: Bool
    let isDestructive: Bool
}

struct BookingDetailView: View {
    let bookingID: Int
    @Environment(AppSession.self) private var session
    @State private var booking: Booking?
    @State private var error: String?
    @State private var pending: BookingAction?
    @State private var reason = ""
    @State private var isWorking = false
    @State private var copied = false

    var body: some View {
        Group {
            if let booking {
                content(booking)
            } else {
                ProgressView()
            }
        }
        .navigationTitle(booking?.guestName ?? "訂單")
        .navigationBarTitleDisplayMode(.inline)
        .task { await load() }
        .errorAlert($error)
        .alert(
            pending?.title ?? "",
            isPresented: Binding(get: { pending != nil }, set: { if !$0 { pending = nil } }),
            presenting: pending
        ) { action in
            if action.asksReason {
                TextField("原因（選填，會記在紀錄裡）", text: $reason)
            }
            Button(action.title, role: action.isDestructive ? .destructive : nil) {
                Task { await perform(action) }
            }
            Button("返回", role: .cancel) {}
        } message: { action in
            Text(action.message)
        }
    }

    private func actions(for booking: Booking) -> [BookingAction] {
        var list: [BookingAction] = []
        switch booking.status {
        case "reported":
            list.append(BookingAction(id: "confirm", title: "確認已收到訂金", message: "確認後會寄出訂房確認信給客人。", asksReason: false, isDestructive: false))
            list.append(BookingAction(id: "reject-report", title: "查無款項，退回", message: "訂單會回到待付款，客人可重新回報。系統不會通知客人，請自行聯絡。", asksReason: true, isDestructive: true))
        case "pending":
            list.append(BookingAction(id: "confirm", title: "直接確認（已另外收款）", message: "客人尚未在頁面回報付款。確認後會寄出訂房確認信。", asksReason: false, isDestructive: false))
            list.append(BookingAction(id: "close", title: "關閉付款", message: "客人的連結會顯示「已被其他旅客下訂」並提醒不要匯款。", asksReason: true, isDestructive: true))
        case "closed", "expired":
            list.append(BookingAction(id: "reopen", title: "重新開啟付款", message: "連結會恢復可付款，期限重新計算。", asksReason: false, isDestructive: false))
        case "confirmed":
            list.append(BookingAction(id: "resend-email", title: "重寄確認信", message: "再寄一次訂房確認信到 \(booking.guestEmail)。", asksReason: false, isDestructive: false))
        default:
            break
        }
        if booking.status != "cancelled" {
            list.append(BookingAction(id: "cancel", title: "取消訂單", message: "取消後無法復原。系統不會通知客人。", asksReason: true, isDestructive: true))
        }
        return list
    }

    @ViewBuilder
    private func content(_ b: Booking) -> some View {
        List {
            Section {
                HStack {
                    Text(b.code).font(.headline.monospaced())
                    Spacer()
                    StatusBadge(status: b.status, label: b.statusLabel)
                }
                if b.status == "closed" {
                    Text(b.closeReason == "taken" ? "原因：同房型同日期已有其他訂單先完成付款回報" : "原因：管理員關閉")
                        .font(.footnote).foregroundStyle(.secondary)
                }
                ForEach(actions(for: b)) { action in
                    Button(action.title, role: action.isDestructive ? .destructive : nil) {
                        reason = ""
                        pending = action
                    }
                    .disabled(isWorking)
                }
            }

            if let overlapping = b.overlapping, !overlapping.isEmpty {
                Section("同房型、日期重疊的其他訂單") {
                    ForEach(overlapping) { other in
                        NavigationLink(value: other.id) {
                            VStack(alignment: .leading) {
                                Text("\(other.guestName)　\(other.statusLabel)")
                                Text("\(other.code)　\(other.checkIn) → \(other.checkOut)")
                                    .font(.footnote).foregroundStyle(.secondary)
                            }
                        }
                    }
                }
            }

            Section("專屬連結") {
                Text(b.link).font(.footnote.monospaced()).textSelection(.enabled)
                if b.status == "pending" {
                    LabeledContent("有效期限", value: Fmt.dateTime(b.expiresAt))
                }
                Button {
                    UIPasteboard.general.string = b.link
                    copied = true
                } label: {
                    Label(copied ? "已複製" : "複製連結", systemImage: copied ? "checkmark" : "doc.on.doc")
                }
                if let url = URL(string: b.link) {
                    ShareLink(item: url) { Label("分享給客人", systemImage: "square.and.arrow.up") }
                }
            }

            Section("訂房內容") {
                LabeledContent("入住", value: b.checkIn)
                LabeledContent("退房", value: "\(b.checkOut)（\(b.nights) 晚）")
                LabeledContent("房型", value: "\(b.roomTypeName) × \(b.roomCount)")
                LabeledContent("人數", value: "\(b.guestCount) 人")
                LabeledContent("總金額", value: Fmt.money(b.totalAmount))
                LabeledContent("訂金", value: Fmt.money(b.depositAmount))
                LabeledContent("餘款", value: Fmt.money(b.balanceAmount))
                LabeledContent("免費取消期限", value: b.freeCancelUntil == nil ? "無" : Fmt.dateTime(b.freeCancelUntil))
            }

            Section("客人") {
                LabeledContent("姓名", value: b.guestName)
                if !b.guestPhone.isEmpty, let tel = URL(string: "tel:\(b.guestPhone.filter { $0.isNumber || $0 == "+" })") {
                    LabeledContent("電話") { Link(b.guestPhone, destination: tel) }
                }
                LabeledContent("Email", value: b.guestEmail)
                if !b.guestNote.isEmpty { LabeledContent("給客人的備註", value: b.guestNote) }
                if !b.internalNote.isEmpty { LabeledContent("內部備註", value: b.internalNote) }
            }

            Section("付款") {
                LabeledContent("同意須知", value: b.agreedAt == nil ? "尚未同意" : Fmt.dateTime(b.agreedAt))
                LabeledContent("訂金方式", value: methodLabel(b.paymentMethod))
                if let last5 = b.bankLast5 {
                    LabeledContent("帳號後五碼") { Text(last5).font(.body.monospaced().weight(.semibold)) }
                }
                if let payer = b.linepayPayerName {
                    LabeledContent("LINE Pay 付款人", value: payer)
                    LabeledContent("付款時間", value: b.linepayPaidAt ?? "—")
                }
                if b.reportedAt != nil { LabeledContent("回報時間", value: Fmt.dateTime(b.reportedAt)) }
                if b.confirmedAt != nil { LabeledContent("確認時間", value: Fmt.dateTime(b.confirmedAt)) }
            }

            if let emails = b.emails, !emails.isEmpty {
                Section("信件") {
                    ForEach(emails) { mail in
                        VStack(alignment: .leading, spacing: 2) {
                            Text(emailStatus(mail)).font(.subheadline)
                            Text(mail.toEmail).font(.footnote).foregroundStyle(.secondary)
                        }
                    }
                }
            }

            if let events = b.events {
                Section("紀錄") {
                    ForEach(events) { event in
                        VStack(alignment: .leading, spacing: 2) {
                            Text((Fmt.eventLabels[event.event] ?? event.event) + (event.staffName.map { "（\($0)）" } ?? ""))
                                .font(.subheadline)
                            if !event.detail.isEmpty {
                                Text(event.detail).font(.footnote).foregroundStyle(.secondary)
                            }
                            Text(Fmt.dateTime(event.createdAt)).font(.caption).foregroundStyle(.tertiary)
                        }
                    }
                }
            }
        }
        .refreshable { await load() }
    }

    private func methodLabel(_ method: String?) -> String {
        switch method {
        case "bank_transfer": "銀行轉帳"
        case "linepay_qr": "LINE Pay 收款碼"
        default: "尚未選擇"
        }
    }

    private func emailStatus(_ mail: OutboxEmail) -> String {
        switch mail.status {
        case "sent": "確認信已寄出 \(Fmt.dateTime(mail.sentAt))"
        case "failed": "確認信寄送失敗：\(mail.lastError)"
        default: "確認信待寄"
        }
    }

    private func load() async {
        do {
            booking = try await session.get("/bookings/\(bookingID)")
        } catch is CancellationError {
        } catch {
            self.error = error.localizedDescription
        }
    }

    private func perform(_ action: BookingAction) async {
        isWorking = true
        defer { isWorking = false }
        do {
            var body: [String: Any] = [:]
            if action.asksReason { body["reason"] = reason }
            booking = try await session.send("POST", "/bookings/\(bookingID)/\(action.id)", body: body)
            if action.id == "confirm" || action.id == "resend-email" {
                // 信在伺服器回應後才寄出，稍等再讀一次寄送結果
                try? await Task.sleep(for: .seconds(2))
                await load()
            }
        } catch {
            self.error = error.localizedDescription
        }
    }
}
