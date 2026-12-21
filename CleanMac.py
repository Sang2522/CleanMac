#!/usr/bin/env python3
"""CleanMac — quét & dọn cache / file rác ẩn (UI web local)."""

from __future__ import annotations

import hashlib
import json
import os
import re
import shutil
import subprocess
import sys
import threading
import time
import urllib.error
import urllib.request
import webbrowser
from dataclasses import dataclass, field
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Callable, Dict, Iterable, List, Optional, Set, Tuple
from urllib.parse import urlparse


# ---- Version / update channel ----
APP_VERSION = "1.9.0"
IS_WINDOWS = sys.platform == "win32"
IS_FROZEN = bool(getattr(sys, "frozen", False))
HOME = Path.home()
LIBRARY = HOME / "Library"
if IS_WINDOWS:
    LOCALAPPDATA = Path(os.environ.get("LOCALAPPDATA") or (HOME / "AppData" / "Local"))
    APPDATA = Path(os.environ.get("APPDATA") or (HOME / "AppData" / "Roaming"))
    WINDIR = Path(os.environ.get("WINDIR") or r"C:\Windows")
    SYSTEM_DRIVE = Path((os.environ.get("SystemDrive") or "C:") + "\\")
    PROGRAMDATA = Path(os.environ.get("ProgramData") or r"C:\ProgramData")
    APP_SUPPORT = LOCALAPPDATA / "CleanMac"
else:
    LOCALAPPDATA = APPDATA = WINDIR = PROGRAMDATA = HOME
    SYSTEM_DRIVE = Path("/")
    APP_SUPPORT = LIBRARY / "Application Support" / "CleanMac"
CHANNEL_FILE = APP_SUPPORT / "channel.json"
UPDATE_FEED_DIR = APP_SUPPORT / "update"
UPDATE_FEED_FILE = UPDATE_FEED_DIR / "latest.json"
HOST = "127.0.0.1"
PORT = 8787

# Feed mặc định nằm trong Application Support (tránh TCC chặn Documents)
DEFAULT_LOCAL_FEEDS = [
    UPDATE_FEED_FILE,
    HOME / "Documents" / "Clean Mac" / "dist" / "update" / "latest.json",
]
if IS_WINDOWS:
    DEFAULT_LOCAL_FEEDS.append(Path(sys.argv[0]).resolve().parent / "update" / "latest.json")

# Skip descending into these directory names during deep walks
SKIP_DIR_NAMES = {
    "Library",  # only when under project trees — handled per-root
    "node_modules",
    ".git",
    ".svn",
    ".hg",
    "Pods",
    "Carthage",
    "vendor",
    ".Trash",
    "Movies",
    "Music",
    "Pictures",
    "Photos Library.photoslibrary",
    "iCloud Drive",  # name can vary
}


@dataclass
class Category:
    key: str
    title: str
    subtitle: str
    paths: List[Path] = field(default_factory=list)
    safe: bool = True
    skip_names: Set[str] = field(default_factory=set)
    special: Optional[str] = None
    deep: bool = False  # Quét sâu (ẩn)
    system: bool = False  # Quét dữ liệu hệ thống
    apps: bool = False  # Quét ứng dụng + dữ liệu kèm theo
    informational: bool = False  # chỉ đo/hiển thị, không tính vào tổng dọn


CATEGORIES: List[Category] = [
    # —— Quét thường ——
    Category(
        "user_caches",
        "Cache ứng dụng",
        "~/Library/Caches (trừ mục riêng)",
        [LIBRARY / "Caches"],
        skip_names={
            "CloudKit",
            "com.apple.accountsd",
            "com.apple.Safari",
            "FamilyCircle",
            "Homebrew",
            "pip",
            "Yarn",
            "uv",
            "org.swift.swiftpm",
            "CocoaPods",
            "Google",
            "com.google.Chrome",
            "com.microsoft.edgemac",
            "com.spotify.client",
            "com.spotify.client.helper",
        },
    ),
    Category("app_logs", "Log ứng dụng", "~/Library/Logs", [LIBRARY / "Logs"]),
    Category(
        "temp",
        "File tạm",
        "TMPDIR + TemporaryItems",
        [Path(os.environ.get("TMPDIR", "/tmp")), LIBRARY / "Caches" / "TemporaryItems"],
    ),
    Category("trash", "Thùng rác", "~/.Trash (ẩn)", [HOME / ".Trash"]),
    Category(
        "xcode_dd",
        "Xcode DerivedData",
        "Build cache Xcode",
        [LIBRARY / "Developer" / "Xcode" / "DerivedData"],
    ),
    Category(
        "xcode_archives",
        "Xcode Archives",
        "Bản archive cũ",
        [LIBRARY / "Developer" / "Xcode" / "Archives"],
        safe=False,
    ),
    Category(
        "ios_support",
        "iOS Device Support",
        "Symbol thiết bị iOS",
        [LIBRARY / "Developer" / "Xcode" / "iOS DeviceSupport"],
    ),
    Category(
        "homebrew",
        "Homebrew Cache",
        "brew cleanup -s + cache bottles",
        [LIBRARY / "Caches" / "Homebrew", Path("/opt/homebrew/var/cache")],
        special="brew_cleanup",
    ),
    Category("npm", "npm Cache", "~/.npm/_cacache", [HOME / ".npm" / "_cacache"]),
    Category("pip", "pip Cache", "~/Library/Caches/pip", [LIBRARY / "Caches" / "pip"]),
    Category(
        "yarn",
        "Yarn Cache",
        "Yarn cache",
        [LIBRARY / "Caches" / "Yarn", HOME / ".yarn" / "cache"],
    ),
    Category(
        "cargo_go_uv",
        "Cargo / Go / uv Cache",
        "~/.cargo + GOPATH mod cache + uv",
        [
            HOME / ".cargo" / "registry" / "cache",
            HOME / ".cargo" / "git" / "db",
            Path(os.environ.get("GOMODCACHE", str(HOME / "go" / "pkg" / "mod" / "cache"))),
            HOME / ".cache" / "uv",
            LIBRARY / "Caches" / "uv",
        ],
    ),
    Category(
        "docker",
        "Docker Cache",
        "docker system prune -af (không xóa volume)",
        [LIBRARY / "Containers" / "com.docker.docker" / "Data"],
        safe=False,
        special="docker",
    ),
    Category(
        "mail",
        "Mail Downloads",
        "File đính kèm Mail",
        [LIBRARY / "Containers" / "com.apple.mail" / "Data" / "Library" / "Mail Downloads"],
    ),
    Category(
        "safari",
        "Safari Cache",
        "Cache Safari",
        [LIBRARY / "Caches" / "com.apple.Safari"],
    ),
    # —— Quét sâu / file ẩn ——
    Category(
        "hidden_user_cache",
        "Ẩn: ~/.cache",
        "Thư mục cache ẩn của user",
        [HOME / ".cache"],
        deep=True,
    ),
    Category(
        "crash_reports",
        "Ẩn: Crash / Diagnostic",
        "DiagnosticReports + CrashReporter",
        [
            LIBRARY / "Logs" / "DiagnosticReports",
            LIBRARY / "Logs" / "CrashReporter",
            LIBRARY / "DiagnosticReports",
        ],
        deep=True,
    ),
    Category(
        "saved_state",
        "Ẩn: Saved Application State",
        "Trạng thái app đã lưu",
        [LIBRARY / "Saved Application State"],
        deep=True,
    ),
    Category(
        "quicklook",
        "Ẩn: Quick Look thumbnails",
        "Thumbnail cache",
        [
            LIBRARY / "Caches" / "com.apple.QuickLook.thumbnailcache",
            LIBRARY / "Caches" / "CloudKit" / "com.apple.quicklook.ThumbnailsAgent",
        ],
        deep=True,
    ),
    Category(
        "chrome_cache",
        "Ẩn: Chrome Cache",
        "Cache / Code Cache / GPUCache Chrome",
        [
            LIBRARY / "Caches" / "Google" / "Chrome",
            LIBRARY / "Application Support" / "Google" / "Chrome" / "Default" / "Cache",
            LIBRARY / "Application Support" / "Google" / "Chrome" / "Default" / "Code Cache",
            LIBRARY / "Application Support" / "Google" / "Chrome" / "Default" / "GPUCache",
            LIBRARY / "Application Support" / "Google" / "Chrome" / "ShaderCache",
            LIBRARY / "Application Support" / "Google" / "Chrome" / "GrShaderCache",
        ],
        deep=True,
    ),
    Category(
        "edge_cache",
        "Ẩn: Edge Cache",
        "Cache Microsoft Edge",
        [
            LIBRARY / "Caches" / "com.microsoft.edgemac",
            LIBRARY / "Application Support" / "Microsoft Edge" / "Default" / "Cache",
            LIBRARY / "Application Support" / "Microsoft Edge" / "Default" / "Code Cache",
            LIBRARY / "Application Support" / "Microsoft Edge" / "Default" / "GPUCache",
        ],
        deep=True,
    ),
    Category(
        "firefox_cache",
        "Ẩn: Firefox Cache",
        "Cache Firefox",
        [LIBRARY / "Caches" / "Firefox", LIBRARY / "Application Support" / "Firefox" / "Profiles"],
        skip_names={"crash reports"},
        deep=True,
        special="firefox_cache",
    ),
    Category(
        "cursor_cache",
        "Ẩn: Cursor / VS Code Cache",
        "CachedData, Cache, GPUCache, Code Cache",
        [
            LIBRARY / "Application Support" / "Cursor" / "Cache",
            LIBRARY / "Application Support" / "Cursor" / "CachedData",
            LIBRARY / "Application Support" / "Cursor" / "Code Cache",
            LIBRARY / "Application Support" / "Cursor" / "GPUCache",
            LIBRARY / "Application Support" / "Cursor" / "DawnCache",
            LIBRARY / "Application Support" / "Code" / "Cache",
            LIBRARY / "Application Support" / "Code" / "CachedData",
            LIBRARY / "Application Support" / "Code" / "Code Cache",
            LIBRARY / "Application Support" / "Code" / "GPUCache",
            LIBRARY / "Caches" / "com.todesktop.230313mzl4w4u92",
        ],
        deep=True,
    ),
    Category(
        "jetbrains_cache",
        "Ẩn: JetBrains Cache",
        "~/Library/Caches/JetBrains + logs",
        [LIBRARY / "Caches" / "JetBrains", LIBRARY / "Logs" / "JetBrains"],
        deep=True,
    ),
    Category(
        "spm_cocoapods",
        "Ẩn: SwiftPM / CocoaPods",
        "Package & Pods cache",
        [
            LIBRARY / "Caches" / "org.swift.swiftpm",
            LIBRARY / "Caches" / "CocoaPods",
            HOME / ".cocoapods" / "repos",
        ],
        deep=True,
    ),
    Category(
        "gradle_maven",
        "Ẩn: Gradle / Maven",
        "~/.gradle/caches + ~/.m2/repository",
        [HOME / ".gradle" / "caches", HOME / ".m2" / "repository"],
        deep=True,
        safe=False,
    ),
    Category(
        "pnpm_bun",
        "Ẩn: pnpm / bun Cache",
        "Store package ẩn",
        [
            HOME / "Library" / "pnpm" / "store",
            HOME / ".local" / "share" / "pnpm" / "store",
            HOME / ".bun" / "install" / "cache",
        ],
        deep=True,
    ),
    Category(
        "simulator",
        "Ẩn: CoreSimulator Caches",
        "Cache / device logs Simulator",
        [
            LIBRARY / "Developer" / "CoreSimulator" / "Caches",
            LIBRARY / "Logs" / "CoreSimulator",
            LIBRARY / "Developer" / "Xcode" / "DerivedData" / "ModuleCache.noindex",
        ],
        deep=True,
    ),
    Category(
        "ds_store",
        "Ẩn: .DS_Store",
        "File metadata Finder rải rác trong Home",
        [],
        deep=True,
        special="find_ds_store",
    ),
    Category(
        "appledouble",
        "Ẩn: file ._* (AppleDouble)",
        "Metadata ẩn kiểu ._* trong Home",
        [],
        deep=True,
        special="find_appledouble",
    ),
    Category(
        "incomplete_dl",
        "Ẩn: tải dở (.crdownload/.part)",
        "File download chưa hoàn tất",
        [],
        deep=True,
        special="find_incomplete",
    ),
    Category(
        "containers_caches",
        "Ẩn: Cache trong Containers",
        "*/Data/Library/Caches của app sandbox",
        [],
        deep=True,
        special="find_container_caches",
    ),
    Category(
        "appsupport_caches",
        "Ẩn: Cache trong Application Support",
        "Thư mục Cache/Code Cache/GPUCache chìm",
        [],
        deep=True,
        special="find_appsupport_caches",
    ),
    Category(
        "old_logs",
        "Ẩn: log .log lớn (>5MB)",
        "Log ẩn/rác trong ~/Library/Logs",
        [],
        deep=True,
        special="find_large_logs",
    ),
    Category(
        "dmg_installers",
        "Ẩn: DMG / PKG / ZIP cài đặt",
        "Installer còn sót trong Downloads/Desktop (giống Unused Disk Images)",
        [],
        deep=True,
        special="find_dmg_installers",
        safe=False,
    ),
    Category(
        "large_old_files",
        "Ẩn: file lớn & cũ (≥50MB)",
        "Giống Large & Old Files — không chọn sẵn, xem rồi quyết",
        [],
        deep=True,
        special="find_large_old_files",
        safe=False,
    ),
    Category(
        "spotify_cache",
        "Ẩn: Spotify Cache",
        "Cache + PersistentCache Spotify (hay phình rất lớn)",
        [
            LIBRARY / "Caches" / "com.spotify.client",
            LIBRARY / "Application Support" / "Spotify" / "PersistentCache",
            LIBRARY / "Application Support" / "Spotify" / "Storage",
        ],
        deep=True,
    ),
    Category(
        "chat_media_cache",
        "Ẩn: Telegram / Discord / Slack cache",
        "Media & cache chat (tải lại khi mở app)",
        [
            LIBRARY / "Caches" / "ru.keepcoder.Telegram",
            LIBRARY / "Group Containers" / "6N38VWS5BX.ru.keepcoder.Telegram",
            LIBRARY / "Application Support" / "discord" / "Cache",
            LIBRARY / "Application Support" / "discord" / "Code Cache",
            LIBRARY / "Application Support" / "discord" / "GPUCache",
            LIBRARY / "Caches" / "com.hnc.Discord",
            LIBRARY / "Application Support" / "Slack" / "Cache",
            LIBRARY / "Application Support" / "Slack" / "Code Cache",
            LIBRARY / "Application Support" / "Slack" / "GPUCache",
            LIBRARY / "Caches" / "com.tinyspeck.slackmacgap",
        ],
        deep=True,
    ),
    Category(
        "ai_models",
        "Ẩn: AI models (Ollama / HF / LM Studio)",
        "Trọng số model — lớn, cần xem lại trước khi xóa",
        [
            HOME / ".ollama" / "models",
            HOME / ".cache" / "huggingface",
            HOME / ".cache" / "torch",
            HOME / ".cache" / "whisper",
            HOME / ".lmstudio" / "models",
            LIBRARY / "Application Support" / "LM Studio" / "models",
            LIBRARY / "Application Support" / "Ollama",
        ],
        deep=True,
        safe=False,
        special="du_paths",
    ),
    Category(
        "maintenance",
        "Ẩn: Bảo trì hệ thống (DNS / periodic / purge)",
        "Giống Maintenance CleanMyMac — flush DNS, periodic, giải phóng RAM ẩn",
        [],
        deep=True,
        special="maintenance",
        safe=True,
    ),
    # —— Dữ liệu hệ thống (System Data) ——
    Category(
        "sys_library_caches",
        "Hệ thống: /Library/Caches",
        "Cache toàn máy (bỏ qua com.apple.* / SIP)",
        [Path("/Library/Caches")],
        system=True,
        skip_names={
            "ColorSync",
            "com.apple.iconservices.store",
            "com.apple.amsengagementd.classicdatavault",
            "com.apple.amsengagementd",
        },
    ),
    Category(
        "sys_library_logs",
        "Hệ thống: /Library/Logs",
        "Log hệ thống",
        [Path("/Library/Logs")],
        system=True,
    ),
    Category(
        "sys_var_log",
        "Hệ thống: /private/var/log",
        "Log Unix / ASL / diagnostic",
        [Path("/private/var/log")],
        system=True,
    ),
    Category(
        "sys_var_vm",
        "Hệ thống: sleepimage / swap",
        "/private/var/vm — có thể lớn; xóa cần quyền & sẽ tạo lại",
        [Path("/private/var/vm")],
        system=True,
        safe=False,
    ),
    Category(
        "sys_updates",
        "Hệ thống: bản cập nhật đã tải",
        "Gói SU/CLT/OTA/IPSW tự tải còn sót — nguồn System Data lớn",
        [
            Path("/Library/Updates"),
            Path("/System/Volumes/Update"),
            Path("/private/var/db/softwareupdate"),
            LIBRARY / "iTunes" / "iPhone Software Updates",
            LIBRARY / "iTunes" / "iPod Software Updates",
        ],
        system=True,
        special="software_update_junk",
    ),
    Category(
        "sys_var_folders",
        "Hệ thống: /var/folders (C & T)",
        "Cache/temp ẩn của mọi app — nguồn System Data rất lớn",
        [],
        system=True,
        special="find_var_folders",
    ),
    Category(
        "sys_tmp",
        "Hệ thống: /tmp + /private/tmp",
        "Thư mục tạm hệ thống",
        [Path("/tmp"), Path("/private/tmp")],
        system=True,
    ),
    Category(
        "sys_ios_backups",
        "Hệ thống: Backup iPhone/iPad",
        "~/Library/Application Support/MobileSync/Backup",
        [LIBRARY / "Application Support" / "MobileSync" / "Backup"],
        system=True,
        safe=False,
        special="du_paths",
    ),
    Category(
        "sys_snapshots",
        "Hệ thống: Local Time Machine snapshots",
        "Snapshot APFS local — hay phình System Data",
        [],
        system=True,
        special="local_snapshots",
    ),
    Category(
        "sys_simulator_devices",
        "Hệ thống: CoreSimulator Devices",
        "Dữ liệu máy ảo iOS Simulator",
        [LIBRARY / "Developer" / "CoreSimulator" / "Devices"],
        system=True,
        safe=False,
        special="du_paths",
    ),
    Category(
        "sys_doc_revisions",
        "Hệ thống: DocumentRevisions",
        "Phiên bản file tự động của macOS",
        [
            Path("/System/Volumes/Data/.DocumentRevisions-V100"),
            HOME / ".DocumentRevisions-V100",
        ],
        system=True,
        safe=False,
        special="du_paths",
    ),
    Category(
        "sys_users_shared",
        "Hệ thống: /Users/Shared",
        "Thư mục dùng chung + rác còn sót",
        [Path("/Users/Shared")],
        system=True,
    ),
    Category(
        "sys_fileprovider",
        "Hệ thống: File Provider / iCloud cache",
        "Cache nhà cung cấp file & CloudStorage",
        [
            LIBRARY / "Application Support" / "FileProvider",
            HOME / "Library" / "Caches" / "CloudKit",
            HOME / "Library" / "Caches" / "com.apple.bird",
        ],
        system=True,
    ),
    # —— Ứng dụng (bundle + dữ liệu Library; macOS hay gom vào mục Applications) ——
    Category(
        "apps_bundles",
        "Ứng dụng: file .app đã cài",
        "/Applications + ~/Applications (chỉ đo, không xóa app)",
        [],
        apps=True,
        special="list_app_bundles",
        safe=False,
        informational=True,
    ),
    Category(
        "apps_cursor_state",
        "Ứng dụng: Cursor state.vscdb (RẤT LỚN)",
        "DB trạng thái/chat Cursor — thường làm mục Ứng dụng phình",
        [
            LIBRARY / "Application Support" / "Cursor" / "User" / "globalStorage" / "state.vscdb",
            LIBRARY / "Application Support" / "Cursor" / "User" / "globalStorage" / "state.vscdb-wal",
            LIBRARY / "Application Support" / "Cursor" / "User" / "globalStorage" / "state.vscdb-shm",
        ],
        apps=True,
        special="du_paths",
        safe=False,
    ),
    Category(
        "apps_cursor_safe",
        "Ứng dụng: Cursor cache an toàn",
        "logs, snapshots, Partitions (browser), Cache/GPUCache",
        [
            LIBRARY / "Application Support" / "Cursor" / "logs",
            LIBRARY / "Application Support" / "Cursor" / "snapshots",
            LIBRARY / "Application Support" / "Cursor" / "Partitions",
            LIBRARY / "Application Support" / "Cursor" / "Cache",
            LIBRARY / "Application Support" / "Cursor" / "CachedData",
            LIBRARY / "Application Support" / "Cursor" / "Code Cache",
            LIBRARY / "Application Support" / "Cursor" / "GPUCache",
            LIBRARY / "Application Support" / "Cursor" / "DawnCache",
            LIBRARY / "Application Support" / "Cursor" / "browser-screenshots",
        ],
        apps=True,
        special="du_paths",
    ),
    Category(
        "apps_cursor_agent",
        "Ứng dụng: Cursor agent-worker cache",
        "globalStorage/anysphere.cursor-agent-worker",
        [
            LIBRARY
            / "Application Support"
            / "Cursor"
            / "User"
            / "globalStorage"
            / "anysphere.cursor-agent-worker",
        ],
        apps=True,
        special="du_paths",
    ),
    Category(
        "apps_chrome_data",
        "Ứng dụng: Google Chrome dữ liệu",
        "Application Support/Google/Chrome (cache profile lớn)",
        [
            LIBRARY / "Application Support" / "Google" / "Chrome" / "Default" / "Service Worker",
            LIBRARY / "Application Support" / "Google" / "Chrome" / "Default" / "Cache",
            LIBRARY / "Application Support" / "Google" / "Chrome" / "Default" / "Code Cache",
            LIBRARY / "Application Support" / "Google" / "Chrome" / "Default" / "GPUCache",
            LIBRARY / "Application Support" / "Google" / "Chrome" / "ShaderCache",
            LIBRARY / "Application Support" / "Google" / "Chrome" / "GrShaderCache",
            LIBRARY / "Application Support" / "Google" / "Chrome" / "Default" / "File System",
            LIBRARY / "Caches" / "Google" / "Chrome",
        ],
        apps=True,
        special="du_paths",
    ),
    Category(
        "apps_vscode_data",
        "Ứng dụng: VS Code cache / logs",
        "CachedData, Cache, logs, GPUCache",
        [
            LIBRARY / "Application Support" / "Code" / "Cache",
            LIBRARY / "Application Support" / "Code" / "CachedData",
            LIBRARY / "Application Support" / "Code" / "Code Cache",
            LIBRARY / "Application Support" / "Code" / "GPUCache",
            LIBRARY / "Application Support" / "Code" / "logs",
            LIBRARY / "Application Support" / "Code" / "CachedExtensionVSIXs",
        ],
        apps=True,
        special="du_paths",
    ),
    Category(
        "apps_claude_data",
        "Ứng dụng: Claude cache / logs",
        "Application Support/Claude phần cache",
        [
            LIBRARY / "Application Support" / "Claude" / "Cache",
            LIBRARY / "Application Support" / "Claude" / "Code Cache",
            LIBRARY / "Application Support" / "Claude" / "GPUCache",
            LIBRARY / "Application Support" / "Claude" / "logs",
            LIBRARY / "Application Support" / "Claude" / "Crashpad",
        ],
        apps=True,
        special="du_paths",
    ),
    Category(
        "apps_support_top",
        "Ứng dụng: toàn bộ Application Support theo app",
        "Đo dung lượng từng thư mục (không xóa cả thư mục)",
        [],
        apps=True,
        special="list_appsupport_top",
        safe=False,
        informational=True,
    ),
    Category(
        "apps_orphans",
        "Ứng dụng: leftover app đã gỡ",
        "Application Support không còn .app tương ứng",
        [],
        apps=True,
        special="find_app_orphans",
    ),
]


def _chromium_cache_paths(user_data: Path) -> List[Path]:
    """Cache thư mục của mọi profile Chromium (Default, Profile 1, …)."""
    names = ("Cache", "Code Cache", "GPUCache", "DawnCache", "DawnGraphiteCache", "DawnWebGPUCache")
    out = [user_data / "*" / n for n in names]
    out += [user_data / "ShaderCache", user_data / "GrShaderCache", user_data / "GraphiteDawnCache"]
    return out


def _electron_cache_paths(root: Path) -> List[Path]:
    return [root / n for n in ("Cache", "Code Cache", "GPUCache", "DawnCache", "CachedData", "logs", "Crashpad")]


