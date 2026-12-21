# CleanMac

App macOS (Apple Silicon / M1) quét & dọn cache, file rác ẩn, dữ liệu hệ thống và dữ liệu ứng dụng.

## Cài vào Mac (khuyến nghị)

```bash
cd "/Users/nguyenphuocsang/Documents/Clean Mac"
chmod +x Scripts/*.sh
./Scripts/install.sh
```

Sau đó mở từ **Launchpad** / **Applications**.

## Phát hành cập nhật (không cần cài lại)

```bash
./Scripts/publish-update.sh patch   # 1.3.0 → 1.3.1
# hoặc: ./Scripts/publish-update.sh minor
# hoặc: ./Scripts/publish-update.sh 1.4.0
```

App đã cài sẽ **tự kiểm tra** feed `dist/update/latest.json` và **tự cập nhật** (`auto_apply`).  
Trong UI cũng có **Kiểm tra cập nhật** / **Cập nhật ngay**.

Kênh cập nhật:
- `~/Library/Application Support/CleanMac/channel.json`
- Feed: `~/Library/Application Support/CleanMac/update/latest.json`

## Chỉ build (không cài)

```bash
./Scripts/make-app.sh
open dist/CleanMac.app
```

File zip: `dist/CleanMac-macOS.zip`

## Dùng nhanh không cần .app

```bash
python3 CleanMac.py
```

Mở http://127.0.0.1:8787/

## Windows 10/11

```bash
./Scripts/make-windows.sh   # tạo dist/CleanMac-Windows.zip (publish-update.sh cũng tự chạy)
```

Trên máy Windows: giải nén → nhấp đúp **Cai dat CleanMac.bat** → mở CleanMac từ Start Menu.
Lần đầu nếu chưa có Python 3.9+, launcher tự cài qua `winget`. Muốn file `.exe` không cần Python:
chạy `build-exe.ps1` trong thư mục giải nén (cần PyInstaller, build trên Windows).

Bản Windows dùng chung `CleanMac.py`, có bộ hạng mục riêng: Temp, Thùng rác, cache trình duyệt,
shader GPU, **bản cập nhật Windows đã tải** (SoftwareDistribution\Download, Delivery Optimization),
Windows.old, log CBS/DISM, memory dump, dọn WinSxS bằng DISM… Quyền Quản trị xin qua UAC.

## Chức năng

- Quét máy / Quét sâu (ẩn) / Quét dữ liệu hệ thống / Quét ứng dụng
- Dọn bản cập nhật hệ thống đã tải (CLT/OTA/IPSW, `/Library/Updates`, leftover Update volume)
- Quét sâu kiểu CleanMyMac: DMG/PKG, file lớn & cũ, Spotify/chat cache, AI models, bảo trì DNS/periodic
- Homebrew dùng lệnh gốc `brew cleanup -s`; Docker không prune volume
- Gỡ cài đặt ứng dụng kèm dữ liệu thừa (Application Support, Caches, Preferences, Containers, LaunchAgents…). macOS: thoát app rồi chuyển vào Thùng rác; Windows: chạy trình gỡ chính thức (MSI/UninstallString) qua một lần UAC
- Windows: rà soát app Microsoft/Store cài sẵn (Candy Crush, Bing News, Clipchamp, Tips, Teams cá nhân, TikTok…), nút "Chọn app rác Microsoft", gỡ cho mọi tài khoản + gỡ bản provisioned và tắt tự cài lại app quảng cáo. Store, winget, Defender, codec, runtime luôn bị khóa
- Dọn có chọn lọc + thử lại với quyền Quản trị
- Gợi ý thoát Cursor/Chrome trước khi dọn dữ liệu app

## Lưu ý

- Giữ app trên Dock khi đang dùng; đóng app = tắt server
- Nếu Gatekeeper chặn: **System Settings → Privacy & Security → Open Anyway**
- Một số file SIP của Apple không xóa được — bình thường
