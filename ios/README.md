# 山羊青旅訂房後台 iOS APP

SwiftUI 原生 APP，給店家用的後台，連 `backend/` 的 `/api/admin`。iOS 17 以上、僅 iPhone 直向。沒有第三方套件。

## 功能

- 帳號密碼登入；登入權杖存在鑰匙圈，30 天內不用重新登入。
- 訂單：依狀態篩選、搜尋、下拉更新；明細可複製或分享專屬連結，看付款回報、信件與紀錄。
- 訂單操作：確認收到訂金、查無款項退回、關閉付款、重新開啟、取消、重寄確認信。
- 新增訂房、房型管理、設定（匯款資訊、LINE Pay 收款碼、預設值、取消方法、訂房須知）。

## 開啟與執行

用 Xcode 開 `ios/GoatAdmin/GoatAdmin.xcodeproj`，選模擬器執行。

- 除錯版（Debug）預設連 `http://localhost:8765`，請先在本機啟動後端；正式版（Release）預設連 `https://www.goathostel.com`。登入畫面可以改伺服器網址。
- 除錯版另外接受啟動環境變數 `GOAT_DEBUG_TOKEN`（後端登入權杖），供自動化測試略過登入畫面；正式版不含這段程式。

## 發佈到 TestFlight 前要做的

1. 在 Xcode 的 Signing & Capabilities 選開發者團隊（專案裡的 `DEVELOPMENT_TEAM` 是空的）。
2. Bundle ID 目前是 `com.goathostel.admin`，可依需要修改，並在 App Store Connect 建立對應的 App。
3. 加入 1024×1024 的 App 圖示到 `Assets.xcassets/AppIcon`（目前是空的，沒有圖示無法上傳）。
4. Product → Archive → Distribute App → TestFlight，再把三位使用者加為內部測試人員。

## 尚未做

- 客人回報付款時的推播通知（需要 APNs 金鑰與後端支援）。
- 修改既有訂單的內容（後端 API 已支援，APP 尚未做畫面）。
- App 圖示。