WINDOWS_CATEGORIES: List[Category] = [
    # —— Quét thường ——
    Category(
        "win_temp",
        "File tạm",
        "%TEMP% của người dùng",
        [LOCALAPPDATA / "Temp"],
    ),
    Category(
        "win_recycle",
        "Thùng rác",
        "Recycle Bin mọi ổ đĩa",
        [],
        special="recycle_bin",
    ),
    Category(
        "win_thumbcache",
        "Thumbnail / icon cache",
        "thumbcache_*.db, iconcache_*.db (Explorer tạo lại)",
        [],
        special="find_win_thumbcache",
    ),
    Category(
        "win_inetcache",
        "Cache Internet (WinINet)",
        "INetCache + WebCache cũ",
        [LOCALAPPDATA / "Microsoft" / "Windows" / "INetCache"],
    ),
    Category(
        "win_crash_user",
        "Crash dump / báo lỗi",
        "CrashDumps + WER của người dùng",
        [
            LOCALAPPDATA / "CrashDumps",
            LOCALAPPDATA / "Microsoft" / "Windows" / "WER" / "ReportArchive",
            LOCALAPPDATA / "Microsoft" / "Windows" / "WER" / "ReportQueue",
        ],
    ),
    Category(
        "win_chrome",
        "Chrome Cache",
        "Cache / Code Cache / GPUCache mọi profile",
        _chromium_cache_paths(LOCALAPPDATA / "Google" / "Chrome" / "User Data"),
        special="find_glob",
    ),
    Category(
        "win_edge",
        "Edge Cache",
        "Cache Microsoft Edge mọi profile",
        _chromium_cache_paths(LOCALAPPDATA / "Microsoft" / "Edge" / "User Data"),
        special="find_glob",
    ),
    Category(
        "win_brave",
        "Brave / Opera / Cốc Cốc Cache",
        "Cache trình duyệt Chromium khác",
        _chromium_cache_paths(LOCALAPPDATA / "BraveSoftware" / "Brave-Browser" / "User Data")
        + _chromium_cache_paths(LOCALAPPDATA / "CocCoc" / "Browser" / "User Data")
        + [APPDATA / "Opera Software" / "Opera Stable" / "Cache", LOCALAPPDATA / "Opera Software" / "Opera Stable" / "Cache"],
        special="find_glob",
    ),
    Category(
        "win_firefox",
        "Firefox Cache",
        "cache2 / startupCache mọi profile",
        [
            LOCALAPPDATA / "Mozilla" / "Firefox" / "Profiles" / "*" / "cache2",
            LOCALAPPDATA / "Mozilla" / "Firefox" / "Profiles" / "*" / "startupCache",
            LOCALAPPDATA / "Mozilla" / "Firefox" / "Profiles" / "*" / "thumbnails",
        ],
        special="find_glob",
    ),
    Category(
        "win_shader",
        "Shader cache GPU",
        "DirectX / NVIDIA / AMD / Intel shader cache",
        [
            LOCALAPPDATA / "D3DSCache",
            LOCALAPPDATA / "NVIDIA" / "DXCache",
            LOCALAPPDATA / "NVIDIA" / "GLCache",
            LOCALAPPDATA / "NVIDIA Corporation" / "NV_Cache",
            LOCALAPPDATA / "AMD" / "DxCache",
            LOCALAPPDATA / "AMD" / "DxcCache",
            LOCALAPPDATA / "AMD" / "GLCache",
            LOCALAPPDATA / "Intel" / "ShaderCache",
        ],
    ),
    Category(
        "win_npm",
        "npm / pnpm / Yarn Cache",
        "Cache package Node",
        [
            LOCALAPPDATA / "npm-cache",
            APPDATA / "npm-cache",
            LOCALAPPDATA / "pnpm" / "store",
            LOCALAPPDATA / "pnpm-cache",
            LOCALAPPDATA / "Yarn" / "Cache",
            HOME / ".bun" / "install" / "cache",
        ],
    ),
    Category(
        "win_pip",
        "pip / uv Cache",
        "Cache package Python",
        [LOCALAPPDATA / "pip" / "Cache", LOCALAPPDATA / "uv" / "cache"],
    ),
    Category(
        "win_cargo_go",
        "Cargo / Go Cache",
        "~/.cargo registry + Go build cache",
        [
            HOME / ".cargo" / "registry" / "cache",
            HOME / ".cargo" / "git" / "db",
            LOCALAPPDATA / "go-build",
        ],
    ),
    Category(
        "win_docker",
        "Docker Cache",
        "docker system prune -af (không xóa volume)",
        [LOCALAPPDATA / "Docker"],
        safe=False,
        special="docker",
    ),
    # —— Quét sâu ——
    Category(
        "win_chat_cache",
        "Ẩn: Discord / Slack / Teams / Zalo cache",
        "Media & cache chat (tải lại khi mở app)",
        _electron_cache_paths(APPDATA / "discord")
        + _electron_cache_paths(APPDATA / "Slack")
        + _electron_cache_paths(APPDATA / "Microsoft" / "Teams")
        + _electron_cache_paths(APPDATA / "ZaloPC")
        + [
            LOCALAPPDATA / "Packages" / "MSTeams_8wekyb3d8bbwe" / "LocalCache" / "Microsoft" / "MSTeams" / "EBWebView" / "Default" / "Cache",
            APPDATA / "Telegram Desktop" / "tdata" / "user_data",
        ],
        deep=True,
    ),
    Category(
        "win_spotify",
        "Ẩn: Spotify Cache",
        "Data + Storage Spotify (hay phình rất lớn)",
        [
            LOCALAPPDATA / "Spotify" / "Data",
            LOCALAPPDATA / "Spotify" / "Storage",
            LOCALAPPDATA / "Packages" / "SpotifyAB.SpotifyMusic_zpdnekdrzrea0" / "LocalCache" / "Spotify" / "Data",
        ],
        deep=True,
    ),
    Category(
        "win_ide_cache",
        "Ẩn: VS Code / Cursor Cache",
        "CachedData, Cache, GPUCache, logs",
        _electron_cache_paths(APPDATA / "Code")
        + _electron_cache_paths(APPDATA / "Cursor")
        + [APPDATA / "Code" / "CachedExtensionVSIXs", LOCALAPPDATA / "JetBrains" / "*" / "caches"],
        deep=True,
        special="find_glob",
    ),
    Category(
        "win_gradle_nuget",
        "Ẩn: Gradle / Maven / NuGet",
        "~/.gradle/caches, ~/.m2, ~/.nuget/packages",
        [
            HOME / ".gradle" / "caches",
            HOME / ".m2" / "repository",
            HOME / ".nuget" / "packages",
            LOCALAPPDATA / "NuGet" / "v3-cache",
        ],
        deep=True,
        safe=False,
    ),
    Category(
        "win_installers",
        "Ẩn: file cài đặt EXE / MSI / ISO",
        "Installer còn sót trong Downloads / Desktop",
        [],
        deep=True,
        special="find_win_installers",
        safe=False,
    ),
    Category(
        "large_old_files",
        "Ẩn: file lớn & cũ (≥50MB)",
        "Không chọn sẵn — xem rồi quyết",
        [],
        deep=True,
        special="find_large_old_files",
        safe=False,
    ),
    Category(
        "incomplete_dl",
        "Ẩn: tải dở (.crdownload/.part)",
        "File download chưa hoàn tất",
        [],
        deep=True,
        special="find_incomplete",
    ),
    Category(
        "ai_models",
        "Ẩn: AI models (Ollama / HF / LM Studio)",
        "Trọng số model — lớn, cần xem lại trước khi xóa",
        [
            HOME / ".ollama" / "models",
            HOME / ".cache" / "huggingface",
            HOME / ".cache" / "torch",
            HOME / ".cache" / "whisper",
            HOME / ".lmstudio" / "models",
        ],
        deep=True,
        safe=False,
        special="du_paths",
    ),
    Category(
        "maintenance",
        "Ẩn: Bảo trì (flush DNS)",
        "ipconfig /flushdns — làm mới phân giải tên miền",
        [],
        deep=True,
        special="maintenance",
    ),
    # —— Hệ thống (cần quyền Quản trị / UAC) ——
    Category(
        "win_update_cache",
        "Hệ thống: bản cập nhật Windows đã tải",
        "SoftwareDistribution\\Download + Delivery Optimization + iTunes IPSW",
        [],
        system=True,
        special="find_win_update",
    ),
    Category(
        "win_system_temp",
        "Hệ thống: Windows\\Temp",
        "Thư mục tạm toàn máy",
        [WINDIR / "Temp"],
        system=True,
    ),
    Category(
        "win_system_logs",
        "Hệ thống: log CBS / DISM / Setup",
        "Log cài đặt & bảo trì Windows",
        [
            WINDIR / "Logs" / "CBS",
            WINDIR / "Logs" / "DISM",
            WINDIR / "Logs" / "MoSetup",
            WINDIR / "Logs" / "WindowsUpdate",
            WINDIR / "Panther",
        ],
        system=True,
        special="du_paths",
    ),
    Category(
        "win_system_wer",
        "Hệ thống: báo lỗi & memory dump",
        "WER toàn máy, Minidump, MEMORY.DMP, LiveKernelReports",
        [
            PROGRAMDATA / "Microsoft" / "Windows" / "WER" / "ReportArchive",
            PROGRAMDATA / "Microsoft" / "Windows" / "WER" / "ReportQueue",
            WINDIR / "Minidump",
            WINDIR / "MEMORY.DMP",
            WINDIR / "LiveKernelReports",
        ],
        system=True,
        special="du_paths",
    ),
    Category(
        "win_prefetch",
        "Hệ thống: Prefetch",
        "Windows tạo lại — lần khởi động sau hơi chậm",
        [WINDIR / "Prefetch"],
        system=True,
        safe=False,
    ),
    Category(
        "win_patch_cache",
        "Hệ thống: Installer $PatchCache$",
        "Bản sao bản vá MSI cũ",
        [WINDIR / "Installer" / "$PatchCache$"],
        system=True,
        safe=False,
        special="du_paths",
    ),
    Category(
        "win_old",
        "Hệ thống: Windows.old / bản nâng cấp cũ",
        "Mất khả năng quay về bản Windows trước",
        [
            SYSTEM_DRIVE / "Windows.old",
            SYSTEM_DRIVE / "$Windows.~BT",
            SYSTEM_DRIVE / "$Windows.~WS",
            SYSTEM_DRIVE / "$WINDOWS.~Q",
            SYSTEM_DRIVE / "ESD",
        ],
        system=True,
        safe=False,
        special="du_paths",
    ),
    Category(
        "win_dism",
        "Hệ thống: dọn WinSxS (DISM)",
        "StartComponentCleanup — gỡ bản thành phần cũ, mất 5–15 phút",
        [],
        system=True,
        safe=False,
        special="win_dism",
    ),
    Category(
        "win_ios_backups",
        "Hệ thống: Backup iPhone/iPad",
        "Apple MobileSync\\Backup — không khôi phục được",
        [
            APPDATA / "Apple Computer" / "MobileSync" / "Backup",
            HOME / "Apple" / "MobileSync" / "Backup",
        ],
        system=True,
        safe=False,
        special="du_paths",
    ),
    # —— Ứng dụng ——
    Category(
        "apps_win_bundles",
        "Ứng dụng: thư mục Program Files",
        "Chỉ đo dung lượng, không xóa app",
        [],
        apps=True,
        special="list_win_programs",
        safe=False,
        informational=True,
    ),
    Category(
        "apps_win_cursor",
        "Ứng dụng: Cursor cache an toàn",
        "logs, Cache, CachedData, GPUCache, Partitions",
        _electron_cache_paths(APPDATA / "Cursor") + [APPDATA / "Cursor" / "Partitions"],
        apps=True,
        special="du_paths",
    ),
    Category(
        "apps_win_cursor_state",
        "Ứng dụng: Cursor state.vscdb (RẤT LỚN)",
        "DB trạng thái/chat Cursor",
        [
            APPDATA / "Cursor" / "User" / "globalStorage" / "state.vscdb",
            APPDATA / "Cursor" / "User" / "globalStorage" / "state.vscdb-wal",
        ],
        apps=True,
        special="du_paths",
        safe=False,
    ),
    Category(
        "apps_win_chrome",
        "Ứng dụng: Chrome Service Worker / File System",
        "Dữ liệu web lớn trong profile Chrome",
        [
            LOCALAPPDATA / "Google" / "Chrome" / "User Data" / "*" / "Service Worker" / "CacheStorage",
            LOCALAPPDATA / "Google" / "Chrome" / "User Data" / "*" / "File System",
        ],
        apps=True,
        special="find_glob",
    ),
    Category(
        "apps_win_vscode",
        "Ứng dụng: VS Code cache / logs",
        "CachedData, Cache, logs, GPUCache",
        _electron_cache_paths(APPDATA / "Code") + [APPDATA / "Code" / "CachedExtensionVSIXs"],
        apps=True,
        special="du_paths",
    ),
    Category(
        "apps_win_claude",
        "Ứng dụng: Claude cache / logs",
        "AppData\\Roaming\\Claude phần cache",
        _electron_cache_paths(APPDATA / "Claude"),
        apps=True,
        special="du_paths",
    ),
]

if IS_WINDOWS:
    CATEGORIES = WINDOWS_CATEGORIES


STATE_LOCK = threading.Lock()
STATE: Dict[str, object] = {
    "status": "Sẵn sàng quét file rác, cache ẩn và dữ liệu hệ thống",
    "busy": False,
    "results": {},
    "last_freed": 0,
    "error": None,
    "deep_mode": False,
    "scan_mode": "quick",
    "found_paths": {},  # key -> [path str]
    "failed_paths": [],  # paths that failed last clean
    "version": APP_VERSION,
    "perf": None,  # kết quả đo CPU gần nhất
    "apps": [],  # danh sách ứng dụng cho trình gỡ cài đặt
    "apps_scanned": False,
    "apps_rev": 0,
    "update": {
        "checked": False,
        "available": False,
        "latest": None,
        "notes": "",
        "feed": None,
        "error": None,
        "updating": False,
    },
}

# Thông số tham chiếu công bố / trung bình công khai (Geekbench 6) theo chip.
# micro_expect: điểm CleanMac khi máy khỏe — hiệu chỉnh trên M1 (~16.5k) rồi tỉ lệ theo GB6 multi.
_M1_MICRO = 16500
_M1_GB6 = 8320.0


def _micro_from_gb6(gb6_multi: int) -> int:
    return int(round(_M1_MICRO * (gb6_multi / _M1_GB6)))


CHIP_SPECS: Dict[str, Dict[str, object]] = {
    "Apple M1": {
        "max_ghz": 3.2,
        "cores_label": "8 nhân (4P + 4E)",
        "gb6_single": 2380,
        "gb6_multi": 8320,
        "micro_expect": _M1_MICRO,
        "vendor_note": "Apple: CPU tối đa ~3.2 GHz, tối đa 3,5× so với thế hệ Intel trước",
    },
    "Apple M1 Pro": {
        "max_ghz": 3.2,
        "cores_label": "8–10 nhân",
        "gb6_single": 2370,
        "gb6_multi": 12200,
        "micro_expect": _micro_from_gb6(12200),
        "vendor_note": "Apple: CPU Pro lên tới ~3.2 GHz, băng thông bộ nhớ cao hơn M1",
    },
    "Apple M1 Max": {
        "max_ghz": 3.2,
        "cores_label": "10 nhân",
        "gb6_single": 2390,
        "gb6_multi": 12600,
        "micro_expect": _micro_from_gb6(12600),
        "vendor_note": "Apple: biến thể Max của M1, GPU/Neural mạnh hơn",
    },
    "Apple M2": {
        "max_ghz": 3.49,
        "cores_label": "8 nhân (4P + 4E)",
        "gb6_single": 2580,
        "gb6_multi": 9650,
        "micro_expect": _micro_from_gb6(9650),
        "vendor_note": "Apple: CPU nhanh hơn M1 ~18%, tối đa ~3.49 GHz",
    },
    "Apple M2 Pro": {
        "max_ghz": 3.49,
        "cores_label": "10–12 nhân",
        "gb6_single": 2650,
        "gb6_multi": 14200,
        "micro_expect": _micro_from_gb6(14200),
        "vendor_note": "Apple: M2 Pro — nhiều nhân hiệu năng hơn M2",
    },
    "Apple M2 Max": {
        "max_ghz": 3.49,
        "cores_label": "12 nhân",
        "gb6_single": 2680,
        "gb6_multi": 14600,
        "micro_expect": _micro_from_gb6(14600),
        "vendor_note": "Apple: M2 Max — GPU/Neural mở rộng",
    },
    "Apple M3": {
        "max_ghz": 4.05,
        "cores_label": "8 nhân (4P + 4E)",
        "gb6_single": 3030,
        "gb6_multi": 11600,
        "micro_expect": _micro_from_gb6(11600),
        "vendor_note": "Apple: tiến trình 3nm, CPU nhanh hơn M2 rõ rệt",
    },
    "Apple M3 Pro": {
        "max_ghz": 4.05,
        "cores_label": "11–12 nhân",
        "gb6_single": 3100,
        "gb6_multi": 15200,
        "micro_expect": _micro_from_gb6(15200),
        "vendor_note": "Apple: M3 Pro",
    },
    "Apple M3 Max": {
        "max_ghz": 4.05,
        "cores_label": "14–16 nhân",
        "gb6_single": 3120,
        "gb6_multi": 20800,
        "micro_expect": _micro_from_gb6(20800),
        "vendor_note": "Apple: M3 Max",
    },
    "Apple M4": {
        "max_ghz": 4.4,
        "cores_label": "9–10 nhân",
        "gb6_single": 3700,
        "gb6_multi": 14500,
        "micro_expect": _micro_from_gb6(14500),
        "vendor_note": "Apple: M4 — Neural Engine mạnh, xung cao hơn",
    },
    "Apple M4 Pro": {
        "max_ghz": 4.5,
        "cores_label": "12–14 nhân",
        "gb6_single": 3900,
        "gb6_multi": 22500,
        "micro_expect": _micro_from_gb6(22500),
        "vendor_note": "Apple: M4 Pro",
    },
    "Apple M4 Max": {
        "max_ghz": 4.5,
        "cores_label": "14–16 nhân",
        "gb6_single": 4000,
        "gb6_multi": 26500,
        "micro_expect": _micro_from_gb6(26500),
        "vendor_note": "Apple: M4 Max",
    },
}

ProgressCb = Callable[[str], None]


def _parse_version(v: str) -> Tuple[int, ...]:
    parts = re.findall(r"\d+", v or "0")
    nums = tuple(int(p) for p in parts[:4]) or (0,)
    return nums


def version_newer(remote: str, current: str = APP_VERSION) -> bool:
    return _parse_version(remote) > _parse_version(current)


def ensure_app_support() -> None:
    try:
        APP_SUPPORT.mkdir(parents=True, exist_ok=True)
    except OSError:
        pass


def resource_script_path() -> Path:
    """Path of the running CleanMac.py (inside .app Resources when packaged)."""
    if IS_FROZEN:
        # CleanMac.exe (PyInstaller) nạp bản cập nhật từ đây lúc khởi động
        return APP_SUPPORT / "CleanMac.py"
    return Path(__file__).resolve()


def enclosing_app_bundle() -> Optional[Path]:
    p = resource_script_path()
    for parent in p.parents:
        if parent.name.endswith(".app"):
            return parent
    return None


def load_channel() -> Dict[str, object]:
    ensure_app_support()
    if CHANNEL_FILE.exists():
        try:
            data = json.loads(CHANNEL_FILE.read_text(encoding="utf-8"))
            if isinstance(data, dict):
                return data
        except (OSError, json.JSONDecodeError):
            pass
    # Default: theo dõi feed local sau khi publish-update
    feeds = [str(p) for p in DEFAULT_LOCAL_FEEDS]
    return {"feeds": feeds, "auto_check": True}


def save_channel(data: Dict[str, object]) -> None:
    ensure_app_support()
    try:
        CHANNEL_FILE.write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")
    except OSError:
        pass


def _read_bytes_from_uri(uri: str, timeout: int = 30) -> bytes:
    from urllib.parse import unquote

    if uri.startswith("file://"):
        path = Path(unquote(urlparse(uri).path))
        return path.read_bytes()
    if uri.startswith("/") or uri.startswith("~") or os.path.isabs(uri):
        return Path(uri).expanduser().read_bytes()
    # http(s)
    req = urllib.request.Request(uri, headers={"User-Agent": f"CleanMac/{APP_VERSION}"})
    with urllib.request.urlopen(req, timeout=timeout) as resp:  # noqa: S310
        return resp.read()


def _resolve_feed_candidates() -> List[str]:
    channel = load_channel()
    feeds: List[str] = []
    raw = channel.get("feeds") or channel.get("feed")
    if isinstance(raw, str):
        feeds.append(raw)
    elif isinstance(raw, list):
        feeds.extend(str(x) for x in raw)
    for p in DEFAULT_LOCAL_FEEDS:
        feeds.append(str(p))
    # de-dupe preserve order
    seen: Set[str] = set()
    out: List[str] = []
    for f in feeds:
        if f in seen:
            continue
        seen.add(f)
        out.append(f)
    return out


def fetch_latest_manifest() -> Tuple[Optional[dict], Optional[str], Optional[str]]:
    """Return (manifest, feed_used, error)."""
    last_err = None
    for feed in _resolve_feed_candidates():
        try:
            if feed.startswith("http://") or feed.startswith("https://") or feed.startswith("file://"):
                raw = _read_bytes_from_uri(feed)
            else:
                path = Path(feed).expanduser()
                if not path.exists():
                    continue
                raw = path.read_bytes()
            data = json.loads(raw.decode("utf-8"))
            if not isinstance(data, dict) or "version" not in data:
                last_err = f"Manifest không hợp lệ: {feed}"
                continue
            # Normalize package URL relative to feed
            pkg = data.get("package") or data.get("url") or "CleanMac.py"
            if not str(pkg).startswith(("http://", "https://", "file://", "/")):
                feed_path = Path(feed).expanduser()
                if feed.startswith("http"):
                    base = feed.rsplit("/", 1)[0] + "/"
                    data["package_url"] = base + str(pkg)
                elif feed_path.exists():
                    data["package_url"] = str((feed_path.parent / str(pkg)).resolve())
                else:
                    data["package_url"] = str(pkg)
            else:
                data["package_url"] = str(pkg)
            return data, feed, None
        except Exception as exc:  # noqa: BLE001
            last_err = str(exc)
            continue
    return None, None, last_err or "Không tìm thấy nguồn cập nhật"


def check_for_updates() -> Dict[str, object]:
    manifest, feed, err = fetch_latest_manifest()
    info: Dict[str, object] = {
        "checked": True,
        "available": False,
        "latest": None,
        "notes": "",
        "feed": feed,
        "error": err,
        "updating": False,
        "current": APP_VERSION,
    }
    if not manifest:
        with STATE_LOCK:
            STATE["update"] = info
        return info

    latest = str(manifest.get("version") or "")
    info["latest"] = latest
    info["notes"] = str(manifest.get("notes") or "")
    info["package_url"] = manifest.get("package_url")
    info["sha256"] = manifest.get("sha256")
    info["available"] = bool(latest and version_newer(latest, APP_VERSION))
    info["error"] = None if info["available"] or latest == APP_VERSION else info.get("error")
    if latest == APP_VERSION:
        info["error"] = None
        info["notes"] = info["notes"] or "Bạn đang dùng bản mới nhất."
    with STATE_LOCK:
        STATE["update"] = info
        STATE["version"] = APP_VERSION
    return info


def apply_update() -> Dict[str, object]:
    """Download/replace CleanMac.py then relaunch .app if possible."""
    with STATE_LOCK:
        STATE["update"] = dict(STATE.get("update") or {})  # type: ignore[arg-type]
        upd = dict(STATE["update"])  # type: ignore[assignment]
        upd["updating"] = True
        STATE["update"] = upd
        STATE["status"] = "Đang tải bản cập nhật..."

    info = check_for_updates()
    if not info.get("available"):
        with STATE_LOCK:
            upd = dict(STATE.get("update") or {})  # type: ignore[arg-type]
            upd["updating"] = False
            upd["error"] = upd.get("error") or "Không có bản cập nhật mới."
            STATE["update"] = upd
            STATE["status"] = "Không có bản mới"
        return info

    package_url = str(info.get("package_url") or "")
    expect_hash = info.get("sha256")
    try:
        with STATE_LOCK:
            STATE["status"] = "Đang tải CleanMac.py mới..."
        blob = _read_bytes_from_uri(package_url, timeout=120)
        digest = hashlib.sha256(blob).hexdigest()
        if expect_hash and str(expect_hash).lower() != digest.lower():
            raise RuntimeError("Checksum SHA256 không khớp — hủy cập nhật.")

        target = resource_script_path()
        target.parent.mkdir(parents=True, exist_ok=True)
        if target.exists():
            backup = target.with_suffix(".py.bak")
            backup.write_bytes(target.read_bytes())
        tmp = target.with_suffix(".py.new")
        tmp.write_bytes(blob)
        tmp.replace(target)

        # Sync into /Applications copy if we updated a different bundle
        apps_res = Path("/Applications/CleanMac.app/Contents/Resources/CleanMac.py")
        if not IS_WINDOWS and apps_res.exists() and apps_res.resolve() != target.resolve():
            try:
                apps_res.write_bytes(blob)
            except OSError:
                pass

        # Bump Info.plist short version if inside app bundle
        app = enclosing_app_bundle()
        if app:
            plist = app / "Contents" / "Info.plist"
            if plist.exists():
                try:
                    text = plist.read_text(encoding="utf-8")
                    latest = str(info.get("latest"))
                    text = re.sub(
                        r"(<key>CFBundleShortVersionString</key>\s*<string>)[^<]+",
                        r"\g<1>" + latest,
                        text,
                    )
                    text = re.sub(
                        r"(<key>CFBundleVersion</key>\s*<string>)[^<]+",
                        r"\g<1>" + latest,
                        text,
                    )
                    plist.write_text(text, encoding="utf-8")
                except OSError:
                    pass

        with STATE_LOCK:
            upd = dict(STATE.get("update") or {})  # type: ignore[arg-type]
            upd["updating"] = False
            upd["available"] = False
            upd["error"] = None
            STATE["update"] = upd
            STATE["status"] = f"Đã cập nhật lên {info.get('latest')} — đang khởi động lại..."

        # Relaunch
        def _relaunch() -> None:
            import time as _t

            _t.sleep(0.8)
            if IS_WINDOWS:
                flags = getattr(subprocess, "CREATE_NEW_CONSOLE", 0)
                cmd = [sys.executable] if IS_FROZEN else [sys.executable, str(target)]
                subprocess.Popen(cmd, creationflags=flags, close_fds=True)
                os._exit(0)
            bundle = enclosing_app_bundle() or Path("/Applications/CleanMac.app")
            if bundle.exists():
                subprocess.Popen(["open", "-n", str(bundle)], close_fds=True)
            else:
                subprocess.Popen(["/usr/bin/python3", str(target)], close_fds=True)
            os._exit(0)

        threading.Thread(target=_relaunch, daemon=True).start()
        info["applied"] = True
        info["updating"] = False
        return info
    except Exception as exc:  # noqa: BLE001
        with STATE_LOCK:
            upd = dict(STATE.get("update") or {})  # type: ignore[arg-type]
            upd["updating"] = False
            upd["error"] = str(exc)
            STATE["update"] = upd
            STATE["status"] = "Cập nhật thất bại"
            STATE["error"] = str(exc)
        info["error"] = str(exc)
        info["updating"] = False
        return info


