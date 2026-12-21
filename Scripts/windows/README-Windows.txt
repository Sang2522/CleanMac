CleanMac cho Windows 10/11
==========================

Cai dat
1. Giai nen CleanMac-Windows.zip.
2. Nhay dup "Cai dat CleanMac.bat".
   - Neu may chua co Python 3.9+, CleanMac tu cai bang winget lan dau mo.
3. Mo CleanMac tu Start Menu hoac Desktop. Giao dien mo trong trinh duyet
   tai http://127.0.0.1:8787/ - giu cua so den mo trong khi dung.

Chuc nang
- Quet thuong: Temp, Thung rac, thumbnail cache, cache Chrome/Edge/Firefox/Brave,
  shader GPU, npm/pip/Cargo/Go, Docker.
- Quet sau: Discord/Slack/Teams/Zalo, Spotify, VS Code/Cursor, file cai dat EXE/MSI,
  file lon & cu, tai do, AI models, flush DNS.
- Quet he thong (UAC): ban cap nhat Windows da tai (SoftwareDistribution\Download,
  Delivery Optimization), Windows\Temp, log CBS/DISM, memory dump, Prefetch,
  $PatchCache$, Windows.old, don WinSxS bang DISM, backup iPhone.

Muc co nhan CAN THAN khong duoc chon san - xem ky truoc khi don.

Tuy chon: tao CleanMac.exe (khong can Python)
  powershell -ExecutionPolicy Bypass -File .\build-exe.ps1
  roi chay lai "Cai dat CleanMac.bat".