def auto_update_worker() -> None:
    """Background: check feed; if newer + auto_apply, install."""
    try:
        channel = load_channel()
        if channel.get("auto_check", True) is False:
            return
        info = check_for_updates()
        if info.get("available") and channel.get("auto_apply", True):
            # Auto-apply quietly when a published feed is newer
            apply_update()
    except Exception:
        pass


def format_bytes(n: int) -> str:
    size = float(max(int(n), 0))
    for unit in ("B", "KB", "MB", "GB", "TB"):
        if size < 1024 or unit == "TB":
            return f"{int(size)} {unit}" if unit == "B" else f"{size:.1f} {unit}"
        size /= 1024
    return f"{n} B"


def disk_snapshot(path: str = "/") -> Dict[str, object]:
    if IS_WINDOWS and path == "/":
        path = str(SYSTEM_DRIVE)
    usage = shutil.disk_usage(path)
    pct = int((usage.used / usage.total) * 100) if usage.total else 0
    return {
        "total": usage.total,
        "used": usage.used,
        "free": usage.free,
        "percent": pct,
        "total_h": format_bytes(usage.total),
        "used_h": format_bytes(usage.used),
        "free_h": format_bytes(usage.free),
    }


def _sysctl_str(name: str) -> str:
    try:
        out = subprocess.run(
            ["sysctl", "-n", name],
            capture_output=True,
            text=True,
            timeout=5,
        )
        return (out.stdout or "").strip()
    except (subprocess.SubprocessError, OSError):
        return ""


def _sysctl_int(name: str) -> int:
    raw = _sysctl_str(name)
    try:
        return int(raw)
    except ValueError:
        return 0


def _detect_chip_info_windows() -> Dict[str, object]:
    import ctypes
    import platform

    brand = platform.processor() or "Unknown CPU"
    try:
        import winreg  # type: ignore[import-not-found]

        with winreg.OpenKey(
            winreg.HKEY_LOCAL_MACHINE, r"HARDWARE\DESCRIPTION\System\CentralProcessor\0"
        ) as key:
            brand = str(winreg.QueryValueEx(key, "ProcessorNameString")[0]).strip() or brand
    except OSError:
        pass

    class _MemStatus(ctypes.Structure):
        _fields_ = [
            ("dwLength", ctypes.c_ulong),
            ("dwMemoryLoad", ctypes.c_ulong),
            ("ullTotalPhys", ctypes.c_ulonglong),
            ("ullAvailPhys", ctypes.c_ulonglong),
            ("ullTotalPageFile", ctypes.c_ulonglong),
            ("ullAvailPageFile", ctypes.c_ulonglong),
            ("ullTotalVirtual", ctypes.c_ulonglong),
            ("ullAvailVirtual", ctypes.c_ulonglong),
            ("ullAvailExtendedVirtual", ctypes.c_ulonglong),
        ]

    mem = 0
    try:
        stat = _MemStatus()
        stat.dwLength = ctypes.sizeof(_MemStatus)
        if ctypes.windll.kernel32.GlobalMemoryStatusEx(ctypes.byref(stat)):  # type: ignore[attr-defined]
            mem = int(stat.ullTotalPhys)
    except Exception:  # noqa: BLE001
        pass

    logical = os.cpu_count() or 1
    model = platform.node() or "Windows PC"
    return {
        "chip": brand,
        "brand": brand,
        "model": f"{model} · Windows {platform.release()}",
        "memory_bytes": mem,
        "memory_h": format_bytes(mem) if mem else "—",
        "logical_cpus": logical,
        "physical_cpus": logical,
        "p_cores": 0,
        "e_cores": 0,
        "cores_label": f"{logical} luồng",
    }


def detect_chip_info() -> Dict[str, object]:
    if IS_WINDOWS:
        return _detect_chip_info_windows()
    brand = _sysctl_str("machdep.cpu.brand_string") or "Unknown CPU"
    model = _sysctl_str("hw.model")
    mem = _sysctl_int("hw.memsize")
    logical = _sysctl_int("hw.logicalcpu") or (os.cpu_count() or 1)
    physical = _sysctl_int("hw.physicalcpu") or logical
    p_cores = _sysctl_int("hw.perflevel0.physicalcpu")
    e_cores = _sysctl_int("hw.perflevel1.physicalcpu")
    chip = brand
    # system_profiler often has cleaner "Chip: Apple M1"
    try:
        sp = subprocess.run(
            ["system_profiler", "SPHardwareDataType", "-json"],
            capture_output=True,
            text=True,
            timeout=20,
        )
        if sp.returncode == 0 and sp.stdout:
            data = json.loads(sp.stdout)
            hw = (data.get("SPHardwareDataType") or [{}])[0]
            chip = str(hw.get("chip_type") or hw.get("cpu_type") or brand)
            model = str(hw.get("machine_model") or model)
            if not mem and hw.get("physical_memory"):
                # e.g. "8 GB"
                m = re.search(r"([\d.]+)\s*GB", str(hw.get("physical_memory")), re.I)
                if m:
                    mem = int(float(m.group(1)) * (1024 ** 3))
    except (subprocess.SubprocessError, OSError, json.JSONDecodeError, TypeError):
        pass

    cores_label = f"{physical} nhân"
    if p_cores and e_cores:
        cores_label = f"{physical} nhân ({p_cores}P + {e_cores}E)"

    return {
        "chip": chip,
        "brand": brand,
        "model": model,
        "memory_bytes": mem,
        "memory_h": format_bytes(mem) if mem else "—",
        "logical_cpus": logical,
        "physical_cpus": physical,
        "p_cores": p_cores,
        "e_cores": e_cores,
        "cores_label": cores_label,
    }


def _chip_spec_for(chip_name: str) -> Dict[str, object]:
    name = (chip_name or "").strip()
    if name in CHIP_SPECS:
        return dict(CHIP_SPECS[name])
    # fuzzy: "Apple M1" inside longer strings
    for key, spec in CHIP_SPECS.items():
        if key.lower() in name.lower() or name.lower() in key.lower():
            return dict(spec)
    # Intel / unknown — estimate from logical cores
    return {
        "max_ghz": None,
        "cores_label": None,
        "gb6_single": None,
        "gb6_multi": None,
        "micro_expect": max(8000, (_sysctl_int("hw.logicalcpu") or os.cpu_count() or 4) * 4000),
        "vendor_note": "Chưa có bảng tham chiếu NSX cho chip này — dùng ước lượng theo số nhân",
    }


def _bench_worker(_: int) -> float:
    # Mixed integer + float kernel — ổn định, ngắn, đa luồng
    import math

    x = 1.0000001
    acc = 0
    for i in range(420_000):
        x = (x + 1.0000001) * 1.0000001
        acc ^= i * 2654435761 & 0xFFFFFFFF
        if (i & 1023) == 0:
            x = math.sin(x) + math.sqrt(abs(x) % 997 + 1.0)
    return x + float(acc & 0xFFFF)


def run_cpu_benchmark() -> Dict[str, object]:
    """Đo hiệu năng CPU và so với thông số / điểm tham chiếu công bố của chip."""
    import time
    from concurrent.futures import ThreadPoolExecutor

    info = detect_chip_info()
    workers = max(1, int(info.get("logical_cpus") or os.cpu_count() or 1))
    jobs = max(workers, 8)

    # Warm-up + 2 lượt đo, lấy điểm tốt nhất (gần mức máy có thể đạt)
    _bench_worker(0)
    samples: List[Tuple[int, float]] = []
    for _ in range(2):
        t0 = time.perf_counter()
        with ThreadPoolExecutor(max_workers=workers) as pool:
            list(pool.map(_bench_worker, range(jobs)))
        elapsed = max(time.perf_counter() - t0, 1e-6)
        samples.append((int((jobs / elapsed) * 1000), elapsed))
    micro, elapsed = max(samples, key=lambda x: x[0])

    spec = _chip_spec_for(str(info.get("chip") or ""))
    expect = int(spec.get("micro_expect") or 0) or micro
    pct = round((micro / expect) * 100.0, 1) if expect else 0.0
    pct = max(0.0, min(pct, 130.0))

    gb6_multi_ref = spec.get("gb6_multi")
    gb6_est = None
    if isinstance(gb6_multi_ref, int) and expect:
        gb6_est = int(gb6_multi_ref * (micro / expect))

    if pct >= 95:
        verdict = "Đạt / gần mức công bố"
        verdict_level = "good"
    elif pct >= 80:
        verdict = "Hơi thấp — có thể nóng máy hoặc nền nặng"
        verdict_level = "ok"
    else:
        verdict = "Thấp hơn kỳ vọng — kiểm tra nhiệt / app nền"
        verdict_level = "low"

    cores_pub = spec.get("cores_label") or info.get("cores_label")
    return {
        **info,
        "cores_published": cores_pub,
        "max_ghz": spec.get("max_ghz"),
        "vendor_note": spec.get("vendor_note") or "",
        "micro_score": micro,
        "micro_expect": expect,
        "percent": pct,
        "gb6_multi_ref": gb6_multi_ref,
        "gb6_single_ref": spec.get("gb6_single"),
        "gb6_multi_est": gb6_est,
        "elapsed_s": round(elapsed, 3),
        "verdict": verdict,
        "verdict_level": verdict_level,
        "workers": workers,
        "jobs": jobs,
    }


def measure_perf_into_state() -> None:
    with STATE_LOCK:
        STATE["busy"] = True
        STATE["error"] = None
        STATE["status"] = "Đang đo hiệu năng chip..."
    try:
        result = run_cpu_benchmark()
        with STATE_LOCK:
            STATE["perf"] = result
            STATE["status"] = (
                f"Hiệu năng {result.get('chip')}: {result.get('percent')}% "
                f"so với mức kỳ vọng chip ({result.get('verdict')})"
            )
    except Exception as exc:  # noqa: BLE001
        with STATE_LOCK:
            STATE["error"] = str(exc)
            STATE["status"] = "Đo hiệu năng lỗi"
    finally:
        with STATE_LOCK:
            STATE["busy"] = False


def path_size(path: Path, skip_names: Optional[Set[str]] = None, max_files: int = 300_000) -> Tuple[int, int]:
    if not path.exists() or is_protected_path(path):
        return 0, 0
    skip_names = skip_names or set()
    total = 0
    count = 0
    if path.is_file():
        try:
            return path.stat().st_size, 1
        except OSError:
            return 0, 0
    try:
        children = list(os.scandir(path))
    except OSError:
        return 0, 0
    stack = [
        Path(e.path)
        for e in children
        if e.name not in skip_names and not is_protected_path(Path(e.path))
    ]
    while stack:
        current = stack.pop()
        try:
            if is_protected_path(current) or current.is_symlink():
                continue
            if current.is_dir():
                for e in os.scandir(current):
                    child = Path(e.path)
                    if e.name in skip_names or is_protected_path(child):
                        continue
                    stack.append(child)
            elif current.is_file():
                total += current.stat().st_size
                count += 1
                if count >= max_files:
                    break
        except OSError:
            continue
    return total, count


# Roots we should empty (not delete the folder itself)
KEEP_ROOT_NAMES = {
    "C",
    "T",
    "Caches",
    "Cache",
    "logs",
    "tmp",
    "Temp",
    "TemporaryItems",
    "Updates",
    "HTTPStorages",
    "SplunkHistory",
    # Windows
    "Download",
    "INetCache",
    "Prefetch",
    "CrashDumps",
    "ReportArchive",
    "ReportQueue",
    "Minidump",
    "LiveKernelReports",
    "D3DSCache",
    "DXCache",
    "GLCache",
    "DxCache",
    "DxcCache",
    "ShaderCache",
    "NV_Cache",
    "npm-cache",
    "$PatchCache$",
}

# Apple / SIP-protected cache folders — skip measure & delete (EPERM noise)
PROTECTED_NAME_PREFIXES = (
    "com.apple.",
    "com.apple",
)
PROTECTED_NAME_EXACT = {
    "CloudKit",
    "ColorSync",
    "FamilyCircle",
    ".DS_Store",
}
PROTECTED_PATH_MARKERS = (
    "classicdatavault",
    "amsengagementd",
    "iconservices",
    "bird",
    "apfs",
    "safaridav",
    "applemediastore",
)

# Bản cập nhật tự tải — được phép đo/xóa dù tên có com.apple.*
SOFTWARE_UPDATE_JUNK_MARKERS = (
    "/library/updates",
    "/system/volumes/update/lastota",
    "/system/volumes/update/restore.log",
    "/system/volumes/update/apfs_migrator.log",
    "/system/volumes/update/last_update_result.plist",
    "/private/var/db/softwareupdate/",
    "/library/caches/com.apple.softwareupdate",
    "/library/caches/com.apple.mobilesoftwareupdate",
    "iphone software updates",
    "ipod software updates",
    "/applications/install macos",
    "com_apple_mobileasset_macsoftwareupdate",
    "com_apple_mobileasset_macsplatsoftwareupdate",
    "com_apple_mobileasset_macrecoveryosupdate",
    "com_apple_mobileasset_sfrsoftwareupdate",
    "com_apple_mobileasset_softwareupdatedocumentation",
    "com_apple_mobileasset_mobilesoftwareupdate_macupdatebrain",
    "com_apple_mobileasset_recoveryosupdatebrain",
    "/private/tmp/msu",
    "/tmp/msu",
    "/private/tmp/com.apple.mobilesoftwareupdate",
    "/tmp/com.apple.mobilesoftwareupdate",
)

SOFTWARE_UPDATE_ASSET_DIRS = (
    "com_apple_MobileAsset_MacSoftwareUpdate",
    "com_apple_MobileAsset_MacSplatSoftwareUpdate",
    "com_apple_MobileAsset_MacRecoveryOSUpdate",
    "com_apple_MobileAsset_SFRSoftwareUpdate",
    "com_apple_MobileAsset_SoftwareUpdateDocumentation",
    "com_apple_MobileAsset_MobileSoftwareUpdate_MacUpdateBrain",
    "com_apple_MobileAsset_RecoveryOSUpdateBrain",
)

UPDATE_VOLUME_JUNK_NAMES = {
    "lastOTA",
    "restore.log",
    "apfs_migrator.log",
    "last_update_result.plist",
}


def is_software_update_junk_path(path: Path) -> bool:
    full = str(path).lower()
    return any(marker in full for marker in SOFTWARE_UPDATE_JUNK_MARKERS)


def _windows_never_touch() -> Set[str]:
    roots = [
        SYSTEM_DRIVE,
        WINDIR,
        WINDIR / "System32",
        WINDIR / "SysWOW64",
        WINDIR / "WinSxS",
        WINDIR / "Installer",
        WINDIR / "SoftwareDistribution",
        SYSTEM_DRIVE / "Users",
        SYSTEM_DRIVE / "Program Files",
        SYSTEM_DRIVE / "Program Files (x86)",
        PROGRAMDATA,
        HOME,
        LOCALAPPDATA,
        APPDATA,
        HOME / "Documents",
        HOME / "Desktop",
        HOME / "Downloads",
        HOME / "Pictures",
        HOME / "Videos",
        HOME / "Music",
        HOME / "OneDrive",
    ]
    return {os.path.normcase(os.path.normpath(str(p))) for p in roots}


WINDOWS_NEVER_TOUCH = _windows_never_touch() if IS_WINDOWS else set()
WINDOWS_NEVER_UNDER = tuple(
    os.path.normcase(os.path.normpath(str(p))) + os.sep
    for p in ((WINDIR / "System32", WINDIR / "SysWOW64", WINDIR / "WinSxS") if IS_WINDOWS else ())
)


def is_protected_path(path: Path) -> bool:
    if IS_WINDOWS:
        norm = os.path.normcase(os.path.normpath(str(path)))
        if norm in WINDOWS_NEVER_TOUCH or norm.startswith(WINDOWS_NEVER_UNDER):
            return True
        low = norm.lower().replace("\\", "/")
        # Mật khẩu / cookie / lịch sử trình duyệt, khóa SSH
        return any(
            m in low
            for m in ("/login data", "/cookies", "/history", "/bookmarks", "/.ssh", "/.aws", "/.gnupg")
        )
    if is_software_update_junk_path(path):
        return False
    name = path.name
    if name in PROTECTED_NAME_EXACT:
        return True
    low = name.lower()
    if any(low.startswith(p) for p in PROTECTED_NAME_PREFIXES):
        return True
    full = str(path).lower()
    if any(m in full for m in PROTECTED_PATH_MARKERS):
        return True
    # System Library Apple caches
    if full.startswith("/library/caches/com.apple"):
        return True
    return False


def _unique_cap(items: List[str], limit: int = 40) -> List[str]:
    seen: Set[str] = set()
    out: List[str] = []
    for item in items:
        if item in seen:
            continue
        seen.add(item)
        out.append(item)
        if len(out) >= limit:
            break
    return out


def clear_directory(path: Path, skip_names: Optional[Set[str]] = None) -> Tuple[int, int, List[str]]:
    """Delete children inside path; keep the directory. Only report top-level failures."""
    if not path.exists():
        return 0, 0, []
    if is_protected_path(path):
        return 0, 0, []  # silent skip — SIP / Apple protected
    skip_names = skip_names or set()
    freed = 0
    deleted = 0
    failed: List[str] = []
    try:
        children = list(path.iterdir())
    except PermissionError:
        return 0, 0, []
    except OSError as exc:
        # EPERM on listing protected system caches — ignore
        if getattr(exc, "errno", None) in {1, 13}:
            return 0, 0, []
        return 0, 0, [f"{path}: {exc}"]

    for child in children:
        if child.name in skip_names or is_protected_path(child):
            continue
        size, files = path_size(child)
        try:
            if child.is_symlink() or child.is_file():
                child.unlink(missing_ok=True)
            elif child.is_dir():
                shutil.rmtree(child)
            else:
                child.unlink(missing_ok=True)
            freed += size
            deleted += max(files, 1)
        except PermissionError:
            continue
        except OSError as exc:
            if getattr(exc, "errno", None) in {1, 13}:
                continue
            # Retry: empty nested dir, then remove
            if child.is_dir() and not child.is_symlink():
                nested_freed, nested_deleted, _nested_failed = clear_directory(child)
                freed += nested_freed
                deleted += nested_deleted
                try:
                    child.rmdir()
                except OSError:
                    if nested_freed == 0 and not is_protected_path(child):
                        failed.append(str(child))
            elif not is_protected_path(child):
                failed.append(str(child))
    return freed, deleted, _unique_cap(failed)


def delete_paths(paths: Iterable[str]) -> Tuple[int, int, List[str]]:
    """Delete files/dirs. For cache roots (C/T/Caches…), clear contents and keep folder."""
    freed = 0
    deleted = 0
    failed: List[str] = []
    for raw in paths:
        p = Path(raw)
        if is_protected_path(p):
            continue
        if not p.exists() and not p.is_symlink():
            continue
        try:
            if p.is_symlink():
                size = 0
                try:
                    size = p.stat().st_size
                except OSError:
                    pass
                p.unlink(missing_ok=True)
                freed += size
                deleted += 1
                continue

            if p.is_dir():
                keep = p.name in KEEP_ROOT_NAMES or str(p).startswith("/private/var/folders/")
                if keep:
                    f, d, err = clear_directory(p)
                    freed += f
                    deleted += d
                    failed.extend(err)
                else:
                    size, files = path_size(p)
                    try:
                        shutil.rmtree(p)
                        freed += size
                        deleted += max(files, 1)
                    except OSError:
                        f, d, err = clear_directory(p)
                        freed += f
                        deleted += d
                        if f == 0:
                            failed.append(raw)
                        failed.extend(err)
            else:
                size = p.stat().st_size
                p.unlink(missing_ok=True)
                freed += size
                deleted += 1
        except OSError:
            failed.append(raw)
    return freed, deleted, _unique_cap(failed)


def running_lock_hints(paths: Iterable[str]) -> List[str]:
    """If target paths belong to apps that are running, warn to quit them."""
    text = " ".join(paths).lower()
    hints: List[str] = []
    if IS_WINDOWS:
        win_checks = [
            ("\\cursor", "Cursor.exe"),
            ("\\google\\chrome", "chrome.exe"),
            ("\\microsoft\\edge", "msedge.exe"),
            ("\\mozilla\\firefox", "firefox.exe"),
            ("\\roaming\\code", "Code.exe"),
            ("\\claude", "claude.exe"),
            ("\\discord", "Discord.exe"),
            ("\\slack", "slack.exe"),
            ("\\spotify", "Spotify.exe"),
        ]
        try:
            out = subprocess.run(
                ["tasklist", "/FO", "CSV", "/NH"],
                capture_output=True,
                text=True,
                timeout=10,
                creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
            )
            running = {line.split(",")[0].strip('"').lower() for line in (out.stdout or "").splitlines() if line}
        except (subprocess.SubprocessError, OSError):
            running = set()
        for needle, exe in win_checks:
            if needle in text and exe.lower() in running:
                hints.append(exe.removesuffix(".exe"))
        return _unique_cap(hints, 10)
    checks = [
        ("cursor", ["Cursor"]),
        ("google/chrome", ["Google Chrome", "Chrome"]),
        ("application support/code", ["Code", "Visual Studio Code"]),
        ("application support/claude", ["Claude"]),
    ]
    for needle, names in checks:
        if needle not in text:
            continue
        for name in names:
            try:
                r = subprocess.run(["pgrep", "-x", name], capture_output=True, timeout=5)
                if r.returncode == 0:
                    hints.append(name)
                    break
            except (subprocess.SubprocessError, OSError):
                continue
    return _unique_cap(hints, 10)


def _win_no_window() -> int:
    return getattr(subprocess, "CREATE_NO_WINDOW", 0)


def _win_is_admin() -> bool:
    try:
        import ctypes

        return bool(ctypes.windll.shell32.IsUserAnAdmin())  # type: ignore[attr-defined]
    except Exception:  # noqa: BLE001
        return False


def _ps_quote(value: str) -> str:
    return "'" + value.replace("'", "''") + "'"


def win_run_elevated_ps(script: str, *, name: str = "cleanmac_admin", timeout: int = 1800) -> Tuple[bool, str]:
    """Chạy script PowerShell với quyền Quản trị (một hộp thoại UAC)."""
    ensure_app_support()
    script_file = APP_SUPPORT / f"{name}.ps1"
    try:
        # BOM để PowerShell 5 đọc đúng đường dẫn tiếng Việt
        script_file.write_text(script, encoding="utf-8-sig")
    except OSError as exc:
        return False, str(exc)

    if _win_is_admin():
        cmd = ["powershell", "-NoProfile", "-ExecutionPolicy", "Bypass", "-File", str(script_file)]
    else:
        launcher = (
            "$ErrorActionPreference='Stop';"
            "$p = Start-Process -FilePath 'powershell.exe' -Verb RunAs -Wait -PassThru -WindowStyle Hidden "
            f"-ArgumentList @('-NoProfile','-ExecutionPolicy','Bypass','-File','\"{script_file}\"');"
            "exit $p.ExitCode"
        )
        cmd = ["powershell", "-NoProfile", "-ExecutionPolicy", "Bypass", "-Command", launcher]
    try:
        proc = subprocess.run(
            cmd,
            capture_output=True,
            text=True,
            timeout=timeout,
            creationflags=_win_no_window(),
        )
    except Exception as exc:  # noqa: BLE001
        return False, str(exc)
    if proc.returncode != 0:
        err = (proc.stderr or proc.stdout or "").strip()
        if "canceled" in err.lower() or "hủy" in err.lower() or not err:
            err = "Đã hủy hộp thoại UAC hoặc thiếu quyền Quản trị"
        return False, err[:300]
    return True, ""


WIN_UPDATE_SERVICES = ("wuauserv", "bits", "dosvc", "usosvc")


def _win_admin_delete_paths(cleaned: List[str]) -> Tuple[int, int, List[str]]:
    before = 0
    for p in cleaned:
        try:
            s, _ = du_bytes(Path(p), timeout=30)
            before += s
        except Exception:  # noqa: BLE001
            pass

    ensure_app_support()
    list_file = APP_SUPPORT / "cleanmac_admin_paths.txt"
    try:
        list_file.write_text("\n".join(cleaned) + "\n", encoding="utf-8")
    except OSError as exc:
        return 0, 0, [str(exc)]

    keep_names = ",".join(_ps_quote(n) for n in sorted(KEEP_ROOT_NAMES))
    services = ",".join(_ps_quote(s) for s in WIN_UPDATE_SERVICES)
    script = (
        "$ErrorActionPreference = 'SilentlyContinue'\n"
        f"$list = Get-Content -LiteralPath {_ps_quote(str(list_file))} -Encoding UTF8 | Where-Object {{ $_.Trim() }}\n"
        f"$keep = @({keep_names})\n"
        f"$services = @({services})\n"
        "$needSvc = @($list | Where-Object { $_ -match 'SoftwareDistribution|DeliveryOptimization' }).Count -gt 0\n"
        "if ($needSvc) { foreach ($s in $services) { Stop-Service -Name $s -Force } }\n"
        "foreach ($p in $list) {\n"
        "  $p = $p.Trim()\n"
        "  if (-not (Test-Path -LiteralPath $p)) { continue }\n"
        "  if ($p -match '\\\\Windows\\.old$|\\\\\\$Windows\\.~(BT|WS|Q)$|^[A-Za-z]:\\\\ESD$') {\n"
        "    takeown /F \"$p\" /R /A /D Y | Out-Null\n"
        "    icacls \"$p\" /grant '*S-1-5-32-544:F' /T /C /Q | Out-Null\n"
        "    attrib -r -s -h \"$p\\*\" /S /D | Out-Null\n"
        "  }\n"
        "  $item = Get-Item -LiteralPath $p -Force\n"
        "  if ($item.PSIsContainer -and ($keep -contains $item.Name)) {\n"
        "    Get-ChildItem -LiteralPath $p -Force | Remove-Item -Recurse -Force\n"
        "  } else {\n"
        "    Remove-Item -LiteralPath $p -Recurse -Force\n"
        "  }\n"
        "}\n"
        "if ($needSvc) { foreach ($s in $services) { Start-Service -Name $s } }\n"
        "exit 0\n"
    )
    ok, err = win_run_elevated_ps(script)
    if not ok:
        return 0, 0, [err]

    remaining: List[str] = []
    for p in cleaned:
        path = Path(p)
        if not path.exists():
            continue
        if path.is_dir() and path.name in KEEP_ROOT_NAMES:
            try:
                if not any(path.iterdir()):
                    continue
            except OSError:
                continue
        remaining.append(p)
    after = 0
    for p in remaining:
        try:
            s, _ = du_bytes(Path(p), timeout=30)
            after += s
        except Exception:  # noqa: BLE001
            pass
    return max(before - after, 0), max(len(cleaned) - len(remaining), 0), _unique_cap(remaining)


def admin_delete_paths(
    paths: List[str],
    *,
    thin_snapshots: bool = False,
) -> Tuple[int, int, List[str]]:
    """Remove paths with administrator privileges (one macOS password prompt / UAC)."""
    if IS_WINDOWS:
        win_targets = [p for p in paths if p and not is_protected_path(Path(p)) and Path(p).exists()]
        if not win_targets:
            return 0, 0, []
        return _win_admin_delete_paths(win_targets)
    cleaned = []
    for p in paths:
        if not p:
            continue
        path = Path(p)
        if is_protected_path(path):
            continue
        if path.exists() or path.is_symlink():
            cleaned.append(p)
    if not cleaned and not thin_snapshots:
        return 0, 0, []

    before = 0
    for p in cleaned:
        try:
            s, _ = du_bytes(Path(p), timeout=30)
            before += s
        except Exception:
            pass

    list_file = Path("/tmp/cleanmac_admin_paths.txt")
    script_file = Path("/tmp/cleanmac_admin.sh")
    try:
        list_file.write_text("\n".join(cleaned) + "\n", encoding="utf-8")
        snap_cmd = (
            'tmutil thinlocalsnapshots / 10000000000000 4 >/tmp/cleanmac_tmutil.log 2>&1 || true\n'
            if thin_snapshots
            else ""
        )
        script_file.write_text(
            "#!/bin/bash\n"
            "set +e\n"
            "export PATH=/usr/bin:/bin:/usr/sbin:/sbin:/opt/homebrew/bin:/usr/local/bin\n"
            f"{snap_cmd}"
            "while IFS= read -r p; do\n"
            "  [ -n \"$p\" ] || continue\n"
            "  # Cho phép dọn bản cập nhật tự tải; còn lại bỏ qua cache Apple nhạy cảm\n"
            "  allow=0\n"
            "  case \"$p\" in\n"
            "    /Library/Updates|/Library/Updates/*|/private/var/db/softwareupdate|/private/var/db/softwareupdate/*)\n"
            "      allow=1 ;;\n"
            "    /System/Volumes/Update/lastOTA|/System/Volumes/Update/*.log|/System/Volumes/Update/last_update_result.plist)\n"
            "      allow=1 ;;\n"
            "    *SoftwareUpdate*|*MobileSoftwareUpdate*|*MacSoftwareUpdate*|*MacSplatSoftwareUpdate*|*RecoveryOSUpdate*|*SFRSoftwareUpdate*|*SoftwareUpdateDocumentation*)\n"
            "      allow=1 ;;\n"
            "    *iPhone\\ Software\\ Updates*|*iPod\\ Software\\ Updates*|/Applications/Install\\ macOS*)\n"
            "      allow=1 ;;\n"
            "    /private/tmp/MSU*|/tmp/MSU*|/private/tmp/com.apple.MobileSoftwareUpdate*|/tmp/com.apple.MobileSoftwareUpdate*)\n"
            "      allow=1 ;;\n"
            "  esac\n"
            "  if [ \"$allow\" -eq 0 ]; then\n"
            "    case \"$p\" in\n"
            "      *classicdatavault*|*iconservices*) continue ;;\n"
            "    esac\n"
            "    base=$(basename \"$p\")\n"
            "    case \"$base\" in\n"
            "      com.apple.*|ColorSync) continue ;;\n"
            "    esac\n"
            "    case \"$p\" in\n"
            "      *com.apple.*) continue ;;\n"
            "    esac\n"
            "  fi\n"
            "  base=$(basename \"$p\")\n"
            "  if [ -d \"$p\" ]; then\n"
            "    case \"$base\" in\n"
            "      C|T|Cache|Caches|logs|tmp|Temp|TemporaryItems|Updates|HTTPStorages|SplunkHistory)\n"
            "        # Empty folder with root; keep the directory node\n"
            "        if [ \"$allow\" -eq 1 ]; then\n"
            "          find \"$p\" -mindepth 1 -maxdepth 1 -exec rm -rf {} +\n"
            "        else\n"
            "          find \"$p\" -mindepth 1 -maxdepth 1 ! -name 'com.apple.*' -exec rm -rf {} +\n"
            "        fi\n"
            "        ;;\n"
            "      *)\n"
            "        rm -rf \"$p\"\n"
            "        ;;\n"
            "    esac\n"
            "  elif [ -e \"$p\" ] || [ -L \"$p\" ]; then\n"
            "    rm -f \"$p\"\n"
            "  fi\n"
            "done < /tmp/cleanmac_admin_paths.txt\n"
            # Also purge user-inaccessible leftovers under system temps when asked via paths
            "chmod -R u+w /private/tmp /tmp /Library/Caches /Library/Logs /private/var/log /Library/Updates 2>/dev/null || true\n",
            encoding="utf-8",
        )
        script_file.chmod(0o700)
    except OSError as exc:
        return 0, 0, [str(exc)]

    try:
        proc = subprocess.run(
            [
                "osascript",
                "-e",
                'do shell script "/tmp/cleanmac_admin.sh" with administrator privileges',
            ],
            capture_output=True,
            text=True,
            timeout=900,
        )
        if proc.returncode != 0:
            err = (proc.stderr or proc.stdout or "Admin clean failed / cancelled").strip()
            return 0, 0, [err]
    except Exception as exc:  # noqa: BLE001
        return 0, 0, [str(exc)]

    remaining = []
    for p in cleaned:
        path = Path(p)
        if not path.exists() and not path.is_symlink():
            continue
        if is_protected_path(path):
            continue
        if path.is_dir():
            try:
                # Consider empty / only-protected children as success
                leftover = [
                    c
                    for c in path.iterdir()
                    if not is_protected_path(c) and c.name != ".DS_Store"
                ]
                if leftover:
                    remaining.append(p)
            except OSError:
                # Unreadable after admin clean — ignore
                continue
        else:
            remaining.append(p)
    return before, max(len(cleaned) - len(remaining), 0), _unique_cap(remaining)


def prune_docker() -> Tuple[int, int, List[str]]:
    docker = None
    for candidate in (Path("/opt/homebrew/bin/docker"), Path("/usr/local/bin/docker")):
        if candidate.exists() and os.access(candidate, os.X_OK):
            docker = candidate
            break
    if not docker and shutil.which("docker"):
        docker = Path(shutil.which("docker") or "docker")
    if not docker:
        return 0, 0, ["Không tìm thấy Docker CLI"]
    try:
        # Không prune volume — an toàn hơn (theo skill CleanMyMac mã nguồn mở)
        subprocess.run(
            [str(docker), "system", "prune", "-af"],
            check=False,
            capture_output=True,
            text=True,
            timeout=600,
            creationflags=_win_no_window() if IS_WINDOWS else 0,
        )
        return 0, 1, []
    except Exception as exc:  # noqa: BLE001
        return 0, 0, [str(exc)]


def brew_cleanup() -> Tuple[int, int, List[str]]:
    """Native Homebrew cleanup trước, rồi xóa cache còn sót."""
    brew = None
    for candidate in (Path("/opt/homebrew/bin/brew"), Path("/usr/local/bin/brew")):
        if candidate.exists() and os.access(candidate, os.X_OK):
            brew = candidate
            break
    freed = 0
    errors: List[str] = []
    if brew:
        try:
            subprocess.run(
                [str(brew), "cleanup", "-s", "--prune=all"],
                check=False,
                capture_output=True,
                text=True,
                timeout=600,
            )
            subprocess.run(
                [str(brew), "autoremove"],
                check=False,
                capture_output=True,
                text=True,
                timeout=300,
            )
        except Exception as exc:  # noqa: BLE001
            errors.append(str(exc))
    paths = [
        str(LIBRARY / "Caches" / "Homebrew"),
        "/opt/homebrew/var/cache",
        "/usr/local/var/homebrew/cache",
    ]
    f, d, err = delete_paths([p for p in paths if Path(p).exists()])
    freed += f
    errors.extend(err)
    return freed, max(d, 1 if brew else 0), errors


def _run_maintenance_windows() -> Tuple[int, int, List[str]]:
    try:
        r = subprocess.run(
            ["ipconfig", "/flushdns"],
            capture_output=True,
            text=True,
            timeout=30,
            creationflags=_win_no_window(),
        )
        if r.returncode != 0:
            return 0, 0, [(r.stderr or r.stdout or "ipconfig /flushdns lỗi").strip()[:160]]
        return 0, 1, []
    except Exception as exc:  # noqa: BLE001
        return 0, 0, [str(exc)]


def run_win_dism() -> Tuple[int, int, List[str]]:
    """DISM StartComponentCleanup — dọn WinSxS (bản thành phần đã bị thay thế)."""
    before = shutil.disk_usage(str(SYSTEM_DRIVE)).free
    ok, err = win_run_elevated_ps(
        "Dism.exe /Online /Cleanup-Image /StartComponentCleanup /Quiet /NoRestart | Out-Null\nexit 0\n",
        name="cleanmac_dism",
        timeout=3600,
    )
    if not ok:
        return 0, 0, [err]
    after = shutil.disk_usage(str(SYSTEM_DRIVE)).free
    return max(after - before, 0), 1, []


def measure_recycle_bin() -> Tuple[int, int]:
    script = (
        "$t=0;$n=0;"
        "foreach($i in (New-Object -ComObject Shell.Application).NameSpace(10).Items()){"
        "$n++; try { $t += [int64]$i.ExtendedProperty('System.Size') } catch {} };"
        "Write-Output \"$t $n\""
    )
    try:
        out = subprocess.run(
            ["powershell", "-NoProfile", "-Command", script],
            capture_output=True,
            text=True,
            timeout=60,
            creationflags=_win_no_window(),
        )
        parts = (out.stdout or "").split()
        if len(parts) >= 2:
            return int(parts[0]), int(parts[1])
    except (subprocess.SubprocessError, OSError, ValueError):
        pass
    return 0, 0


def empty_recycle_bin() -> Tuple[int, int, List[str]]:
    size, count = measure_recycle_bin()
    try:
        proc = subprocess.run(
            ["powershell", "-NoProfile", "-Command", "Clear-RecycleBin -Force -ErrorAction SilentlyContinue"],
            capture_output=True,
            text=True,
            timeout=300,
            creationflags=_win_no_window(),
        )
        if proc.returncode != 0:
            return 0, 0, [(proc.stderr or "Không dọn được Thùng rác").strip()[:160]]
    except Exception as exc:  # noqa: BLE001
        return 0, 0, [str(exc)]
    left, _ = measure_recycle_bin()
    return max(size - left, 0), count, []


def run_maintenance() -> Tuple[int, int, List[str]]:
    """Flush DNS + periodic + purge (giống Maintenance CleanMyMac)."""
    if IS_WINDOWS:
        return _run_maintenance_windows()
    errors: List[str] = []
    ran = 0
    # User-level DNS flush helpers (HUP may need admin — best effort)
    for cmd in (
        ["dscacheutil", "-flushcache"],
        ["killall", "-HUP", "mDNSResponder"],
    ):
        try:
            r = subprocess.run(cmd, capture_output=True, text=True, timeout=30)
            ran += 1
            if r.returncode != 0 and r.stderr:
                errors.append((r.stderr or "").strip()[:120])
        except Exception as exc:  # noqa: BLE001
            errors.append(str(exc))

    # Admin: periodic + purge
    script = Path("/tmp/cleanmac_maintenance.sh")
    try:
        script.write_text(
            "#!/bin/bash\n"
            "set +e\n"
            "export PATH=/usr/bin:/bin:/usr/sbin:/sbin\n"
            "periodic daily weekly monthly >/tmp/cleanmac_periodic.log 2>&1 || true\n"
            "dscacheutil -flushcache >/dev/null 2>&1 || true\n"
            "killall -HUP mDNSResponder >/dev/null 2>&1 || true\n"
            "purge >/dev/null 2>&1 || true\n",
            encoding="utf-8",
        )
        script.chmod(0o700)
        proc = subprocess.run(
            [
                "osascript",
                "-e",
                'do shell script "/tmp/cleanmac_maintenance.sh" with administrator privileges',
            ],
            capture_output=True,
            text=True,
            timeout=600,
        )
        if proc.returncode == 0:
            ran += 3
        else:
            err = (proc.stderr or proc.stdout or "Maintenance admin cancelled").strip()
            errors.append(err[:200])
    except Exception as exc:  # noqa: BLE001
        errors.append(str(exc))

    return 0, ran, _unique_cap([e for e in errors if e], 8)


def _walk(
    roots: List[Path],
    *,
    max_depth: int,
    skip_dir_names: Set[str],
    on_file: Optional[Callable[[Path, os.stat_result], None]] = None,
    on_dir: Optional[Callable[[Path], None]] = None,
    max_entries: int = 400_000,
) -> None:
    seen = 0
    for root in roots:
        if not root.exists():
            continue
        root_depth = len(root.parts)
        stack = [root]
        while stack:
            current = stack.pop()
            try:
                with os.scandir(current) as it:
                    for entry in it:
                        seen += 1
                        if seen > max_entries:
                            return
                        try:
                            path = Path(entry.path)
                            depth = len(path.parts) - root_depth
                            if entry.is_symlink():
                                continue
                            if entry.is_dir(follow_symlinks=False):
                                if entry.name in skip_dir_names:
                                    continue
                                if depth >= max_depth:
                                    continue
                                if on_dir:
                                    on_dir(path)
                                stack.append(path)
                            elif entry.is_file(follow_symlinks=False) and on_file:
                                st = entry.stat(follow_symlinks=False)
                                on_file(path, st)
                        except OSError:
                            continue
            except OSError:
                continue


def find_named_files(
    roots: List[Path],
    *,
    exact_names: Optional[Set[str]] = None,
    prefixes: Tuple[str, ...] = (),
    suffixes: Tuple[str, ...] = (),
    max_depth: int = 6,
    skip_dir_names: Optional[Set[str]] = None,
    min_size: int = 0,
) -> Tuple[int, int, List[str]]:
    exact_names = exact_names or set()
    skip = set(skip_dir_names or set())
    total = 0
    count = 0
    found: List[str] = []

    def on_file(path: Path, st: os.stat_result) -> None:
        nonlocal total, count
        name = path.name
        ok = False
        if name in exact_names:
            ok = True
        elif prefixes and any(name.startswith(p) and len(name) > len(p) for p in prefixes):
            ok = True
        elif suffixes and any(name.endswith(s) for s in suffixes):
            ok = True
        if not ok:
            return
        if st.st_size < min_size:
            return
        total += st.st_size
        count += 1
        found.append(str(path))

    _walk(roots, max_depth=max_depth, skip_dir_names=skip, on_file=on_file)
    return total, count, found


def find_dirs_named(
    roots: List[Path],
    names: Set[str],
    *,
    max_depth: int = 5,
    skip_dir_names: Optional[Set[str]] = None,
) -> Tuple[int, int, List[str]]:
    skip = set(skip_dir_names or set())
    # Don't skip the names we're looking for
    skip -= names
    total = 0
    count = 0
    found: List[str] = []
    matched: List[Path] = []

    def on_dir(path: Path) -> None:
        if path.name in names:
            matched.append(path)

    _walk(roots, max_depth=max_depth, skip_dir_names=skip, on_dir=on_dir)
    # Avoid counting nested duplicates (parent Cache containing child)
    matched_sorted = sorted(matched, key=lambda p: len(p.parts))
    kept: List[Path] = []
    for p in matched_sorted:
        if any(str(p).startswith(str(k) + os.sep) for k in kept):
            continue
        kept.append(p)
    for p in kept:
        s, n = path_size(p)
        if s <= 0 and n <= 0:
            continue
        total += s
        count += n
        found.append(str(p))
    return total, count, found


def home_scan_roots() -> List[Path]:
    roots = [
        HOME / "Desktop",
        HOME / "Documents",
        HOME / "Downloads",
        HOME / "Projects",
        HOME / "Developer",
        HOME / "dev",
        HOME / "code",
        HOME / "Sites",
        HOME / "Public",
        HOME / "Movies",
        HOME / "Music",
        HOME / "Pictures",
    ]
    # Also top-level items in Home except Library (Library scanned by other rules)
    try:
        for e in os.scandir(HOME):
            if not e.is_dir(follow_symlinks=False):
                continue
            if e.name.startswith(".") and e.name not in {".cache"}:
                continue
            if e.name in {"Library", "Applications"}:
                continue
            p = Path(e.path)
            if p not in roots:
                roots.append(p)
    except OSError:
        pass
    return [r for r in roots if r.exists()]


def du_bytes(path: Path, timeout: int = 180) -> Tuple[int, int]:
    """Prefer `du` for permission-restricted / huge trees."""
    if not path.exists() or is_protected_path(path):
        return 0, 0
    if IS_WINDOWS:
        return path_size(path, max_files=200_000)
    try:
        out = subprocess.run(
            ["du", "-sk", str(path)],
            capture_output=True,
            text=True,
            timeout=timeout,
        )
        if out.stdout.strip():
            kb = int(out.stdout.split()[0])
            # du may return non-zero when some children are EPERM — still use partial size
            return kb * 1024, 1
    except (subprocess.SubprocessError, ValueError, OSError, PermissionError):
        pass
    return path_size(path, max_files=80_000)


def collect_software_update_junk() -> Tuple[int, int, List[str]]:
    """Gói cập nhật macOS/CLT/OTA/IPSW đã tải về còn sót — an toàn xóa sau khi cài xong."""
    targets: List[Path] = []

    updates = Path("/Library/Updates")
    if updates.is_dir():
        try:
            for child in updates.iterdir():
                # Giữ index/metadata nhỏ; xóa gói/thư mục tải về (thường hàng trăm MB–GB)
                if child.name in {"index.plist", "ProductMetadata.plist", ".DS_Store"}:
                    continue
                targets.append(child)
        except OSError:
            pass

    update_vol = Path("/System/Volumes/Update")
    if update_vol.is_dir():
        for name in UPDATE_VOLUME_JUNK_NAMES:
            p = update_vol / name
            if p.exists() or p.is_symlink():
                targets.append(p)

    su_root = Path("/private/var/db/softwareupdate")
    for rel in (
        "Library/Caches",
        "Library/HTTPStorages",
        "SplunkHistory",
    ):
        p = su_root / rel
        if p.exists():
            targets.append(p)

    assets_root = Path("/System/Library/AssetsV2")
    if assets_root.is_dir():
        for dirname in SOFTWARE_UPDATE_ASSET_DIRS:
            folder = assets_root / dirname
            if not folder.is_dir():
                continue
            try:
                for child in folder.iterdir():
                    # Chỉ xóa payload .asset đã tải — giữ catalog .xml
                    if child.is_dir() and (
                        child.name.endswith(".asset") or child.suffix == ".asset"
                    ):
                        targets.append(child)
            except OSError:
                continue

    for p in (
        LIBRARY / "iTunes" / "iPhone Software Updates",
        LIBRARY / "iTunes" / "iPod Software Updates",
        LIBRARY / "Caches" / "com.apple.SoftwareUpdate",
        LIBRARY / "Caches" / "com.apple.MobileSoftwareUpdate",
    ):
        if not p.exists():
            continue
        if p.name.endswith("Software Updates"):
            try:
                for child in p.iterdir():
                    targets.append(child)
            except OSError:
                targets.append(p)
        else:
            targets.append(p)

    apps = Path("/Applications")
    if apps.is_dir():
        try:
            for child in apps.iterdir():
                if child.name.startswith("Install macOS") and child.suffix == ".app":
                    targets.append(child)
        except OSError:
            pass

    for tmp in (Path("/private/tmp"), Path("/tmp")):
        if not tmp.is_dir():
            continue
        try:
            for child in tmp.iterdir():
                low = child.name.lower()
                if low.startswith(
                    (
                        "msu",
                        "com.apple.mobilesoftwareupdate",
                        "updatebrain",
                        "softwareupdate",
                    )
                ):
                    targets.append(child)
        except OSError:
            continue

    # Khử trùng lặp / lồng nhau (ưu tiên path cha)
    uniq: List[Path] = []
    seen: Set[str] = set()
    for p in sorted(targets, key=lambda x: len(x.parts)):
        key = str(p)
        if key in seen:
            continue
        if any(key.startswith(str(u) + os.sep) for u in uniq):
            continue
        seen.add(key)
        uniq.append(p)

    total = 0
    count = 0
    found: List[str] = []
    for p in uniq:
        try:
            s, n = du_bytes(p, timeout=60)
        except Exception:
            s, n = 0, 0
        if s <= 0 and n <= 0 and not p.exists():
            continue
        # Vẫn liệt kê thư mục tồn tại dù du = 0 (để admin dọn được entry rỗng/sót)
        if s > 0 or n > 0 or p.exists():
            total += max(s, 0)
            count += max(n, 1 if p.exists() else 0)
            found.append(str(p))
    return total, count, found


def measure_glob_paths(patterns: List[Path]) -> Tuple[int, int, List[str]]:
    """Đường dẫn có ký tự * (vd. mọi profile Chrome) → đo từng thư mục thật."""
    import glob

    matches: List[str] = []
    for pattern in patterns:
        hits = glob.glob(str(pattern)) if any(c in str(pattern) for c in "*?[") else [str(pattern)]
        for hit in hits:
            if os.path.exists(hit) and hit not in matches:
                matches.append(hit)
    total = 0
    count = 0
    found: List[str] = []
    for hit in matches:
        p = Path(hit)
        if is_protected_path(p):
            continue
        s, n = du_bytes(p, timeout=60)
        if s or n:
            total += s
            count += n
            found.append(hit)
    return total, count, found


def collect_windows_update_junk() -> Tuple[int, int, List[str]]:
    """Bản cập nhật Windows/Delivery Optimization/IPSW đã tải — Windows tự tải lại khi cần."""
    candidates = [
        WINDIR / "SoftwareDistribution" / "Download",
        WINDIR / "ServiceProfiles" / "NetworkService" / "AppData" / "Local" / "Microsoft" / "Windows" / "DeliveryOptimization" / "Cache",
        WINDIR / "ServiceProfiles" / "NetworkService" / "AppData" / "Local" / "Microsoft" / "Windows" / "DeliveryOptimization" / "Logs",
        APPDATA / "Apple Computer" / "iTunes" / "iPhone Software Updates",
        APPDATA / "Apple Computer" / "iTunes" / "iPad Software Updates",
        APPDATA / "Apple Computer" / "iTunes" / "iPod Software Updates",
        LOCALAPPDATA / "Microsoft" / "Windows" / "DeliveryOptimization" / "Cache",
    ]
    total = 0
    count = 0
    found: List[str] = []
    for p in candidates:
        if not p.exists():
            continue
        s, n = du_bytes(p, timeout=90)
        total += s
        count += max(n, 1)
        # Liệt kê kể cả khi không đọc được (quyền SYSTEM) — admin sẽ dọn
        found.append(str(p))
    return total, count, found


def measure_special(cat: Category) -> Tuple[int, int, List[str]]:
    if cat.special == "docker":
        total = 0
        count = 0
        for path in cat.paths:
            if path.exists():
                s, n = path_size(path, max_files=5_000)
                total += s
                count += n
        return total, count, []

    if cat.special == "software_update_junk":
        return collect_software_update_junk()

    if cat.special == "recycle_bin":
        size, count = measure_recycle_bin()
        return size, count, ["recycle_bin"] if count else []

    if cat.special == "win_dism":
        return 0, 1, ["dism:StartComponentCleanup"]

    if cat.special == "find_glob":
        return measure_glob_paths(cat.paths)

    if cat.special == "find_win_update":
        return collect_windows_update_junk()

    if cat.special == "find_win_thumbcache":
        return find_named_files(
            [LOCALAPPDATA / "Microsoft" / "Windows" / "Explorer"],
            prefixes=("thumbcache_", "iconcache_"),
            max_depth=1,
        )

    if cat.special == "find_win_installers":
        return find_named_files(
            [HOME / "Downloads", HOME / "Desktop"],
            suffixes=(".exe", ".msi", ".msix", ".iso", ".appx", ".msixbundle"),
            max_depth=2,
            min_size=5 * 1024 * 1024,
            skip_dir_names={"node_modules", ".git"},
        )

    if cat.special == "list_win_programs":
        rows: List[Tuple[int, str]] = []
        for root in {SYSTEM_DRIVE / "Program Files", SYSTEM_DRIVE / "Program Files (x86)", LOCALAPPDATA / "Programs"}:
            if not root.exists():
                continue
            try:
                for e in os.scandir(root):
                    if e.is_dir(follow_symlinks=False):
                        s, _n = path_size(Path(e.path), max_files=40_000)
                        rows.append((s, e.path))
            except OSError:
                continue
        rows.sort(reverse=True)
        total = sum(s for s, _ in rows)
        return total, len(rows), [f"{p} — {format_bytes(s)}" for s, p in rows[:12]]

    if cat.special == "brew_cleanup":
        total = 0
        count = 0
        found: List[str] = []
        for path in cat.paths:
            if not path.exists():
                continue
            s, n = du_bytes(path)
            if s or n:
                total += s
                count += n
                found.append(str(path))
        return total, count, found

    if cat.special == "maintenance":
        # Không đo dung lượng — là tác vụ bảo trì (DNS / periodic / purge)
        return 0, 3, ["maintenance:dns", "maintenance:periodic", "maintenance:purge"]

    if cat.special == "du_paths":
        total = 0
        count = 0
        found: List[str] = []
        for path in cat.paths:
            if not path.exists():
                continue
            s, n = du_bytes(path)
            if s or n:
                total += s
                count += n
                found.append(str(path))
        return total, count, found

    if cat.special == "find_var_folders":
        root = Path("/private/var/folders")
        found_dirs: List[str] = []
        total = 0
        count = 0
        if root.exists():
            try:
                for xx in os.scandir(root):
                    if not xx.is_dir(follow_symlinks=False):
                        continue
                    try:
                        for yyyy in os.scandir(xx.path):
                            if not yyyy.is_dir(follow_symlinks=False):
                                continue
                            for name in ("C", "T"):
                                p = Path(yyyy.path) / name
                                if not p.exists():
                                    continue
                                s, n = du_bytes(p, timeout=90)
                                if s or n:
                                    total += s
                                    count += max(n, 1)
                                    found_dirs.append(str(p))
                    except OSError:
                        continue
            except OSError:
                pass
        return total, count, found_dirs

    if cat.special == "local_snapshots":
        # Size is approximate: APFS snapshots share blocks; report count + purgeable hint.
        names: List[str] = []
        try:
            out = subprocess.run(
                ["tmutil", "listlocalsnapshots", "/"],
                capture_output=True,
                text=True,
                timeout=30,
            )
            for line in (out.stdout or "").splitlines():
                line = line.strip()
                if "com.apple.TimeMachine." in line or line.startswith("Snapshots"):
                    if line.startswith("Snapshots"):
                        continue
                    names.append(line)
        except (subprocess.SubprocessError, OSError):
            pass

        approx = 0
        try:
            # calculatedrift gives reclaimable snapshot-related space when available
            drift = subprocess.run(
                ["tmutil", "calculatedrift", "/"],
                capture_output=True,
                text=True,
                timeout=60,
            )
            # Fallback: use diskutil apfs listSnapshots if present
            if drift.returncode != 0:
                pass
        except (subprocess.SubprocessError, OSError):
            pass

        try:
            out = subprocess.run(
                ["diskutil", "apfs", "listSnapshots", "/"],
                capture_output=True,
                text=True,
                timeout=60,
            )
            text = out.stdout or ""
            # Parse "Xeroed" / "Snapshot Size" lines when present
            for line in text.splitlines():
                low = line.lower()
                if "snapshot size" in low or "size:" in low:
                    # e.g. "Snapshot Size: 1.2 GB" — best-effort parse
                    parts = line.replace(",", "").split()
                    for i, p in enumerate(parts):
                        try:
                            val = float(p)
                        except ValueError:
                            continue
                        unit = parts[i + 1].upper() if i + 1 < len(parts) else ""
                        mult = 1.0
                        if unit.startswith("K"):
                            mult = 1024
                        elif unit.startswith("M"):
                            mult = 1024 ** 2
                        elif unit.startswith("G"):
                            mult = 1024 ** 3
                        elif unit.startswith("T"):
                            mult = 1024 ** 4
                        approx += int(val * mult)
                        break
            if not names and "Snapshot" in text:
                names = [ln.strip() for ln in text.splitlines() if "Name:" in ln or "Snapshot" in ln][:20]
        except (subprocess.SubprocessError, OSError):
            pass

        # If we only know count, keep bytes=0 but files=count so UI shows presence
        return approx, len(names), names

    if cat.special == "list_app_bundles":
        total = 0
        count = 0
        ranked: List[Tuple[int, str]] = []
        roots = [Path("/Applications"), HOME / "Applications"]
        for root in roots:
            if not root.exists():
                continue
            try:
                entries = list(os.scandir(root))
            except OSError:
                continue
            nested: List[os.DirEntry] = []
            for e in entries:
                try:
                    if e.name.endswith(".app") and e.is_dir(follow_symlinks=False):
                        s, _ = du_bytes(Path(e.path), timeout=60)
                        if s:
                            total += s
                            count += 1
                            ranked.append((s, e.path))
                    elif e.is_dir(follow_symlinks=False) and not e.name.startswith("."):
                        nested.append(e)
                except OSError:
                    continue
            for parent in nested:
                try:
                    for e in os.scandir(parent.path):
                        if e.name.endswith(".app") and e.is_dir(follow_symlinks=False):
                            s, _ = du_bytes(Path(e.path), timeout=60)
                            if s:
                                total += s
                                count += 1
                                ranked.append((s, e.path))
                except OSError:
                    continue
        ranked.sort(key=lambda x: -x[0])
        found = [f"{format_bytes(s)} — {path}" for s, path in ranked[:40]]
        return total, count, found

    if cat.special == "list_appsupport_top":
        root = LIBRARY / "Application Support"
        total = 0
        count = 0
        ranked: List[Tuple[int, str]] = []
        if root.exists():
            try:
                for e in os.scandir(root):
                    if e.name.startswith("."):
                        continue
                    if not e.is_dir(follow_symlinks=False):
                        continue
                    s, _ = du_bytes(Path(e.path), timeout=90)
                    if s <= 0:
                        continue
                    total += s
                    count += 1
                    ranked.append((s, e.name))
            except OSError:
                pass
        ranked.sort(key=lambda x: -x[0])
        found = [f"{format_bytes(s)} — {name}" for s, name in ranked[:40]]
        return total, count, found

    if cat.special == "find_app_orphans":
        # Map common Application Support folder names -> expected .app names
        installed: Set[str] = set()
        for root in (Path("/Applications"), HOME / "Applications"):
            if not root.exists():
                continue
            try:
                for e in os.scandir(root):
                    if e.name.endswith(".app"):
                        installed.add(e.name[:-4].lower())
                    elif e.is_dir(follow_symlinks=False):
                        try:
                            for e2 in os.scandir(e.path):
                                if e2.name.endswith(".app"):
                                    installed.add(e2.name[:-4].lower())
                        except OSError:
                            pass
            except OSError:
                continue

        # Always keep Apple / system-ish support folders
        keep_exact = {
            "apple",
            "icloud",
            "callhistorytransactions",
            "addressbook",
            "knowledge",
            "com.apple.sharedfilelist",
            "crashreporter",
            "diagnosticreports",
            "networkserviceproxy",
            "animoji",
            "diskimages",
        }
        total = 0
        count = 0
        found = []
        support = LIBRARY / "Application Support"
        if support.exists():
            try:
                for e in os.scandir(support):
                    if not e.is_dir(follow_symlinks=False) or e.name.startswith("."):
                        continue
                    name = e.name
                    low = name.lower()
                    if low.startswith("com.apple") or low.startswith("apple") or low in keep_exact:
                        continue
                    # Heuristic: orphan if no installed app name is contained / equals
                    matched = any(
                        inst in low or low in inst or low.replace(" ", "") in inst.replace(" ", "")
                        for inst in installed
                    )
                    # Also match Google -> Chrome, Code -> Visual Studio Code
                    aliases = {
                        "google": {"google chrome", "chrome"},
                        "code": {"visual studio code", "code"},
                        "cursor": {"cursor"},
                        "claude": {"claude"},
                        "blender": {"blender"},
                        "cloudflare warp": {"cloudflare warp", "warp"},
                    }
                    if not matched:
                        for folder, apps in aliases.items():
                            if folder in low and any(a in installed or a.replace(" ", "") in {i.replace(" ", "") for i in installed} for a in apps):
                                matched = True
                                break
                            if folder in low:
                                # check installed loosely
                                for inst in installed:
                                    if any(a in inst for a in apps):
                                        matched = True
                                        break
                    if matched:
                        continue
                    s, n = du_bytes(Path(e.path), timeout=60)
                    if s < 5 * 1024 * 1024:  # ignore tiny leftovers
                        continue
                    total += s
                    count += n
                    found.append(str(e.path))
            except OSError:
                pass
        return total, count, found

    if cat.special == "firefox_cache":
        # Only cache2 / startupCache under profiles
        roots = []
        profiles = LIBRARY / "Application Support" / "Firefox" / "Profiles"
        if profiles.exists():
            try:
                for e in os.scandir(profiles):
                    if e.is_dir(follow_symlinks=False):
                        roots.append(Path(e.path) / "cache2")
                        roots.append(Path(e.path) / "startupCache")
            except OSError:
                pass
        roots.append(LIBRARY / "Caches" / "Firefox")
        total = 0
        count = 0
        found: List[str] = []
        for r in roots:
            if r.exists():
                s, n = path_size(r)
                if s or n:
                    total += s
                    count += n
                    found.append(str(r))
        return total, count, found

    if cat.special == "find_ds_store":
        return find_named_files(
            home_scan_roots(),
            exact_names={".DS_Store"},
            max_depth=8,
            skip_dir_names={"node_modules", ".git", "Pods", "Carthage", "Library", "Photos Library.photoslibrary"},
        )

    if cat.special == "find_appledouble":
        return find_named_files(
            home_scan_roots(),
            prefixes=("._",),
            max_depth=6,
            skip_dir_names={"node_modules", ".git", "Pods", "Library", "Photos Library.photoslibrary"},
        )

    if cat.special == "find_incomplete":
        return find_named_files(
            [HOME / "Downloads", HOME / "Desktop", HOME / "Documents"],
            suffixes=(".crdownload", ".download", ".part", ".partial", ".tmp", ".bc!", ".aria2"),
            max_depth=4,
            skip_dir_names={"node_modules", ".git"},
        )

    if cat.special == "find_container_caches":
        containers = LIBRARY / "Containers"
        roots: List[Path] = []
        if containers.exists():
            try:
                for e in os.scandir(containers):
                    if e.is_dir(follow_symlinks=False):
                        roots.append(Path(e.path) / "Data" / "Library" / "Caches")
            except OSError:
                pass
        total = 0
        count = 0
        found = []
        for r in roots:
            if not r.exists():
                continue
            s, n = path_size(r)
            if s or n:
                total += s
                count += n
                found.append(str(r))
        return total, count, found

    if cat.special == "find_appsupport_caches":
        return find_dirs_named(
            [LIBRARY / "Application Support", LIBRARY / "Group Containers"],
            {"Cache", "Caches", "Code Cache", "GPUCache", "DawnCache", "ShaderCache", "GrShaderCache", "CachedData"},
            max_depth=5,
            skip_dir_names={"node_modules", ".git"},
        )

    if cat.special == "find_large_logs":
        return find_named_files(
            [LIBRARY / "Logs", HOME / ".cache"],
            suffixes=(".log", ".log.old", ".out"),
            max_depth=5,
            min_size=5 * 1024 * 1024,
            skip_dir_names={"node_modules", ".git"},
        )

    if cat.special == "find_dmg_installers":
        return find_named_files(
            [
                HOME / "Downloads",
                HOME / "Desktop",
                HOME / "Documents",
                Path("/Users/Shared"),
            ],
            suffixes=(".dmg", ".pkg", ".iso"),
            max_depth=3,
            min_size=1 * 1024 * 1024,
            skip_dir_names={"node_modules", ".git", "Library"},
        )

    if cat.special == "find_large_old_files":
        # Giống CleanMyMac Large & Old Files: ≥50MB, không chọn sẵn
        roots = [
            HOME / "Downloads",
            HOME / "Desktop",
            HOME / "Documents",
            HOME / "Movies",
            HOME / "Music",
            HOME / "Pictures",
        ]
        total = 0
        count = 0
        found: List[str] = []
        skip = set(SKIP_DIR_NAMES) | {"Library", "Applications", "node_modules", ".git"}
        min_size = 50 * 1024 * 1024
        cutoff = time.time() - (90 * 24 * 3600)  # ưu tiên file không mở ≥90 ngày

        def on_file(path: Path, st: os.stat_result) -> None:
            nonlocal total, count
            if st.st_size < min_size:
                return
            # Ưu tiên file cũ; vẫn liệt kê file lớn mới hơn nếu ≥200MB
            atime = getattr(st, "st_atime", st.st_mtime)
            if atime > cutoff and st.st_size < 200 * 1024 * 1024:
                return
            total += st.st_size
            count += 1
            if len(found) < 400:
                found.append(str(path))

        _walk(roots, max_depth=4, skip_dir_names=skip, on_file=on_file, max_entries=200_000)

        def _size_key(p: str) -> int:
            try:
                return Path(p).stat().st_size
            except OSError:
                return 0

        found.sort(key=_size_key, reverse=True)
        return total, count, found[:200]

    return 0, 0, []


def measure_category(cat: Category) -> Tuple[int, int, List[str]]:
    if cat.special:
        return measure_special(cat)
    total = 0
    count = 0
    found: List[str] = []
    for path in cat.paths:
        if not path.exists():
            continue
        s, n = path_size(path, skip_names=cat.skip_names)
        if s or n:
            total += s
            count += n
            found.append(str(path))
    return total, count, found


def active_categories(mode: str) -> List[Category]:
    """mode: quick | deep | system | apps"""
    if mode == "deep":
        return [c for c in CATEGORIES if not c.system and not c.apps]
    if mode == "system":
        return [c for c in CATEGORIES if c.system or c.deep]
    if mode == "apps":
        return [c for c in CATEGORIES if c.apps]
    return [c for c in CATEGORIES if not c.deep and not c.system and not c.apps]


def _result_row(cat: Category, size: int, files: int) -> Dict[str, object]:
    return {
        "bytes": size,
        "files": files,
        "selected": bool(cat.safe and size > 0),
        "size_h": format_bytes(size),
        "deep": cat.deep,
        "system": cat.system,
        "apps": cat.apps,
    }


def scan_all(mode: str = "quick") -> None:
    labels = {
        "quick": "quét",
        "deep": "quét sâu",
        "system": "quét hệ thống",
        "apps": "quét ứng dụng",
    }
    label = labels.get(mode, "quét")
    with STATE_LOCK:
        STATE["busy"] = True
        STATE["error"] = None
        STATE["scan_mode"] = mode
        STATE["deep_mode"] = mode != "quick"
        STATE["status"] = f"Đang {label}..."
        STATE["last_freed"] = 0
        STATE["found_paths"] = {}

    results: Dict[str, Dict[str, object]] = {}
    found_map: Dict[str, List[str]] = {}
    try:
        for cat in active_categories(mode):
            with STATE_LOCK:
                STATE["status"] = f"{label.capitalize()}: {cat.title}"
            size, files, found = measure_category(cat)
            # Snapshots: selectable if any exist even when size unknown
            selected_default = bool(
                cat.safe
                and (
                    size > 0
                    or (
                        cat.special in {"local_snapshots", "maintenance"}
                        and files > 0
                    )
                )
            )
            row = _result_row(cat, size, files)
            row["selected"] = selected_default and not cat.informational
            row["informational"] = cat.informational
            if cat.special in {"list_app_bundles", "list_appsupport_top", "list_win_programs"} and found:
                row["details"] = found[:12]
            results[cat.key] = row
            if found and not cat.informational:
                found_map[cat.key] = found
            else:
                found_map[cat.key] = []
        junk = sum(int(v["bytes"]) for v in results.values())
        with STATE_LOCK:
            STATE["results"] = results
            STATE["found_paths"] = found_map
            STATE["status"] = f"[{label}] Tìm thấy {format_bytes(junk)} có thể dọn"
    except Exception as exc:  # noqa: BLE001
        with STATE_LOCK:
            STATE["error"] = str(exc)
            STATE["status"] = "Quét lỗi"
    finally:
        with STATE_LOCK:
            STATE["busy"] = False


def thin_local_snapshots() -> Tuple[int, int, List[str]]:
    """Ask macOS to reclaim local TM snapshot space."""
    try:
        # Urgency 4 = most aggressive thinning macOS allows via tmutil
        proc = subprocess.run(
            ["tmutil", "thinlocalsnapshots", "/", "10000000000000", "4"],
            capture_output=True,
            text=True,
            timeout=300,
        )
        if proc.returncode == 0:
            return 0, 1, []
        err = (proc.stderr or proc.stdout or "tmutil thinlocalsnapshots failed").strip()
        return 0, 0, [err]
    except Exception as exc:  # noqa: BLE001
        return 0, 0, [str(exc)]


def _collect_targets(cat: Category, found_paths: Dict[str, List[str]]) -> List[str]:
    exact = found_paths.get(cat.key) or []
    if exact:
        return list(exact)
    # Không fallback sang root nguy hiểm (vd. cả /System/Volumes/Update)
    if cat.special == "software_update_junk":
        _total, _count, found = collect_software_update_junk()
        return found
    if cat.special == "find_win_update":
        _total, _count, found = collect_windows_update_junk()
        return found
    if cat.special == "find_glob":
        _total, _count, found = measure_glob_paths(cat.paths)
        return found
    return [str(p) for p in cat.paths if p.exists()]


def clean_selected(keys: List[str], *, use_admin: bool = True) -> None:
    """Clean selected categories. Default: highest privilege (Administrator)."""
    use_admin = True  # luôn dùng quyền Quản trị theo yêu cầu
    cats = [c for c in CATEGORIES if c.key in keys]
    with STATE_LOCK:
        STATE["busy"] = True
        STATE["error"] = None
        STATE["failed_paths"] = []
        STATE["status"] = "Đang xin quyền Quản trị (cao nhất) để dọn..."
        found_paths = dict(STATE.get("found_paths") or {})  # type: ignore[arg-type]
        mode = str(STATE.get("scan_mode") or "quick")

    freed = 0
    failed: List[str] = []
    all_targets: List[str] = []
    need_snapshots = False
    try:
        for cat in cats:
            if cat.informational:
                continue
            if cat.special == "docker":
                with STATE_LOCK:
                    STATE["status"] = "Đang prune Docker..."
                f, _d, err = prune_docker()
                freed += f
                failed.extend(err)
                continue
            if cat.special == "brew_cleanup":
                with STATE_LOCK:
                    STATE["status"] = "Đang brew cleanup -s..."
                f, _d, err = brew_cleanup()
                freed += f
                failed.extend(err)
                continue
            if cat.special == "maintenance":
                with STATE_LOCK:
                    STATE["status"] = "Đang bảo trì hệ thống (DNS / periodic / purge)..."
                f, _d, err = run_maintenance()
                freed += f
                failed.extend(err)
                continue
            if cat.special == "local_snapshots":
                need_snapshots = True
                continue
            if cat.special == "recycle_bin":
                with STATE_LOCK:
                    STATE["status"] = "Đang dọn Thùng rác..."
                f, _d, err = empty_recycle_bin()
                freed += f
                failed.extend(err)
                continue
            if cat.special == "win_dism":
                with STATE_LOCK:
                    STATE["status"] = "Đang dọn WinSxS bằng DISM (có thể mất 5–15 phút)..."
                f, _d, err = run_win_dism()
                freed += f
                failed.extend(err)
                continue

            if cat.special in {
                "find_var_folders",
                "du_paths",
                "firefox_cache",
                "software_update_junk",
            } or (cat.special and cat.special.startswith("find_")):
                targets = _collect_targets(cat, found_paths)  # type: ignore[arg-type]
            else:
                targets = [str(p) for p in cat.paths if p.exists()]
            for t in targets:
                if t and not is_protected_path(Path(t)):
                    all_targets.append(t)

        all_targets = _unique_cap(all_targets, 5000)
        with STATE_LOCK:
            STATE["status"] = (
                f"Đang dọn {len(all_targets)} đường dẫn với quyền Quản trị..."
            )

        if all_targets or need_snapshots:
            f, _d, err = admin_delete_paths(
                all_targets,
                thin_snapshots=need_snapshots,
            )
            freed += f
            failed.extend(err)

        # Soft pass without admin for leftover user-owned files (no password)
        still_user = [p for p in all_targets if Path(p).exists() and not is_protected_path(Path(p))]
        if still_user:
            with STATE_LOCK:
                STATE["status"] = "Dọn nốt phần quyền user..."
            f2, _d2, err2 = delete_paths(still_user)
            freed += f2
            # Only keep failures that are not protected
            failed.extend(
                [
                    e
                    for e in err2
                    if e and "com.apple." not in e and "classicdatavault" not in e
                ]
            )

        failed = [
            f
            for f in _unique_cap(failed, 80)
            if f and not is_protected_path(Path(f.split(":", 1)[0]))
        ]
        hints = running_lock_hints(all_targets + failed)

        results: Dict[str, Dict[str, object]] = {}
        found_map: Dict[str, List[str]] = {}
        for cat in active_categories(mode):
            size, files, found = measure_category(cat)
            row = _result_row(cat, size, files)
            row["informational"] = cat.informational
            if cat.special in {"list_app_bundles", "list_appsupport_top", "list_win_programs"} and found:
                row["details"] = found[:12]
                found_map[cat.key] = []
            elif found and not cat.informational:
                found_map[cat.key] = found
            results[cat.key] = row

        with STATE_LOCK:
            STATE["results"] = results
            STATE["found_paths"] = found_map
            STATE["last_freed"] = freed
            STATE["failed_paths"] = failed
            STATE["status"] = f"Hoàn tất (quyền Quản trị) — giải phóng khoảng {format_bytes(freed)}"
            if failed:
                sample = "; ".join(failed[:3])
                msg = f"{len(failed)} đường dẫn còn lại."
                if hints:
                    msg += f" Thoát hẳn: {', '.join(hints)} rồi thử lại."
                else:
                    msg += " Có thể bị SIP khóa cứng."
                if sample:
                    msg += f" Ví dụ: {sample}"
                STATE["error"] = msg
            else:
                STATE["error"] = None
    except Exception as exc:  # noqa: BLE001
        with STATE_LOCK:
            STATE["error"] = str(exc)
            STATE["status"] = "Dọn lỗi"
    finally:
        with STATE_LOCK:
            STATE["busy"] = False


def clean_failed_with_admin() -> None:
    with STATE_LOCK:
        failed = list(STATE.get("failed_paths") or [])  # type: ignore[arg-type]
        if not failed:
            STATE["error"] = "Không còn danh sách đường dẫn lỗi để thử lại."
            return
        STATE["busy"] = True
        STATE["status"] = "Đang xin quyền Quản trị để xóa phần còn lại..."
        STATE["error"] = None

    freed, _deleted, still = admin_delete_paths(failed)
    with STATE_LOCK:
        STATE["last_freed"] = int(STATE.get("last_freed") or 0) + freed  # type: ignore[operator]
        STATE["failed_paths"] = still
        if still:
            STATE["error"] = (
                f"Vẫn còn {len(still)} đường dẫn (SIP hoặc file đang bị khóa). "
                f"Ví dụ: {'; '.join(still[:3])}"
            )
            STATE["status"] = f"Admin dọn xong một phần — thêm ~{format_bytes(freed)}"
        else:
            STATE["error"] = None
            STATE["status"] = f"Admin dọn xong — thêm ~{format_bytes(freed)}"
        STATE["busy"] = False


def quick_clean() -> None:
    """Một nút: quét thường → chọn mục an toàn → dọn bằng quyền Quản trị (1 lần hỏi mật khẩu)."""
    with STATE_LOCK:
        if STATE["busy"]:
            return
        STATE["busy"] = True
        STATE["error"] = None
        STATE["status"] = "Dọn nhanh: đang quét mục an toàn..."
        STATE["scan_mode"] = "quick"
        STATE["deep_mode"] = False
        STATE["last_freed"] = 0
        STATE["found_paths"] = {}

    results: Dict[str, Dict[str, object]] = {}
    found_map: Dict[str, List[str]] = {}
    safe_keys: List[str] = []
    try:
        for cat in active_categories("quick"):
            with STATE_LOCK:
                STATE["status"] = f"Dọn nhanh — quét: {cat.title}"
            size, files, found = measure_category(cat)
            selected = bool(cat.safe and not cat.informational and size > 0)
            row = _result_row(cat, size, files)
            row["selected"] = selected
            row["informational"] = cat.informational
            results[cat.key] = row
            found_map[cat.key] = found if (found and not cat.informational) else []
            if selected:
                safe_keys.append(cat.key)

        with STATE_LOCK:
            STATE["results"] = results
            STATE["found_paths"] = found_map

        if not safe_keys:
            with STATE_LOCK:
                STATE["status"] = "Dọn nhanh: không còn mục an toàn cần dọn"
                STATE["busy"] = False
            return

        junk = sum(int(results[k]["bytes"]) for k in safe_keys)
        with STATE_LOCK:
            STATE["status"] = (
                f"Dọn nhanh: xin quyền Quản trị 1 lần để xóa {format_bytes(junk)} "
                f"({len(safe_keys)} mục an toàn)..."
            )

        # clean_selected tự quản lý busy/admin — gọi trực tiếp trên cùng thread
        clean_selected(safe_keys, use_admin=True)
        with STATE_LOCK:
            if not STATE.get("error"):
                STATE["status"] = (
                    f"Dọn nhanh xong — giải phóng ~{format_bytes(int(STATE.get('last_freed') or 0))}"
                )
    except Exception as exc:  # noqa: BLE001
        with STATE_LOCK:
            STATE["error"] = str(exc)
            STATE["status"] = "Dọn nhanh lỗi"
            STATE["busy"] = False


# ---- Gỡ cài đặt ứng dụng ----

MAC_APP_ROOTS = (Path("/Applications"), HOME / "Applications")
# Không cho gỡ: app hệ thống của Apple nằm trong Cryptex/SIP và chính CleanMac
MAC_UNREMOVABLE_IDS = {"com.apple.Safari", "local.cleanmac.app"}
# Tên quá chung — không dùng để dò dữ liệu thừa theo tên
GENERIC_LEFTOVER_NAMES = {
    "apple", "google", "microsoft", "adobe", "common files", "app", "data", "cache",
    "caches", "logs", "temp", "update", "updater", "helper", "packages", "programs", "windows",
    "intel", "nvidia", "amd", "mozilla", "python", "java", "oracle", "jetbrains", "electron",
}


def _mac_app_bundles() -> List[Path]:
    bundles: List[Path] = []
    for root in MAC_APP_ROOTS:
        if not root.is_dir():
            continue
        try:
            for e in os.scandir(root):
                p = Path(e.path)
                if e.name.endswith(".app"):
                    bundles.append(p)
                elif e.is_dir(follow_symlinks=False) and not e.name.startswith("."):
                    # Thư mục nhóm (vd. /Applications/Utilities, Adobe …)
                    try:
                        for sub in os.scandir(p):
                            if sub.name.endswith(".app"):
                                bundles.append(Path(sub.path))
                    except OSError:
                        continue
        except OSError:
            continue
    return bundles


def _mac_read_info(app: Path) -> Dict[str, str]:
    import plistlib

    try:
        with open(app / "Contents" / "Info.plist", "rb") as fh:
            info = plistlib.load(fh)
    except Exception:  # noqa: BLE001
        return {}
    return {
        "bundle_id": str(info.get("CFBundleIdentifier") or ""),
        "name": str(info.get("CFBundleDisplayName") or info.get("CFBundleName") or app.stem),
        "version": str(info.get("CFBundleShortVersionString") or info.get("CFBundleVersion") or ""),
    }


def _mac_leftover_candidates(bundle_id: str, names: Set[str], other_ids: Set[str]) -> List[Path]:
    """Dữ liệu kèm theo app trong Library (giống Uninstaller của CleanMyMac)."""
    lib_roots = [LIBRARY, Path("/Library")]
    out: List[Path] = []

    def by_id(folder: Path, suffixes: Tuple[str, ...] = ("",)) -> None:
        if not bundle_id or not folder.is_dir():
            return
        try:
            entries = os.listdir(folder)
        except OSError:
            return
        for entry in entries:
            stem = entry
            for suf in suffixes:
                if suf and entry.lower().endswith(suf):
                    stem = entry[: -len(suf)]
                    break
            # Khớp đúng id (không phân biệt hoa thường) hoặc tiền tố "<id>." đúng chữ hoa
            # để không bắt nhầm sản phẩm khác (com.google.Chrome ≠ com.google.chrome.for.testing)
            if stem.lower() != bundle_id.lower() and not stem.startswith(bundle_id + "."):
                continue
            # Không nhận dữ liệu của app khác đang cài có bundle id dài hơn (vd. Chrome app shim)
            if any(o != bundle_id and (stem == o or stem.startswith(o + ".")) for o in other_ids):
                continue
            out.append(folder / entry)

    def by_name(folder: Path) -> None:
        if not folder.is_dir():
            return
        try:
            entries = os.listdir(folder)
        except OSError:
            return
        wanted = {n.lower() for n in names if n and n.lower() not in GENERIC_LEFTOVER_NAMES and len(n) >= 3}
        for entry in entries:
            if entry.lower() in wanted:
                out.append(folder / entry)
        # "Google Chrome" → Application Support/Google/Chrome
        for n in names:
            parts = n.split(" ", 1)
            if len(parts) == 2 and len(parts[1]) >= 3:
                nested = folder / parts[0] / parts[1]
                if nested.is_dir():
                    out.append(nested)

    for lib in lib_roots:
        by_name(lib / "Application Support")
        by_id(lib / "Application Support")
        by_id(lib / "Caches")
        by_name(lib / "Caches")
        by_id(lib / "Preferences", (".plist",))
        by_id(lib / "LaunchAgents", (".plist",))
        by_id(lib / "Logs")
        by_name(lib / "Logs")
        by_id(lib / "WebKit")
        by_id(lib / "HTTPStorages", (".binarycookies",))
    by_id(LIBRARY / "Preferences" / "ByHost")
    by_id(LIBRARY / "Containers")
    by_id(LIBRARY / "Application Scripts")
    by_id(LIBRARY / "Saved Application State", (".savedstate",))
    by_id(LIBRARY / "Cookies", (".binarycookies",))
    by_id(Path("/Library/LaunchDaemons"), (".plist",))
    by_id(Path("/Library/PrivilegedHelperTools"))

    group = LIBRARY / "Group Containers"
    if bundle_id and group.is_dir():
        try:
            for entry in os.listdir(group):
                if entry.lower().endswith("." + bundle_id.lower()) or entry.lower() == bundle_id.lower():
                    out.append(group / entry)
        except OSError:
            pass

    uniq: List[Path] = []
    for p in sorted(set(out), key=lambda x: len(str(x))):
        if any(str(p).startswith(str(u) + os.sep) for u in uniq):
            continue
        uniq.append(p)
    return uniq


def _scan_mac_apps() -> List[Dict[str, object]]:
    from concurrent.futures import ThreadPoolExecutor

    bundles = _mac_app_bundles()
    infos = [(b, _mac_read_info(b)) for b in bundles]
    all_ids = {i.get("bundle_id", "") for _, i in infos if i.get("bundle_id")}

    def build(item: Tuple[Path, Dict[str, str]]) -> Optional[Dict[str, object]]:
        app, info = item
        bundle_id = info.get("bundle_id", "")
        resolved = app.resolve()
        system = (
            app.is_symlink()
            or str(resolved).startswith("/System/")
            or bundle_id in MAC_UNREMOVABLE_IDS
            or resolved in resource_script_path().resolve().parents
        )
        size, _n = du_bytes(app, timeout=120)
        names = {info.get("name", ""), app.stem}
        leftovers = [] if system else _mac_leftover_candidates(bundle_id, names, all_ids - {bundle_id})
        left_rows = []
        left_total = 0
        for lp in leftovers:
            s, _ = du_bytes(lp, timeout=60)
            left_total += s
            left_rows.append({"path": str(lp), "bytes": s, "size_h": format_bytes(s)})
        left_rows.sort(key=lambda r: -int(r["bytes"]))
        return {
            "id": str(app),
            "name": info.get("name") or app.stem,
            "version": info.get("version", ""),
            "bundle_id": bundle_id,
            "path": str(app),
            "publisher": bundle_id.split(".")[1] if bundle_id.count(".") >= 2 else "",
            "bytes": size,
            "size_h": format_bytes(size),
            "leftovers": left_rows,
            "leftover_bytes": left_total,
            "leftover_h": format_bytes(left_total),
            "total_bytes": size + left_total,
            "system": bool(system),
            "selected": False,
        }

    with ThreadPoolExecutor(max_workers=6) as pool:
        rows = [r for r in pool.map(build, infos) if r]
    return rows


# ---- Windows: đọc danh sách từ registry Uninstall ----

WIN_UNINSTALL_KEYS = (
    ("HKLM", r"SOFTWARE\Microsoft\Windows\CurrentVersion\Uninstall"),
    ("HKLM", r"SOFTWARE\WOW6432Node\Microsoft\Windows\CurrentVersion\Uninstall"),
    ("HKCU", r"SOFTWARE\Microsoft\Windows\CurrentVersion\Uninstall"),
)
WIN_RISKY_APP_MARKERS = (
    "microsoft visual c++", ".net", "windows sdk", "windows software development kit",
    "driver", "redistributable", "runtime", "nvidia", "intel(r)", "amd ", "realtek", "webview2",
)


def _win_clean_name(name: str) -> str:
    name = re.sub(r"\s*\(.*?\)\s*", " ", name)
    name = re.sub(r"\s+v?\d+(\.\d+)+.*$", "", name)
    return name.strip()


def _win_leftover_candidates(display: str, publisher: str, install_location: str) -> List[Path]:
    names = {display, _win_clean_name(display)}
    if install_location:
        names.add(Path(install_location.strip('"')).name)
    names = {n for n in names if n and n.lower() not in GENERIC_LEFTOVER_NAMES and len(n) >= 3}
    roots = [APPDATA, LOCALAPPDATA, LOCALAPPDATA / "Programs", PROGRAMDATA]
    pub = (publisher or "").split(",")[0].strip()
    if pub and pub.lower() not in GENERIC_LEFTOVER_NAMES:
        roots += [APPDATA / pub, LOCALAPPDATA / pub, PROGRAMDATA / pub]
    found: List[Path] = []
    for root in roots:
        if not root.is_dir():
            continue
        try:
            entries = os.listdir(root)
        except OSError:
            continue
        lowered = {n.lower() for n in names}
        for entry in entries:
            if entry.lower() in lowered:
                p = root / entry
                if not is_protected_path(p):
                    found.append(p)
    if install_location:
        loc = Path(install_location.strip('"'))
        if loc.is_dir() and not is_protected_path(loc) and len(loc.parts) >= 3:
            found.append(loc)
    return sorted(set(found), key=lambda p: str(p))


def _scan_windows_apps() -> List[Dict[str, object]]:
    import winreg  # type: ignore[import-not-found]

    hives = {"HKLM": winreg.HKEY_LOCAL_MACHINE, "HKCU": winreg.HKEY_CURRENT_USER}
    rows: List[Dict[str, object]] = []
    seen: Set[Tuple[str, str]] = set()

    def val(key, name: str) -> str:
        try:
            return str(winreg.QueryValueEx(key, name)[0] or "")
        except OSError:
            return ""

    for hive_name, base in WIN_UNINSTALL_KEYS:
        try:
            root = winreg.OpenKey(hives[hive_name], base)
        except OSError:
            continue
        with root:
            for i in range(winreg.QueryInfoKey(root)[0]):
                try:
                    sub = winreg.EnumKey(root, i)
                    key = winreg.OpenKey(root, sub)
                except OSError:
                    continue
                with key:
                    display = val(key, "DisplayName").strip()
                    uninstall = val(key, "UninstallString").strip()
                    if not display or not uninstall:
                        continue
                    if val(key, "SystemComponent") == "1" or val(key, "ParentKeyName"):
                        continue
                    if val(key, "ReleaseType") in {"Update", "Hotfix", "Security Update"}:
                        continue
                    version = val(key, "DisplayVersion")
                    if (display.lower(), version) in seen:
                        continue
                    seen.add((display.lower(), version))
                    publisher = val(key, "Publisher")
                    location = val(key, "InstallLocation")
                    try:
                        est = int(val(key, "EstimatedSize") or 0) * 1024
                    except ValueError:
                        est = 0
                    if not est and location and Path(location.strip('"')).is_dir():
                        est, _ = path_size(Path(location.strip('"')), max_files=60_000)
                    is_msi = val(key, "WindowsInstaller") == "1" and sub.startswith("{")
                    leftovers = _win_leftover_candidates(display, publisher, location)
                    left_rows = []
                    left_total = 0
                    for lp in leftovers:
                        s, _ = path_size(lp, max_files=60_000)
                        left_total += s
                        left_rows.append({"path": str(lp), "bytes": s, "size_h": format_bytes(s)})
                    rows.append(
                        {
                            "id": f"{hive_name}\\{base}\\{sub}",
                            "name": display,
                            "version": version,
                            "bundle_id": sub,
                            "path": location,
                            "publisher": publisher,
                            "bytes": est,
                            "size_h": format_bytes(est) if est else "—",
                            "leftovers": left_rows,
                            "leftover_bytes": left_total,
                            "leftover_h": format_bytes(left_total),
                            "total_bytes": est,
                            "system": any(m in display.lower() for m in WIN_RISKY_APP_MARKERS),
                            "selected": False,
                            "hive": hive_name,
                            "msi": is_msi,
                            "uninstall": uninstall,
                            "quiet_uninstall": val(key, "QuietUninstallString").strip(),
                        }
                    )
    return rows


# ---- Windows: app Store / AppX cài sẵn (bloatware) ----

# Tên gói (hoặc tiền tố kết thúc bằng "*") → tên hiển thị. Gỡ an toàn, được chọn sẵn khi bấm "Chọn app rác".
WIN_BLOATWARE: Dict[str, str] = {
    "Microsoft.BingNews": "Microsoft News (Tin tức)",
    "Microsoft.BingWeather": "MSN Thời tiết",
    "Microsoft.BingFinance": "MSN Tài chính",
    "Microsoft.BingSports": "MSN Thể thao",
    "Microsoft.BingSearch": "Bing Search",
    "Microsoft.BingTranslator": "Bing Translator",
    "Microsoft.GetHelp": "Get Help (Trợ giúp)",
    "Microsoft.Getstarted": "Tips (Mẹo)",
    "Microsoft.MicrosoftSolitaireCollection": "Solitaire Collection",
    "Microsoft.MicrosoftOfficeHub": "Microsoft 365 (Office Hub)",
    "Microsoft.People": "People (Danh bạ)",
    "Microsoft.WindowsFeedbackHub": "Feedback Hub",
    "Microsoft.WindowsMaps": "Bản đồ",
    "Microsoft.ZuneVideo": "Phim & TV",
    "Microsoft.MixedReality.Portal": "Mixed Reality Portal",
    "Microsoft.Microsoft3DViewer": "3D Viewer",
    "Microsoft.Print3D": "Print 3D",
    "Microsoft.3DBuilder": "3D Builder",
    "Microsoft.SkypeApp": "Skype",
    "Microsoft.Messaging": "Messaging",
    "Microsoft.OneConnect": "Mobile Plans",
    "Microsoft.Wallet": "Microsoft Pay",
    "Microsoft.549981C3F5F10": "Cortana",
    "Microsoft.WindowsCommunicationsApps": "Mail & Calendar (đã ngừng hỗ trợ)",
    "Microsoft.PowerAutomateDesktop": "Power Automate",
    "Microsoft.Windows.DevHome": "Dev Home",
    "Microsoft.Office.OneNote": "OneNote for Windows 10",
    "Microsoft.Office.Sway": "Sway",
    "Microsoft.MicrosoftJournal": "Microsoft Journal",
    "Microsoft.NetworkSpeedTest": "Network Speed Test",
    "Microsoft.News": "Microsoft News",
    "Microsoft.MSPaint": "Paint 3D",
    "MicrosoftTeams": "Teams (bản cá nhân)",
    "MicrosoftCorporationII.MicrosoftFamily": "Microsoft Family Safety",
    "Clipchamp.Clipchamp": "Clipchamp",
    "king.com.*": "Candy Crush / game King",
    "*CandyCrush*": "Candy Crush",
    "*BubbleWitch*": "Bubble Witch",
    "*MarchofEmpires*": "March of Empires",
    "*HiddenCity*": "Hidden City",
    "*Asphalt*": "Asphalt",
    "*Disney*": "Disney+",
    "*Facebook*": "Facebook",
    "*Instagram*": "Instagram",
    "*TikTok*": "TikTok",
    "*Twitter*": "Twitter / X",
    "*LinkedInforWindows*": "LinkedIn",
    "AmazonVideo.PrimeVideo": "Prime Video",
    "4DF9E0F8.Netflix": "Netflix",
    "*Duolingo*": "Duolingo",
    "*PandoraMedia*": "Pandora",
    "*EclipseManager*": "Eclipse Manager",
    "*ActiproSoftware*": "Actipro",
    "*AdobePhotoshopExpress*": "Photoshop Express",
    "*Flipboard*": "Flipboard",
    "*Shazam*": "Shazam",
    "*Royal Revolt*": "Royal Revolt",
    "*Sling*": "Sling TV",
    "*Wunderlist*": "Wunderlist",
    "*DolbyAccess*": "Dolby Access (quảng cáo)",
    "*McAfee*": "McAfee (bản dùng thử)",
    "*Norton*": "Norton (bản dùng thử)",
}

# Nhiều người vẫn dùng — hiện nhãn TÙY CHỌN, không tự chọn
WIN_OPTIONAL_APPX: Dict[str, str] = {
    "Microsoft.XboxApp": "Xbox Console Companion",
    "Microsoft.GamingApp": "Xbox",
    "Microsoft.XboxGamingOverlay": "Xbox Game Bar",
    "Microsoft.XboxGameOverlay": "Xbox Game Overlay",
    "Microsoft.XboxSpeechToTextOverlay": "Xbox Speech To Text",
    "Microsoft.XboxIdentityProvider": "Xbox Identity (cần cho game Xbox/Game Pass)",
    "Microsoft.Xbox.TCUI": "Xbox TCUI",
    "Microsoft.ZuneMusic": "Media Player / Groove",
    "Microsoft.YourPhone": "Phone Link",
    "Microsoft.Todos": "Microsoft To Do",
    "Microsoft.MicrosoftStickyNotes": "Sticky Notes",
    "Microsoft.WindowsSoundRecorder": "Ghi âm",
    "Microsoft.WindowsAlarms": "Đồng hồ & Báo thức",
    "Microsoft.WindowsCamera": "Camera",
    "Microsoft.OutlookForWindows": "Outlook (mới)",
    "Microsoft.Copilot": "Copilot",
    "Microsoft.Windows.Ai.Copilot.Provider": "Copilot",
    "MicrosoftCorporationII.QuickAssist": "Quick Assist",
    "Microsoft.ScreenSketch": "Snipping Tool",
    "Microsoft.Paint": "Paint",
    "Microsoft.Windows.Photos": "Ảnh (Photos)",
    "Microsoft.WindowsCalculator": "Máy tính",
    "SpotifyAB.SpotifyMusic": "Spotify",
    "MSTeams": "Microsoft Teams (công việc)",
    "Microsoft.OneDriveSync": "OneDrive",
}

# Thành phần lõi — không bao giờ cho gỡ (Store, winget, Defender, codec, runtime, shell)
WIN_APPX_NEVER = (
    "Microsoft.WindowsStore", "Microsoft.StorePurchaseApp", "Microsoft.DesktopAppInstaller",
    "Microsoft.VCLibs", "Microsoft.UI.Xaml", "Microsoft.NET.", "Microsoft.WindowsAppRuntime",
    "Microsoft.Services.Store", "Microsoft.SecHealthUI", "Microsoft.WindowsTerminal",
    "Microsoft.WindowsNotepad", "Microsoft.MicrosoftEdge", "Microsoft.Edge", "Microsoft.Win32WebViewHost",
    "Microsoft.HEIFImageExtension", "Microsoft.HEVCVideoExtension", "Microsoft.VP9VideoExtensions",
    "Microsoft.WebMediaExtensions", "Microsoft.WebpImageExtension", "Microsoft.RawImageExtension",
    "Microsoft.AV1VideoExtension", "Microsoft.MPEG2VideoExtension", "Microsoft.DolbyAudioExtensions",
    "Microsoft.AVCEncoderVideoExtension", "Microsoft.ApplicationCompatibilityEnhancements",
    "Microsoft.WidgetsPlatformRuntime", "MicrosoftWindows.", "Microsoft.Windows.", "windows.",
    "Microsoft.AAD.", "Microsoft.AccountsControl", "Microsoft.LockApp", "Microsoft.CredDialogHost",
    "Microsoft.AsyncTextService", "Microsoft.BioEnrollment", "Microsoft.ECApp", "NcsiUwpApp",
    "Microsoft.LanguageExperiencePack", "Microsoft.Language", "Microsoft.WindowsAppSDK",
    "Microsoft.StartExperiencesApp", "Microsoft.DirectXRuntime", "Microsoft.Advertising.Xaml",
)
# Ngoại lệ trong nhóm "Microsoft.Windows." được phép gỡ
WIN_APPX_ALLOW_PREFIXED = {"Microsoft.Windows.Photos", "Microsoft.Windows.DevHome", "Microsoft.Windows.Ai.Copilot.Provider"}


def _appx_match(name: str, table: Dict[str, str]) -> Optional[str]:
    import fnmatch

    for pattern, label in table.items():
        if "*" in pattern:
            if fnmatch.fnmatch(name.lower(), pattern.lower()):
                return label
        elif name.lower() == pattern.lower():
            return label
    return None


def _appx_protected(name: str) -> bool:
    if name in WIN_APPX_ALLOW_PREFIXED:
        return False
    return any(name.lower().startswith(p.lower()) for p in WIN_APPX_NEVER)


def _appx_pretty(name: str) -> str:
    base = re.sub(r"^[0-9A-F]{8}\.", "", name)
    base = re.sub(r"^(Microsoft(Corporation(II)?)?|MicrosoftWindows)\.", "", base)
    base = re.sub(r"(?<=[a-z])(?=[A-Z])", " ", base.replace(".", " "))
    return base.strip() or name


def _run_ps_json(script: str, timeout: int = 120) -> object:
    exe = shutil.which("powershell") or shutil.which("powershell.exe") or "powershell.exe"
    proc = subprocess.run(
        [exe, "-NoProfile", "-NonInteractive", "-ExecutionPolicy", "Bypass", "-Command", script],
        capture_output=True,
        timeout=timeout,
        creationflags=_win_no_window(),
    )
    raw = proc.stdout.decode("utf-8", "replace").strip()
    if not raw:
        return []
    data = json.loads(raw)
    return data if isinstance(data, list) else [data]


APPX_LIST_PS = (
    "[Console]::OutputEncoding=[Text.Encoding]::UTF8; $ErrorActionPreference='SilentlyContinue';"
    "Get-AppxPackage -PackageTypeFilter Main | Where-Object { -not $_.IsFramework -and $_.SignatureKind -ne 'System' } |"
    " ForEach-Object { [pscustomobject]@{ Name=$_.Name; Full=$_.PackageFullName; Family=$_.PackageFamilyName;"
    " Version=[string]$_.Version; Location=[string]$_.InstallLocation; NonRemovable=[bool]$_.NonRemovable;"
    " Kind=[string]$_.SignatureKind } } | ConvertTo-Json -Compress"
)


def _appx_installed_names() -> Set[str]:
    try:
        return {str(p.get("Name")) for p in _run_ps_json(APPX_LIST_PS) if isinstance(p, dict)}  # type: ignore[union-attr]
    except Exception:  # noqa: BLE001
        return set()


def _scan_windows_appx() -> List[Dict[str, object]]:
    try:
        pkgs = _run_ps_json(APPX_LIST_PS)
    except Exception:  # noqa: BLE001
        return []
    rows: List[Dict[str, object]] = []
    seen: Set[str] = set()
    for p in pkgs:  # type: ignore[union-attr]
        if not isinstance(p, dict):
            continue
        name = str(p.get("Name") or "")
        if not name or name in seen:
            continue
        seen.add(name)
        bloat = _appx_match(name, WIN_BLOATWARE)
        optional = None if bloat else _appx_match(name, WIN_OPTIONAL_APPX)
        locked = bool(p.get("NonRemovable")) or (_appx_protected(name) and not bloat and not optional)
        size = 0
        loc = str(p.get("Location") or "")
        if loc:
            try:
                size, _ = path_size(Path(loc), max_files=20_000)
            except OSError:
                size = 0
        data_dir = LOCALAPPDATA / "Packages" / str(p.get("Family") or "_")
        data_bytes = 0
        left_rows = []
        if data_dir.is_dir():
            data_bytes, _ = path_size(data_dir, max_files=40_000)
            left_rows.append({"path": str(data_dir), "bytes": data_bytes, "size_h": format_bytes(data_bytes)})
        rows.append(
            {
                "id": f"APPX\\{name}",
                "kind": "store",
                "name": bloat or optional or _appx_pretty(name),
                "version": str(p.get("Version") or ""),
                "bundle_id": name,
                "path": str(p.get("Full") or ""),
                "publisher": "Microsoft Store" if str(p.get("Kind")) == "Store" else "Cài sẵn / AppX",
                "bytes": size,
                "size_h": format_bytes(size) if size else "—",
                "leftovers": left_rows,
                "leftover_bytes": data_bytes,
                "leftover_h": format_bytes(data_bytes),
                "total_bytes": size + data_bytes,
                "system": False,
                "locked": locked,
                "bloat": bool(bloat),
                "optional": bool(optional),
                "selected": False,
            }
        )
    return rows


WIN_NO_REINSTALL_PS = r"""
$cdm = 'HKCU:\Software\Microsoft\Windows\CurrentVersion\ContentDeliveryManager'
if (-not (Test-Path $cdm)) { New-Item -Path $cdm -ErrorAction SilentlyContinue | Out-Null }
foreach ($n in 'SilentInstalledAppsEnabled','OemPreInstalledAppsEnabled','PreInstalledAppsEnabled','PreInstalledAppsEverEnabled','SystemPaneSuggestionsEnabled') {
  Set-ItemProperty -Path $cdm -Name $n -Value 0 -Type DWord -Force -ErrorAction SilentlyContinue
}
$cc = 'HKLM:\SOFTWARE\Policies\Microsoft\Windows\CloudContent'
if (-not (Test-Path $cc)) { New-Item -Path $cc -Force -ErrorAction SilentlyContinue | Out-Null }
Set-ItemProperty -Path $cc -Name 'DisableWindowsConsumerFeatures' -Value 1 -Type DWord -Force -ErrorAction SilentlyContinue
"""


def _appx_remove_lines(name: str) -> List[str]:
    q = _ps_quote(name)
    return [
        f"try {{ Get-AppxPackage -AllUsers -Name {q} | Remove-AppxPackage -AllUsers -ErrorAction Stop }}"
        f" catch {{ try {{ Get-AppxPackage -Name {q} | Remove-AppxPackage -ErrorAction SilentlyContinue }} catch {{ }} }}",
        # Gỡ cả bản "provisioned" để Windows không tự cài lại cho tài khoản mới / sau cập nhật
        f"try {{ Get-AppxProvisionedPackage -Online | Where-Object {{ $_.DisplayName -eq {q} }} |"
        f" Remove-AppxProvisionedPackage -Online -AllUsers -ErrorAction Stop | Out-Null }}"
        f" catch {{ try {{ Get-AppxProvisionedPackage -Online | Where-Object {{ $_.DisplayName -eq {q} }} |"
        f" Remove-AppxProvisionedPackage -Online -ErrorAction SilentlyContinue | Out-Null }} catch {{ }} }}",
    ]


def scan_installed_apps() -> None:
    with STATE_LOCK:
        STATE["busy"] = True
        STATE["error"] = None
        STATE["status"] = "Đang đọc danh sách ứng dụng đã cài..."
    try:
        if IS_WINDOWS:
            rows = _scan_windows_apps()
            with STATE_LOCK:
                STATE["status"] = "Đang rà soát app Microsoft cài sẵn (Store/AppX)..."
            rows += _scan_windows_appx()
        else:
            rows = _scan_mac_apps()
        rows.sort(key=lambda r: (not r.get("bloat"), -int(r.get("total_bytes") or 0)))
        total = sum(int(r.get("total_bytes") or 0) for r in rows)
        bloat = sum(1 for r in rows if r.get("bloat"))
        extra = f" · {bloat} app rác mặc định của Windows" if bloat else ""
        with STATE_LOCK:
            STATE["apps"] = rows
            STATE["apps_scanned"] = True
            STATE["apps_rev"] = int(STATE.get("apps_rev") or 0) + 1  # type: ignore[arg-type]
            STATE["status"] = f"Tìm thấy {len(rows)} ứng dụng — tổng {format_bytes(total)} (kể cả dữ liệu kèm theo){extra}"
    except Exception as exc:  # noqa: BLE001
        with STATE_LOCK:
            STATE["error"] = f"Không đọc được danh sách ứng dụng: {exc}"
            STATE["status"] = "Quét ứng dụng lỗi"
    finally:
        with STATE_LOCK:
            STATE["busy"] = False


def _mac_move_to_trash(path: Path) -> bool:
    trash = HOME / ".Trash"
    try:
        trash.mkdir(exist_ok=True)
        dest = trash / path.name
        if dest.exists() or dest.is_symlink():
            dest = trash / f"{path.stem} {time.strftime('%H.%M.%S')}{path.suffix}"
        os.rename(path, dest)
        return True
    except OSError:
        return False


def _mac_quit_app(app: Dict[str, object]) -> bool:
    """Thoát app trước khi gỡ. Trả về False nếu app vẫn chạy."""
    exe_dir = f"{app['path']}/Contents/MacOS/"

    def running() -> bool:
        try:
            r = subprocess.run(["pgrep", "-f", exe_dir], capture_output=True, timeout=5)
            return r.returncode == 0
        except (subprocess.SubprocessError, OSError):
            return False

    if not running():
        return True
    bundle_id = str(app.get("bundle_id") or "")
    if bundle_id:
        subprocess.run(
            ["osascript", "-e", f'tell application id "{bundle_id}" to quit'],
            capture_output=True,
            timeout=20,
        )
    for _ in range(16):
        if not running():
            return True
        time.sleep(0.5)
    return False


def _uninstall_mac(apps: List[Dict[str, object]], remove_leftovers: bool) -> Tuple[int, List[str], List[str]]:
    freed = 0
    removed: List[str] = []
    failed: List[str] = []
    admin_paths: List[str] = []
    uid = os.getuid()
    for app in apps:
        name = str(app["name"])
        if not _mac_quit_app(app):
            failed.append(f"{name}: đang chạy — hãy thoát app rồi thử lại")
            continue
        app_path = Path(str(app["path"]))
        if _mac_move_to_trash(app_path):
            freed += int(app.get("bytes") or 0)
        else:
            admin_paths.append(str(app_path))
        if remove_leftovers:
            for row in app.get("leftovers") or []:  # type: ignore[union-attr]
                lp = Path(str(row["path"]))
                if not lp.exists():
                    continue
                if lp.suffix == ".plist" and "LaunchAgents" in lp.parts:
                    subprocess.run(["launchctl", "bootout", f"gui/{uid}", str(lp)], capture_output=True, timeout=15)
                if str(lp).startswith(str(HOME)) and _mac_move_to_trash(lp):
                    freed += int(row.get("bytes") or 0)
                else:
                    admin_paths.append(str(lp))
        removed.append(name)

    if admin_paths:
        f, _d, err = admin_delete_paths(admin_paths)
        freed += f
        failed.extend(err)
    still = [str(a["name"]) for a in apps if Path(str(a["path"])).exists()]
    removed = [n for n in removed if n not in still]
    failed.extend(f"{n}: chưa gỡ được (thiếu quyền hoặc bị SIP khóa)" for n in still if not any(x.startswith(n + ":") for x in failed))
    return freed, removed, failed


def _win_split_command(cmd: str) -> Tuple[str, str]:
    cmd = cmd.strip()
    if cmd.startswith('"'):
        end = cmd.find('"', 1)
        return cmd[1:end], cmd[end + 1 :].strip()
    m = re.match(r"(.+?\.exe)\s*(.*)$", cmd, re.I)
    if m:
        return m.group(1), m.group(2)
    parts = cmd.split(" ", 1)
    return parts[0], parts[1] if len(parts) > 1 else ""


def _win_registry_key_exists(app_id: str) -> bool:
    import winreg  # type: ignore[import-not-found]

    hive_name, _, rest = app_id.partition("\\")
    hive = winreg.HKEY_LOCAL_MACHINE if hive_name == "HKLM" else winreg.HKEY_CURRENT_USER
    try:
        winreg.CloseKey(winreg.OpenKey(hive, rest))
        return True
    except OSError:
        return False


def _uninstall_windows(apps: List[Dict[str, object]], remove_leftovers: bool) -> Tuple[int, List[str], List[str]]:
    lines = ["$ErrorActionPreference = 'Continue'", "$ProgressPreference = 'SilentlyContinue'"]
    store = [a for a in apps if a.get("kind") == "store"]
    apps = [a for a in apps if a.get("kind") != "store"]
    for app in store:
        lines += _appx_remove_lines(str(app["bundle_id"]))
    if any(a.get("bloat") for a in store):
        lines.append(WIN_NO_REINSTALL_PS)
    for app in apps:
        if app.get("msi"):
            exe, args = "msiexec.exe", f"/x {app['bundle_id']} /qb /norestart"
        else:
            exe, args = _win_split_command(str(app.get("quiet_uninstall") or app["uninstall"]))
            if exe.lower().endswith("msiexec.exe"):
                args = re.sub(r"/I(\{)", r"/X\1", args, flags=re.I)
        arg_part = f" -ArgumentList {_ps_quote(args)}" if args else ""
        lines.append(f"try {{ Start-Process -FilePath {_ps_quote(exe)}{arg_part} -Wait }} catch {{ }}")
        paths = [str(r["path"]) for r in (app.get("leftovers") or [])] if remove_leftovers else []  # type: ignore[union-attr]
        if paths:
            hive, _, rest = str(app["id"]).partition("\\")
            reg = ("Registry::HKEY_LOCAL_MACHINE\\" if hive == "HKLM" else "Registry::HKEY_CURRENT_USER\\") + rest
            # Chỉ xóa dữ liệu thừa khi trình gỡ đã thật sự gỡ xong (không bị hủy)
            lines.append(f"if (-not (Test-Path -LiteralPath {_ps_quote(reg)})) {{")
            for p in paths:
                lines.append(
                    f"  if (Test-Path -LiteralPath {_ps_quote(p)}) {{ Remove-Item -LiteralPath {_ps_quote(p)} -Recurse -Force -ErrorAction SilentlyContinue }}"
                )
            lines.append("}")
    lines.append("exit 0")
    ok, err = win_run_elevated_ps("\n".join(lines) + "\n", name="cleanmac_uninstall", timeout=7200)
    if not ok:
        return 0, [], [err]
    removed: List[str] = []
    failed: List[str] = []
    freed = 0
    if store:
        still = _appx_installed_names()
        for app in store:
            if str(app["bundle_id"]) in still:
                failed.append(f"{app['name']}: Windows không cho gỡ gói này")
            else:
                removed.append(str(app["name"]))
                freed += int(app.get("total_bytes") or 0)
    for app in apps:
        if _win_registry_key_exists(str(app["id"])):
            failed.append(f"{app['name']}: trình gỡ cài đặt chưa hoàn tất hoặc đã bị hủy")
        else:
            removed.append(str(app["name"]))
            freed += int(app.get("bytes") or 0)
            if remove_leftovers:
                freed += sum(
                    int(r.get("bytes") or 0)
                    for r in (app.get("leftovers") or [])  # type: ignore[union-attr]
                    if not Path(str(r["path"])).exists()
                )
    return freed, removed, failed


def uninstall_apps(ids: List[str], remove_leftovers: bool = True) -> None:
    with STATE_LOCK:
        apps = [dict(a) for a in (STATE.get("apps") or []) if a.get("id") in ids]  # type: ignore[union-attr]
        STATE["busy"] = True
        STATE["error"] = None
        STATE["status"] = f"Đang gỡ {len(apps)} ứng dụng..."
    try:
        apps = [a for a in apps if not a.get("locked") and not (a.get("system") and not IS_WINDOWS)]
        if not apps:
            with STATE_LOCK:
                STATE["error"] = "Không có ứng dụng hợp lệ để gỡ (app hệ thống bị bỏ qua)."
            return
        if IS_WINDOWS:
            freed, removed, failed = _uninstall_windows(apps, remove_leftovers)
        else:
            freed, removed, failed = _uninstall_mac(apps, remove_leftovers)
        with STATE_LOCK:
            gone = set(removed)
            STATE["apps"] = [a for a in (STATE.get("apps") or []) if a.get("name") not in gone]  # type: ignore[union-attr]
            STATE["apps_rev"] = int(STATE.get("apps_rev") or 0) + 1  # type: ignore[arg-type]
            STATE["last_freed"] = freed
            where = "" if IS_WINDOWS else " (app đã vào Thùng rác — dọn Thùng rác để lấy lại dung lượng)"
            STATE["status"] = f"Đã gỡ {len(removed)}/{len(apps)} ứng dụng — ~{format_bytes(freed)}{where}"
            STATE["error"] = "; ".join(_unique_cap(failed, 6)) if failed else None
    except Exception as exc:  # noqa: BLE001
        with STATE_LOCK:
            STATE["error"] = f"Gỡ cài đặt lỗi: {exc}"
            STATE["status"] = "Gỡ cài đặt lỗi"
    finally:
        with STATE_LOCK:
            STATE["busy"] = False


HTML_PAGE = r"""<!DOCTYPE html>
<html lang="vi">
<head>
<meta charset="utf-8" />
<meta name="viewport" content="width=device-width, initial-scale=1" />
<title>CleanMac</title>
<style>
  :root {
    --bg: #eef2f6; --panel: #ffffff; --text: #162033; --muted: #5d6b7c;
    --accent: #0f8a6b; --border: #d5dee8; --warn: #9a5b00; --warn-bg: #fff1d6;
    --danger: #b42318; --deep: #1d4f91; --deep-bg: #e8f0fb;
  --sys: #8a2c0b; --sys-bg: #ffe8de;
  --apps: #6b21a8; --apps-bg: #f3e8ff;
  }
  button.sys, button.apps {
    color: #fff; border-radius: 12px; padding: 10px 16px; font-weight: 700; cursor: pointer; border: 1px solid;
  }
  button.sys { background: var(--sys); border-color: var(--sys); }
  button.apps { background: var(--apps); border-color: var(--apps); }
  button.sys:disabled, button.apps:disabled { opacity: 0.5; cursor: not-allowed; }
  .badge.sys { color: var(--sys); background: var(--sys-bg); }
  .badge.apps { color: var(--apps); background: var(--apps-bg); }
  .row.system { border-left: 3px solid var(--sys); }
  .row.apps { border-left: 3px solid var(--apps); }
  * { box-sizing: border-box; }
  body {
    margin: 0;
    font-family: "SF Pro Text", "Helvetica Neue", Helvetica, Arial, sans-serif;
    background:
      radial-gradient(900px 420px at 90% -10%, #c9f2e5 0%, transparent 55%),
      radial-gradient(700px 380px at -10% 110%, #d7e8f8 0%, transparent 50%),
      var(--bg);
    color: var(--text); min-height: 100vh;
  }
  .wrap { max-width: 960px; margin: 0 auto; padding: 28px 20px 40px; }
  header { display: flex; justify-content: space-between; gap: 16px; align-items: flex-start; margin-bottom: 18px; }
  h1 { margin: 0; font-size: 30px; letter-spacing: -0.03em; }
  .status { margin-top: 6px; color: var(--muted); font-size: 14px; }
  .card {
    background: var(--panel); border: 1px solid var(--border); border-radius: 16px;
    padding: 16px 18px; margin-bottom: 14px; box-shadow: 0 8px 24px rgba(22, 32, 51, 0.04);
  }
  .metrics { display: grid; grid-template-columns: repeat(5, minmax(0, 1fr)); gap: 12px; margin-top: 10px; }
  .perf-grid { display: grid; grid-template-columns: repeat(4, minmax(0, 1fr)); gap: 12px; margin-top: 10px; }
  .cap { color: var(--muted); font-size: 12px; margin-bottom: 4px; }
  .val { font-size: 16px; font-weight: 700; }
  .bar { height: 10px; background: #e6edf5; border-radius: 999px; overflow: hidden; margin-top: 10px; }
  .bar > i { display: block; height: 100%; background: linear-gradient(90deg, #0f8a6b, #1d4f91); width: 0%; transition: width .4s ease; }
  .bar.low > i { background: linear-gradient(90deg, #b42318, #9a5b00); }
  .bar.ok > i { background: linear-gradient(90deg, #9a5b00, #0f8a6b); }
  .perf-head { display: flex; justify-content: space-between; gap: 12px; align-items: flex-start; flex-wrap: wrap; }
  .advanced { margin-top: 8px; }
  .advanced summary { cursor: pointer; color: var(--muted); font-size: 13px; font-weight: 600; user-select: none; }
  .advanced .actions { margin-top: 10px; }
  .toolbar { display: flex; justify-content: space-between; align-items: center; margin: 8px 2px 10px; gap: 8px; flex-wrap: wrap; }
  .toolbar h2 { margin: 0; font-size: 14px; color: var(--muted); font-weight: 600; }
  .links button { background: none; border: 0; color: var(--accent); font-weight: 600; cursor: pointer; margin-left: 10px; }
  .list { display: flex; flex-direction: column; gap: 8px; max-height: 460px; overflow: auto; padding-right: 4px; }
  .row {
    display: grid; grid-template-columns: 28px 1fr auto; gap: 10px; align-items: center;
    border: 1px solid var(--border); border-radius: 12px; padding: 12px 14px; background: #fff;
  }
  .row.selected { border-color: #8fd9c3; background: #f3fcf9; }
  .row.deep { border-left: 3px solid var(--deep); }
  .title { font-weight: 700; font-size: 14px; display: flex; gap: 8px; align-items: center; flex-wrap: wrap; }
  .sub { color: var(--muted); font-size: 12px; margin-top: 2px; }
  .badge { font-size: 10px; font-weight: 800; padding: 2px 6px; border-radius: 999px; }
  .badge.warn { color: var(--warn); background: var(--warn-bg); }
  .badge.deep { color: var(--deep); background: var(--deep-bg); }
  .size { text-align: right; font-weight: 700; }
  .files { color: var(--muted); font-size: 12px; text-align: right; }
  .footer { display: flex; justify-content: space-between; align-items: center; gap: 16px; }
  .footer .big { font-size: 22px; font-weight: 800; margin-top: 2px; }
  .actions { display: flex; gap: 10px; align-items: center; flex-wrap: wrap; }
  button.primary, button.ghost, button.deep {
    border-radius: 12px; padding: 10px 16px; font-weight: 700; cursor: pointer; border: 1px solid var(--border);
  }
  button.primary { background: var(--accent); color: #fff; border-color: var(--accent); }
  button.deep { background: var(--deep); color: #fff; border-color: var(--deep); }
  button.primary:disabled, button.ghost:disabled, button.deep:disabled { opacity: 0.5; cursor: not-allowed; }
  button.ghost { background: #fff; color: var(--text); }
  .error { color: var(--danger); font-size: 13px; margin-top: 8px; line-height: 1.45; }
  .ok { color: var(--accent); font-size: 13px; }
  .error-actions { margin-top: 10px; display: flex; gap: 8px; flex-wrap: wrap; }
  .hint { color: var(--muted); font-size: 12px; margin-top: 8px; line-height: 1.45; }
  .update-banner {
    display: none; align-items: center; justify-content: space-between; gap: 12px; flex-wrap: wrap;
    background: #e8f0fb; border: 1px solid #b7cceb; border-radius: 14px; padding: 12px 14px; margin-bottom: 14px;
  }
  .update-banner.show { display: flex; }
  .update-banner strong { color: var(--deep); }
  .ver { color: var(--muted); font-size: 12px; margin-top: 2px; }
  .search { border: 1px solid var(--border); border-radius: 10px; padding: 9px 12px; font-size: 13px; min-width: 200px; }
  .apps-list { margin-top: 12px; }
  .apps-list .row.locked { opacity: 0.6; }
  .apps-list details { margin-top: 4px; }
  .apps-list details summary { cursor: pointer; color: var(--muted); font-size: 12px; }
  .apps-list .path { font-family: ui-monospace, Menlo, Consolas, monospace; font-size: 11px; color: var(--muted); word-break: break-all; }
  .hint.check { display: flex; gap: 6px; align-items: center; cursor: pointer; }
  .apps-footer { margin-top: 12px; border-top: 1px solid var(--border); padding-top: 12px; }
  button.danger { background: var(--danger); border-color: var(--danger); }
  .badge.bloat { color: #9a3412; background: #ffedd5; }
  .badge.opt { color: var(--muted); background: #eef2f6; }
  .row.bloat { border-left: 3px solid #ea580c; }
  .empty { color: var(--muted); font-size: 13px; padding: 10px 2px; }
  @media (max-width: 800px) {
    .metrics, .perf-grid { grid-template-columns: repeat(2, minmax(0, 1fr)); }
    header, .footer { flex-direction: column; align-items: stretch; }
  }
</style>
</head>
<body>
  <div class="wrap">
    <header>
      <div>
        <h1>CleanMac</h1>
        <div class="status" id="status">Đang tải...</div>
        <div class="ver" id="versionLabel">v—</div>
      </div>
      <div class="actions">
        <button class="primary" id="quickCleanBtn" onclick="quickClean()">Dọn nhanh</button>
        <button class="ghost" id="perfBtn" onclick="measurePerf()">Đo hiệu năng</button>
        <button class="ghost" id="checkUpdateBtn" onclick="checkUpdate()">Cập nhật</button>
      </div>
    </header>

    <div class="update-banner" id="updateBanner">
      <div>
        <strong id="updateTitle">Có bản cập nhật mới</strong>
        <div class="sub" id="updateNotes"></div>
      </div>
      <button class="primary" id="updateBtn" onclick="applyUpdate()">Cập nhật ngay</button>
    </div>

    <section class="card">
      <div class="perf-head">
        <div>
          <strong>Hiệu năng chip</strong>
          <div class="sub" id="perfChip">Đang nhận diện CPU...</div>
        </div>
        <div class="actions">
          <button class="ghost" id="perfBtn2" onclick="measurePerf()">Đo lại</button>
        </div>
      </div>
      <div class="perf-grid">
        <div><div class="cap">Chip / máy</div><div class="val" id="perfName">—</div></div>
        <div><div class="cap">Cấu hình NSX</div><div class="val" id="perfSpec">—</div></div>
        <div><div class="cap">Điểm đo / kỳ vọng</div><div class="val" id="perfScore">—</div></div>
        <div><div class="cap">So với công bố</div><div class="val" id="perfPct">—</div></div>
      </div>
      <div class="bar" id="perfBar"><i id="perfBarFill"></i></div>
      <div class="hint" id="perfHint">
        Nhấn <b>Đo hiệu năng</b> để so điểm máy với mức tham chiếu công bố của chip (Apple + Geekbench 6 trung bình công khai).
      </div>
    </section>

    <section class="card">
      <strong>Ổ đĩa hệ thống</strong>
      <div class="metrics">
        <div><div class="cap">Còn trống</div><div class="val" id="free">—</div></div>
        <div><div class="cap">Đã dùng</div><div class="val" id="used">—</div></div>
        <div><div class="cap">Tổng</div><div class="val" id="total">—</div></div>
        <div><div class="cap">Rác phát hiện</div><div class="val" id="junk">0 B</div></div>
        <div><div class="cap">Mức dùng</div><div class="val" id="pct">0%</div></div>
      </div>
      <div class="hint">
        <b>Dọn nhanh</b> = quét mục an toàn + dọn bằng quyền Quản trị (macOS hỏi mật khẩu / Windows hiện UAC một lần).
        Muốn quét sâu / hệ thống / ứng dụng: mở mục bên dưới.
      </div>
      <details class="advanced">
        <summary>Quét nâng cao (tùy chọn)</summary>
        <div class="actions">
          <button class="ghost" id="scanBtn" onclick="scan('quick')">Chỉ quét (không xóa)</button>
          <button class="deep" id="deepBtn" onclick="scan('deep')">Quét sâu (ẩn)</button>
          <button class="sys" id="sysBtn" onclick="scan('system')">Quét dữ liệu hệ thống</button>
          <button class="apps" id="appsBtn" onclick="scan('apps')">Quét ứng dụng</button>
        </div>
      </details>
    </section>

    <div class="toolbar">
      <h2>Danh mục dọn dẹp</h2>
      <div class="links">
        <button onclick="selectSafe()">Chọn an toàn</button>
        <button onclick="deselectAll()">Bỏ chọn</button>
      </div>
    </div>

    <section class="card">
      <div class="list" id="list"></div>
      <div class="error" id="error"></div>
      <div class="error-actions" id="errorActions" style="display:none">
        <button class="sys" id="adminBtn" onclick="cleanAdmin()">Thử lại với quyền Quản trị…</button>
        <button class="ghost" onclick="alert('Gợi ý:\\n1) Thoát Cursor / Chrome / Claude\\n2) Bấm thử lại\\n3) Một số file SIP hệ thống không xóa được — bỏ qua là bình thường')">Xem gợi ý</button>
      </div>
    </section>

    <section class="card footer">
      <div>
        <div class="cap" id="selectedLabel">Đã chọn 0 danh mục</div>
        <div class="big" id="selectedBytes">0 B</div>
        <div class="ok" id="lastFreed"></div>
      </div>
      <button class="primary" id="cleanBtn" onclick="clean()">Dọn với quyền Quản trị</button>
    </section>

    <div class="toolbar">
      <h2>Gỡ cài đặt ứng dụng</h2>
      <div class="links">
        <button id="appsBloatBtn" style="display:none" onclick="appsSelectBloat()">Chọn app rác Microsoft</button>
        <button onclick="appsSelectNone()">Bỏ chọn</button>
      </div>
    </div>
    <section class="card">
      <div class="perf-head">
        <div>
          <strong>Trình gỡ cài đặt</strong>
          <div class="sub" id="appsSummary">Gỡ app kèm toàn bộ dữ liệu thừa (cache, cài đặt, Application Support, LaunchAgents…).</div>
        </div>
        <div class="actions">
          <input class="search" id="appsSearch" placeholder="Tìm ứng dụng…" oninput="renderApps()" />
          <button class="apps" id="appsLoadBtn" onclick="loadApps()">Tải danh sách ứng dụng</button>
        </div>
      </div>
      <div class="list apps-list" id="appsList"></div>
      <label class="hint check"><input type="checkbox" id="appsLeftovers" checked /> Xóa luôn dữ liệu thừa của app (khuyên dùng)</label>
      <div class="footer apps-footer">
        <div>
          <div class="cap" id="appsSelLabel">Chưa chọn ứng dụng</div>
          <div class="big" id="appsSelBytes">0 B</div>
        </div>
        <button class="primary danger" id="uninstallBtn" onclick="uninstallApps()" disabled>Gỡ cài đặt</button>
      </div>
    </section>
  </div>
<script>
let state = { categories: [], results: {}, busy: false };

function fmt(n){
  const u=['B','KB','MB','GB','TB']; let x=Math.max(0,Number(n)||0);
  for(const unit of u){ if(x<1024 || unit==='TB'){ return unit==='B'?`${Math.round(x)} ${unit}`:`${x.toFixed(1)} ${unit}`; } x/=1024; }
  return `${n} B`;
}

async function api(path, opts){
  const res = await fetch(path, Object.assign({headers:{'Content-Type':'application/json'}}, opts||{}));
  if(!res.ok) throw new Error(await res.text());
  return res.json();
}

function renderPerf(){
  const p = state.perf || null;
  const bar = document.getElementById('perfBar');
  const fill = document.getElementById('perfBarFill');
  if(!p){
    document.getElementById('perfChip').textContent = 'Chưa đo — nhấn Đo hiệu năng';
    document.getElementById('perfName').textContent = '—';
    document.getElementById('perfSpec').textContent = '—';
    document.getElementById('perfScore').textContent = '—';
    document.getElementById('perfPct').textContent = '—';
    fill.style.width = '0%';
    bar.className = 'bar';
    return;
  }
  const ghz = p.max_ghz ? ` · tối đa ~${p.max_ghz} GHz` : '';
  document.getElementById('perfChip').textContent = `${p.chip || 'CPU'} · ${p.model || ''} · RAM ${p.memory_h || '—'}`;
  document.getElementById('perfName').textContent = p.chip || '—';
  document.getElementById('perfSpec').textContent = `${p.cores_published || p.cores_label || '—'}${ghz}`;
  if(p.micro_score == null){
    document.getElementById('perfScore').textContent = `— / ${Number(p.micro_expect||0).toLocaleString()}`;
    document.getElementById('perfPct').textContent = 'Chưa đo';
    fill.style.width = '0%';
    bar.className = 'bar';
  } else {
    document.getElementById('perfScore').textContent = `${Number(p.micro_score||0).toLocaleString()} / ${Number(p.micro_expect||0).toLocaleString()}`;
    document.getElementById('perfPct').textContent = `${p.percent}%`;
    const pct = Math.max(0, Math.min(100, Number(p.percent)||0));
    fill.style.width = `${pct}%`;
    bar.className = 'bar' + (p.verdict_level === 'low' ? ' low' : (p.verdict_level === 'ok' ? ' ok' : ''));
  }
  const gb = (p.gb6_multi_ref && p.gb6_multi_est)
    ? ` · ước GB6 multi ~${Number(p.gb6_multi_est).toLocaleString()} (tham chiếu ~${Number(p.gb6_multi_ref).toLocaleString()})`
    : (p.gb6_multi_ref ? ` · Geekbench 6 multi tham chiếu ~${Number(p.gb6_multi_ref).toLocaleString()}` : '');
  document.getElementById('perfHint').textContent = `${p.verdict || ''}. ${p.vendor_note || ''}${gb}`;
}

function render(){
  const disk = state.disk || {};
  document.getElementById('status').textContent = state.status || '';
  document.getElementById('free').textContent = disk.free_h || '—';
  document.getElementById('used').textContent = disk.used_h || '—';
  document.getElementById('total').textContent = disk.total_h || '—';
  document.getElementById('pct').textContent = `${disk.percent||0}%`;
  renderPerf();

  let junk=0, selected=0, selectedBytes=0;
  const list = document.getElementById('list');
  list.innerHTML = '';
  const cats = (state.categories||[]).filter(cat => {
    if(!state.results || !Object.keys(state.results).length) return !cat.deep && !cat.system && !cat.apps;
    return Object.prototype.hasOwnProperty.call(state.results, cat.key);
  });
  cats.forEach(cat=>{
    const r = (state.results&&state.results[cat.key]) || {bytes:0,files:0,selected:false,size_h:'—'};
    if(!r.informational && !cat.informational) junk += Number(r.bytes||0);
    if(r.selected && (Number(r.bytes)>0 || cat.special==='docker' || cat.special==='local_snapshots' || cat.special==='maintenance' || cat.special==='win_dism')){
      selected += 1; selectedBytes += Number(r.bytes||0);
    }
    const row = document.createElement('label');
    row.className = 'row' + (r.selected ? ' selected' : '') + (cat.deep ? ' deep' : '') + (cat.system ? ' system' : '') + (cat.apps ? ' apps' : '');
    const badges = [
      cat.apps ? '<span class="badge apps">ỨNG DỤNG</span>' : '',
      cat.system ? '<span class="badge sys">HỆ THỐNG</span>' : '',
      cat.deep ? '<span class="badge deep">ẨN / SÂU</span>' : '',
      cat.safe ? '' : '<span class="badge warn">CẨN THẬN</span>'
    ].join('');
    row.innerHTML = `
      <input type="checkbox" ${r.selected?'checked':''} ${state.busy?'disabled':''}
        onchange="toggle('${cat.key}', this.checked)" />
      <div>
        <div class="title">${cat.title}${badges}</div>
        <div class="sub">${cat.subtitle}</div>
        ${(r.details||[]).slice(0,5).map(d=>`<div class="sub">• ${d}</div>`).join('')}
      </div>
      <div>
        <div class="size">${r.size_h || '—'}</div>
        <div class="files">${r.files!=null ? (Number(r.files).toLocaleString()+' mục') : 'chưa quét'}</div>
      </div>`;
    list.appendChild(row);
  });
  document.getElementById('junk').textContent = fmt(junk);
  document.getElementById('selectedLabel').textContent = `Đã chọn ${selected} danh mục`;
  document.getElementById('selectedBytes').textContent = fmt(selectedBytes);
  document.getElementById('lastFreed').textContent = state.last_freed ? `Lần dọn gần nhất: +${fmt(state.last_freed)} trống` : '';
  document.getElementById('error').textContent = state.error || '';
  document.getElementById('versionLabel').textContent = `v${state.version || '—'}`;
  const upd = state.update || {};
  const banner = document.getElementById('updateBanner');
  if(upd.available){
    banner.classList.add('show');
    document.getElementById('updateTitle').textContent = `Có bản mới: v${upd.latest} (đang dùng v${state.version})`;
    document.getElementById('updateNotes').textContent = upd.notes || 'Nhấn Cập nhật ngay — app sẽ tự cài và khởi động lại.';
  } else {
    banner.classList.remove('show');
  }
  const hasFailed = (state.failed_paths||[]).length > 0;
  document.getElementById('errorActions').style.display = (state.error && hasFailed) ? 'flex' : 'none';
  const busy = !!state.busy || !!upd.updating;
  ['scanBtn','deepBtn','sysBtn','appsBtn','quickCleanBtn','perfBtn','perfBtn2','checkUpdateBtn','updateBtn','adminBtn','appsLoadBtn'].forEach(id=>{
    const el = document.getElementById(id);
    if(el) el.disabled = busy;
  });
  document.getElementById('cleanBtn').disabled = busy || selected===0;
  document.getElementById('adminBtn').disabled = busy || !hasFailed;
  renderAppsFooter();
}

let appsData = { apps: [], scanned: false, rev: -1, platform: 'mac' };
const appsPicked = new Set();

function esc(s){
  return String(s==null?'':s).replace(/[&<>"']/g, c=>({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'}[c]));
}

async function fetchApps(){
  appsData = await api('/api/apps');
  const ids = new Set(appsData.apps.map(a=>a.id));
  [...appsPicked].forEach(id=>{ if(!ids.has(id)) appsPicked.delete(id); });
  renderApps();
}

function renderApps(){
  const list = document.getElementById('appsList');
  const q = (document.getElementById('appsSearch').value || '').trim().toLowerCase();
  const win = appsData.platform === 'windows';
  document.getElementById('appsLoadBtn').textContent = appsData.scanned ? 'Quét lại' : 'Tải danh sách ứng dụng';
  if(!appsData.scanned){
    list.innerHTML = '<div class="empty">Nhấn <b>Tải danh sách ứng dụng</b> để xem app đã cài, dung lượng và dữ liệu thừa.</div>';
    renderAppsFooter();
    return;
  }
  const apps = appsData.apps.filter(a => !q || `${a.name} ${a.publisher||''} ${a.bundle_id||''}`.toLowerCase().includes(q));
  const total = appsData.apps.reduce((s,a)=>s+Number(a.total_bytes||0),0);
  const bloatN = appsData.apps.filter(a=>a.bloat && !a.locked).length;
  document.getElementById('appsSummary').textContent = `${appsData.apps.length} ứng dụng · ${fmt(total)} (kể cả dữ liệu kèm theo)` + (bloatN ? ` · ${bloatN} app rác mặc định của Windows` : '');
  const bloatBtn = document.getElementById('appsBloatBtn');
  bloatBtn.style.display = bloatN ? '' : 'none';
  bloatBtn.textContent = `Chọn ${bloatN} app rác Microsoft`;
  list.innerHTML = apps.length ? '' : '<div class="empty">Không có ứng dụng khớp.</div>';
  apps.forEach(a=>{
    const locked = a.locked || (a.system && !win);
    const picked = appsPicked.has(a.id);
    const row = document.createElement('label');
    row.className = 'row' + (picked ? ' selected' : '') + (locked ? ' locked' : '') + (a.bloat ? ' bloat' : '');
    const badges = [
      locked ? `<span class="badge sys">${a.kind==='store' ? 'LÕI WINDOWS · KHÓA' : 'HỆ THỐNG · KHÓA'}</span>` : '',
      a.bloat ? '<span class="badge bloat">RÁC MẶC ĐỊNH</span>' : '',
      a.optional ? '<span class="badge opt">TÙY CHỌN</span>' : '',
      (a.kind==='store' && !a.bloat && !a.optional && !locked) ? '<span class="badge opt">STORE</span>' : '',
      (a.system && win) ? '<span class="badge warn">THÀNH PHẦN DÙNG CHUNG</span>' : '',
      (a.leftovers||[]).length ? `<span class="badge apps">${a.leftovers.length} MỤC THỪA</span>` : ''
    ].join('');
    const meta = [a.version ? 'v'+esc(a.version) : '', esc(a.publisher||''), esc(a.path||'')].filter(Boolean).join(' · ');
    const left = (a.leftovers||[]).length ? `<details onclick="event.stopPropagation()"><summary>Dữ liệu thừa: ${esc(a.leftover_h)}</summary>${
      a.leftovers.map(l=>`<div class="path">${esc(l.size_h)} — ${esc(l.path)}</div>`).join('')}</details>` : '';
    row.innerHTML = `
      <input type="checkbox" data-id="${esc(a.id)}" ${picked?'checked':''} ${(locked||state.busy)?'disabled':''} />
      <div>
        <div class="title">${esc(a.name)}${badges}</div>
        <div class="sub">${meta}</div>
        ${left}
      </div>
      <div>
        <div class="size">${esc(a.size_h)}</div>
        <div class="files">${Number(a.leftover_bytes||0) ? '+ '+esc(a.leftover_h)+' thừa' : ''}</div>
      </div>`;
    row.querySelector('input').addEventListener('change', e=>{
      if(e.target.checked) appsPicked.add(a.id); else appsPicked.delete(a.id);
      renderApps();
    });
    list.appendChild(row);
  });
  renderAppsFooter();
}

function renderAppsFooter(){
  const picked = appsData.apps.filter(a=>appsPicked.has(a.id));
  const withLeft = document.getElementById('appsLeftovers').checked;
  const bytes = picked.reduce((s,a)=>s+Number(a.bytes||0)+(withLeft?Number(a.leftover_bytes||0):0),0);
  document.getElementById('appsSelLabel').textContent = picked.length ? `Đã chọn ${picked.length} ứng dụng` : 'Chưa chọn ứng dụng';
  document.getElementById('appsSelBytes').textContent = fmt(bytes);
  const btn = document.getElementById('uninstallBtn');
  btn.textContent = picked.length ? `Gỡ ${picked.length} ứng dụng` : 'Gỡ cài đặt';
  btn.disabled = !!state.busy || !picked.length;
}

function appsSelectNone(){ appsPicked.clear(); renderApps(); }
function appsSelectBloat(){
  appsData.apps.filter(a=>a.bloat && !a.locked).forEach(a=>appsPicked.add(a.id));
  renderApps();
}

async function loadApps(){
  await api('/api/apps/scan', {method:'POST', body:'{}'});
  poll();
}

async function uninstallApps(){
  const picked = appsData.apps.filter(a=>appsPicked.has(a.id));
  if(!picked.length) return;
  const leftovers = document.getElementById('appsLeftovers').checked;
  const names = picked.slice(0,8).map(a=>'• '+a.name).join('\n') + (picked.length>8 ? `\n… và ${picked.length-8} app khác` : '');
  const hasBloat = picked.some(a=>a.bloat);
  const how = appsData.platform === 'windows'
    ? 'Windows sẽ hiện UAC một lần. App Store/cài sẵn được gỡ cho mọi tài khoản; app thường chạy trình gỡ chính thức (có thể cần bấm Next/Uninstall).'
      + (hasBloat ? '\nĐồng thời tắt tính năng Windows tự cài lại app quảng cáo (Candy Crush, gợi ý Start…).' : '')
      + '\nApp Microsoft có thể cài lại miễn phí từ Microsoft Store nếu cần.'
    : 'App đang mở sẽ được thoát. App và dữ liệu thừa được chuyển vào Thùng rác; mục thuộc hệ thống sẽ hỏi mật khẩu macOS.';
  if(!confirm(`Gỡ cài đặt ${picked.length} ứng dụng${leftovers?' kèm dữ liệu thừa':''}?\n\n${names}\n\n${how}`)) return;
  await api('/api/apps/uninstall', {method:'POST', body: JSON.stringify({ids: picked.map(a=>a.id), leftovers})});
  poll();
}

async function refresh(){
  state = await api('/api/state');
  render();
  if(state.apps_rev !== appsData.rev && !state.busy) await fetchApps();
}
document.addEventListener('DOMContentLoaded', ()=>{
  document.getElementById('appsLeftovers').addEventListener('change', renderAppsFooter);
});

async function scan(mode){
  await api('/api/scan', {method:'POST', body: JSON.stringify({mode: mode || 'quick'})});
  poll();
}

async function quickClean(){
  if(!confirm('Dọn nhanh: quét mục an toàn rồi xóa bằng quyền Quản trị.\\nMáy sẽ hỏi quyền Quản trị một lần (mật khẩu macOS / UAC Windows).\\nKhông hoàn tác được. Tiếp tục?')) return;
  await api('/api/quick_clean', {method:'POST', body:'{}'});
  poll();
}

async function measurePerf(){
  await api('/api/perf', {method:'POST', body:'{}'});
  poll();
}

async function clean(){
  const keys = Object.entries(state.results||{}).filter(([,v])=>v.selected).map(([k])=>k);
  if(!keys.length) return;
  if(!confirm('Dọn với quyền Quản trị cao nhất.\\nMáy sẽ hỏi quyền Quản trị (mật khẩu macOS / UAC Windows).\\nThao tác không hoàn tác được. Tiếp tục?')) return;
  await api('/api/clean', {method:'POST', body: JSON.stringify({keys, use_admin: true})});
  poll();
}

async function cleanAdmin(){
  if(!confirm('Máy sẽ hỏi quyền Quản trị để xóa các đường dẫn còn lỗi.\nTiếp tục?')) return;
  await api('/api/clean_admin', {method:'POST', body:'{}'});
  poll();
}

async function checkUpdate(){
  const res = await api('/api/update/check', {method:'POST', body:'{}'});
  await refresh();
  if(res && res.available){
    alert(`Có bản mới v${res.latest}`);
  } else if(res && res.latest){
    alert(`Bạn đang dùng bản mới nhất (v${res.current || state.version}).`);
  } else {
    alert(res && res.error ? res.error : 'Không kiểm tra được cập nhật.');
  }
}

async function applyUpdate(){
  if(!confirm('Cài bản mới và khởi động lại CleanMac?')) return;
  await api('/api/update/apply', {method:'POST', body:'{}'});
  poll();
  setTimeout(()=>alert('Nếu trình duyệt không tự tải lại, hãy mở lại CleanMac (Applications / Start Menu).'), 2500);
}

async function toggle(key, selected){
  await api('/api/select', {method:'POST', body: JSON.stringify({key, selected})});
  await refresh();
}
async function selectSafe(){ await api('/api/select_safe', {method:'POST', body:'{}'}); await refresh(); }
async function deselectAll(){ await api('/api/deselect', {method:'POST', body:'{}'}); await refresh(); }

let timer=null;
function poll(){
  if(timer) clearInterval(timer);
  timer = setInterval(async ()=>{
    await refresh();
    if(!state.busy){ clearInterval(timer); timer=null; }
  }, 700);
  refresh();
}
refresh();
</script>
</body>
</html>
"""


class Handler(BaseHTTPRequestHandler):
    def log_message(self, fmt: str, *args) -> None:
        pass

    def _json(self, payload: object, code: int = 200) -> None:
        data = json.dumps(payload, ensure_ascii=False).encode("utf-8")
        self.send_response(code)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(data)))
        self.end_headers()
        self.wfile.write(data)

    def _html(self, html: str) -> None:
        data = html.encode("utf-8")
        self.send_response(200)
        self.send_header("Content-Type", "text/html; charset=utf-8")
        self.send_header("Content-Length", str(len(data)))
        self.end_headers()
        self.wfile.write(data)

    def _read_json(self) -> dict:
        length = int(self.headers.get("Content-Length") or 0)
        if length <= 0:
            return {}
        raw = self.rfile.read(length)
        try:
            return json.loads(raw.decode("utf-8") or "{}")
        except json.JSONDecodeError:
            return {}

    def do_GET(self) -> None:  # noqa: N802
        path = urlparse(self.path).path
        if path in ("/", "/index.html"):
            self._html(HTML_PAGE)
            return
        if path == "/api/state":
            with STATE_LOCK:
                results = dict(STATE["results"])  # type: ignore[arg-type]
                payload = {
                    "status": STATE["status"],
                    "busy": STATE["busy"],
                    "results": results,
                    "last_freed": STATE["last_freed"],
                    "error": STATE["error"],
                    "failed_paths": list(STATE.get("failed_paths") or []),  # type: ignore[arg-type]
                    "deep_mode": STATE["deep_mode"],
                    "scan_mode": STATE.get("scan_mode", "quick"),
                    "version": STATE.get("version", APP_VERSION),
                    "update": dict(STATE.get("update") or {}),  # type: ignore[arg-type]
                    "disk": disk_snapshot("/"),
                    "perf": STATE.get("perf"),
                    "apps_rev": STATE.get("apps_rev", 0),
                    "categories": [
                        {
                            "key": c.key,
                            "title": c.title,
                            "subtitle": c.subtitle,
                            "safe": c.safe,
                            "special": c.special,
                            "deep": c.deep,
                            "system": c.system,
                            "apps": c.apps,
                            "informational": c.informational,
                        }
                        for c in CATEGORIES
                    ],
                }
            self._json(payload)
            return
        if path == "/api/apps":
            with STATE_LOCK:
                apps = [
                    {k: v for k, v in a.items() if k not in {"uninstall", "quiet_uninstall"}}
                    for a in (STATE.get("apps") or [])  # type: ignore[union-attr]
                ]
                payload = {
                    "apps": apps,
                    "scanned": STATE.get("apps_scanned", False),
                    "rev": STATE.get("apps_rev", 0),
                    "platform": "windows" if IS_WINDOWS else "mac",
                }
            self._json(payload)
            return
        self._json({"error": "not found"}, 404)

    def do_POST(self) -> None:  # noqa: N802
        path = urlparse(self.path).path
        body = self._read_json()

        if path in ("/api/apps/scan", "/api/apps/uninstall"):
            ids = [str(i) for i in (body.get("ids") or []) if i]
            if path == "/api/apps/uninstall" and not ids:
                self._json({"ok": False, "error": "Chưa chọn ứng dụng"}, 400)
                return
            with STATE_LOCK:
                if STATE["busy"]:
                    self._json({"ok": False, "error": "busy"}, 409)
                    return
                STATE["busy"] = True
            if path == "/api/apps/scan":
                threading.Thread(target=scan_installed_apps, daemon=True).start()
            else:
                leftovers = body.get("leftovers", True) is not False
                threading.Thread(target=uninstall_apps, args=(ids, leftovers), daemon=True).start()
            self._json({"ok": True})
            return

        if path == "/api/scan":
            mode = body.get("mode") or ("deep" if body.get("deep") else "quick")
            if mode not in {"quick", "deep", "system", "apps"}:
                mode = "quick"
            with STATE_LOCK:
                if STATE["busy"]:
                    self._json({"ok": False, "error": "busy"}, 409)
                    return
            threading.Thread(target=scan_all, kwargs={"mode": mode}, daemon=True).start()
            self._json({"ok": True, "mode": mode})
            return

        if path == "/api/quick_clean":
            with STATE_LOCK:
                if STATE["busy"]:
                    self._json({"ok": False, "error": "busy"}, 409)
                    return
            threading.Thread(target=quick_clean, daemon=True).start()
            self._json({"ok": True})
            return

        if path == "/api/perf":
            with STATE_LOCK:
                if STATE["busy"]:
                    self._json({"ok": False, "error": "busy"}, 409)
                    return
            threading.Thread(target=measure_perf_into_state, daemon=True).start()
            self._json({"ok": True})
            return

        if path == "/api/clean":
            keys = body.get("keys") or []
            if not isinstance(keys, list) or not keys:
                self._json({"ok": False, "error": "no keys"}, 400)
                return
            # Always elevated — ignore client flag if false
            with STATE_LOCK:
                if STATE["busy"]:
                    self._json({"ok": False, "error": "busy"}, 409)
                    return
            threading.Thread(
                target=clean_selected,
                args=(list(keys),),
                kwargs={"use_admin": True},
                daemon=True,
            ).start()
            self._json({"ok": True, "use_admin": True})
            return

        if path == "/api/clean_admin":
            with STATE_LOCK:
                if STATE["busy"]:
                    self._json({"ok": False, "error": "busy"}, 409)
                    return
                failed = list(STATE.get("failed_paths") or [])  # type: ignore[arg-type]
            if not failed:
                self._json({"ok": False, "error": "no failed paths"}, 400)
                return
            threading.Thread(target=clean_failed_with_admin, daemon=True).start()
            self._json({"ok": True, "count": len(failed)})
            return

        if path == "/api/update/check":
            info = check_for_updates()
            self._json({"ok": True, **info})
            return

        if path == "/api/update/apply":
            with STATE_LOCK:
                if STATE["busy"]:
                    self._json({"ok": False, "error": "busy"}, 409)
                    return
            threading.Thread(target=apply_update, daemon=True).start()
            self._json({"ok": True})
            return

        if path == "/api/select":
            key = body.get("key")
            selected = bool(body.get("selected"))
            with STATE_LOCK:
                results = STATE["results"]
                if isinstance(results, dict) and key in results:
                    item = dict(results[key])  # type: ignore[index]
                    item["selected"] = selected
                    results[key] = item  # type: ignore[index]
            self._json({"ok": True})
            return

        if path == "/api/select_safe":
            with STATE_LOCK:
                results = STATE["results"]
                if isinstance(results, dict):
                    safe_keys = {c.key for c in CATEGORIES if c.safe}
                    for key, item in list(results.items()):
                        row = dict(item)  # type: ignore[arg-type]
                        row["selected"] = bool(key in safe_keys and int(row.get("bytes") or 0) > 0)
                        results[key] = row  # type: ignore[index]
            self._json({"ok": True})
            return

        if path == "/api/deselect":
            with STATE_LOCK:
                results = STATE["results"]
                if isinstance(results, dict):
                    for key, item in list(results.items()):
                        row = dict(item)  # type: ignore[arg-type]
                        row["selected"] = False
                        results[key] = row  # type: ignore[index]
            self._json({"ok": True})
            return

        self._json({"error": "not found"}, 404)


def _free_port(port: int) -> None:
    """Best-effort: stop a previous CleanMac listener on the same port."""
    if IS_WINDOWS:
        try:
            out = subprocess.run(
                ["netstat", "-ano", "-p", "TCP"],
                capture_output=True,
                text=True,
                timeout=10,
                creationflags=_win_no_window(),
            )
            pids = set()
            for line in (out.stdout or "").splitlines():
                cols = line.split()
                if len(cols) >= 5 and cols[1].endswith(f":{port}") and cols[3].upper() == "LISTENING":
                    pids.add(cols[4])
            for pid in pids:
                if pid.isdigit() and int(pid) != os.getpid():
                    subprocess.run(
                        ["taskkill", "/PID", pid, "/F"],
                        capture_output=True,
                        timeout=10,
                        creationflags=_win_no_window(),
                    )
            if pids:
                time.sleep(0.4)
        except (subprocess.SubprocessError, OSError):
            pass
        return
    try:
        out = subprocess.run(
            ["lsof", f"-tiTCP:{port}", "-sTCP:LISTEN"],
            capture_output=True,
            text=True,
            timeout=5,
        )
        for pid in (out.stdout or "").split():
            try:
                os.kill(int(pid), 15)
            except (ValueError, OSError, ProcessLookupError):
                continue
        if out.stdout.strip():
            import time as _time

            _time.sleep(0.4)
    except (subprocess.SubprocessError, OSError):
        pass


def main() -> None:
    ensure_app_support()
    # Ensure channel points at local publish feed for this machine
    channel = load_channel()
    if not channel.get("feeds"):
        channel["feeds"] = [str(p) for p in DEFAULT_LOCAL_FEEDS]
        channel.setdefault("auto_check", True)
        channel.setdefault("auto_apply", True)
        save_channel(channel)

    # Nhận diện chip sớm (chưa đo điểm) để UI hiện cấu hình NSX
    try:
        info = detect_chip_info()
        spec = _chip_spec_for(str(info.get("chip") or ""))
        with STATE_LOCK:
            STATE["perf"] = {
                **info,
                "cores_published": spec.get("cores_label") or info.get("cores_label"),
                "max_ghz": spec.get("max_ghz"),
                "vendor_note": spec.get("vendor_note") or "",
                "micro_score": None,
                "micro_expect": spec.get("micro_expect"),
                "percent": None,
                "gb6_multi_ref": spec.get("gb6_multi"),
                "gb6_single_ref": spec.get("gb6_single"),
                "gb6_multi_est": None,
                "verdict": "Chưa đo điểm",
                "verdict_level": "ok",
            }
    except Exception:
        pass

    ThreadingHTTPServer.allow_reuse_address = True
    _free_port(PORT)
    try:
        server = ThreadingHTTPServer((HOST, PORT), Handler)
    except OSError:
        _free_port(PORT)
        server = ThreadingHTTPServer((HOST, PORT), Handler)

    url = f"http://{HOST}:{PORT}/"
    print(f"CleanMac v{APP_VERSION} — {url}")
    if IS_WINDOWS:
        print("Giữ cửa sổ này mở trong khi dùng. Đóng cửa sổ = tắt CleanMac.")
    else:
        print("Giữ app mở trên Dock trong khi dùng. Đóng app = tắt server.")
    threading.Timer(0.6, lambda: webbrowser.open(url)).start()
    # Auto check / apply updates shortly after launch
    threading.Timer(2.0, auto_update_worker).start()
    # Đo hiệu năng nền sau khi mở UI
    threading.Timer(1.2, measure_perf_into_state).start()
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        print("\nĐã tắt CleanMac.")
    finally:
        server.server_close()


def _run_newer_override() -> bool:
    """CleanMac.exe: chạy bản CleanMac.py mới hơn đã tải về Application Support."""
    if not IS_FROZEN or os.environ.get("CLEANMAC_OVERRIDE"):
        return False
    override = APP_SUPPORT / "CleanMac.py"
    try:
        m = re.search(r'APP_VERSION\s*=\s*"([^"]+)"', override.read_text(encoding="utf-8"))
    except OSError:
        return False
    if not m or not version_newer(m.group(1), APP_VERSION):
        return False
    import runpy

    os.environ["CLEANMAC_OVERRIDE"] = "1"
    runpy.run_path(str(override), run_name="__main__")
    return True


if __name__ == "__main__":
    if IS_WINDOWS:
        for stream in (sys.stdout, sys.stderr):
            try:
                stream.reconfigure(encoding="utf-8", errors="replace")  # type: ignore[union-attr]
            except Exception:  # noqa: BLE001
                pass
    if not _run_newer_override():
        main()
