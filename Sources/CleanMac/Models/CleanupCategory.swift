import Foundation

enum CleanupKind: String, CaseIterable, Identifiable, Hashable {
    case userCaches
    case appLogs
    case temporaryFiles
    case trash
    case xcodeDerivedData
    case xcodeArchives
    case iosDeviceSupport
    case homebrewCache
    case npmCache
    case pipCache
    case yarnCache
    case dockerCache
    case mailDownloads
    case safariCache
    case systemUpdates

    var id: String { rawValue }

    var title: String {
        switch self {
        case .userCaches: return "Cache ứng dụng"
        case .appLogs: return "Log ứng dụng"
        case .temporaryFiles: return "File tạm"
        case .trash: return "Thùng rác"
        case .xcodeDerivedData: return "Xcode DerivedData"
        case .xcodeArchives: return "Xcode Archives"
        case .iosDeviceSupport: return "iOS Device Support"
        case .homebrewCache: return "Homebrew Cache"
        case .npmCache: return "npm Cache"
        case .pipCache: return "pip Cache"
        case .yarnCache: return "Yarn Cache"
        case .dockerCache: return "Docker Cache"
        case .mailDownloads: return "Mail Downloads"
        case .safariCache: return "Safari Cache"
        case .systemUpdates: return "Bản cập nhật đã tải"
        }
    }

    var subtitle: String {
        switch self {
        case .userCaches: return "Cache trong ~/Library/Caches"
        case .appLogs: return "Log cũ trong ~/Library/Logs"
        case .temporaryFiles: return "File tạm của người dùng"
        case .trash: return "Nội dung trong Thùng rác"
        case .xcodeDerivedData: return "Build cache Xcode (an toàn xóa)"
        case .xcodeArchives: return "Bản archive cũ của Xcode"
        case .iosDeviceSupport: return "Symbol thiết bị iOS cũ"
        case .homebrewCache: return "Gói đã tải của Homebrew"
        case .npmCache: return "Cache package npm"
        case .pipCache: return "Cache package pip"
        case .yarnCache: return "Cache package Yarn"
        case .dockerCache: return "Image/layer Docker không dùng"
        case .mailDownloads: return "Tệp đính kèm tải về của Mail"
        case .safariCache: return "Cache trình duyệt Safari"
        case .systemUpdates: return "Gói SU/CLT/OTA/IPSW tự tải còn sót"
        }
    }

    var systemImage: String {
        switch self {
        case .userCaches: return "internaldrive"
        case .appLogs: return "doc.text"
        case .temporaryFiles: return "clock.arrow.circlepath"
        case .trash: return "trash"
        case .xcodeDerivedData: return "hammer"
        case .xcodeArchives: return "shippingbox"
        case .iosDeviceSupport: return "iphone"
        case .homebrewCache: return "mug"
        case .npmCache: return "shippingbox.circle"
        case .pipCache: return "chevron.left.forwardslash.chevron.right"
        case .yarnCache: return "circle.hexagongrid"
        case .dockerCache: return "shippingbox.and.arrow.backward"
        case .mailDownloads: return "envelope"
        case .safariCache: return "safari"
        case .systemUpdates: return "arrow.down.app"
        }
    }

    var isSafeByDefault: Bool {
        switch self {
        case .xcodeArchives, .dockerCache:
            return false
        default:
            return true
        }
    }

    var searchPaths: [URL] {
        let home = FileManager.default.homeDirectoryForCurrentUser
        let library = home.appendingPathComponent("Library")

        switch self {
        case .userCaches:
            return [library.appendingPathComponent("Caches")]
        case .appLogs:
            return [library.appendingPathComponent("Logs")]
        case .temporaryFiles:
            return [
                FileManager.default.temporaryDirectory,
                home.appendingPathComponent("Library/Caches/TemporaryItems")
            ]
        case .trash:
            return [home.appendingPathComponent(".Trash")]
        case .xcodeDerivedData:
            return [library.appendingPathComponent("Developer/Xcode/DerivedData")]
        case .xcodeArchives:
            return [library.appendingPathComponent("Developer/Xcode/Archives")]
        case .iosDeviceSupport:
            return [library.appendingPathComponent("Developer/Xcode/iOS DeviceSupport")]
        case .homebrewCache:
            return [
                library.appendingPathComponent("Caches/Homebrew"),
                URL(fileURLWithPath: "/opt/homebrew/var/cache")
            ]
        case .npmCache:
            return [home.appendingPathComponent(".npm/_cacache")]
        case .pipCache:
            return [library.appendingPathComponent("Caches/pip")]
        case .yarnCache:
            return [
                library.appendingPathComponent("Caches/Yarn"),
                home.appendingPathComponent(".yarn/cache")
            ]
        case .dockerCache:
            return [library.appendingPathComponent("Containers/com.docker.docker/Data")]
        case .mailDownloads:
            return [library.appendingPathComponent("Containers/com.apple.mail/Data/Library/Mail Downloads")]
        case .safariCache:
            return [
                library.appendingPathComponent("Caches/com.apple.Safari"),
                library.appendingPathComponent("Safari/LocalStorage")
            ]
        case .systemUpdates:
            return [
                URL(fileURLWithPath: "/Library/Updates"),
                URL(fileURLWithPath: "/System/Volumes/Update/lastOTA"),
                URL(fileURLWithPath: "/private/var/db/softwareupdate/Library/Caches"),
                URL(fileURLWithPath: "/private/var/db/softwareupdate/Library/HTTPStorages"),
                URL(fileURLWithPath: "/private/var/db/softwareupdate/SplunkHistory"),
                library.appendingPathComponent("iTunes/iPhone Software Updates"),
                library.appendingPathComponent("iTunes/iPod Software Updates"),
                library.appendingPathComponent("Caches/com.apple.SoftwareUpdate")
            ]
        }
    }
}

struct CleanupItem: Identifiable, Hashable {
    let id = UUID()
    let kind: CleanupKind
    var byteCount: Int64
    var fileCount: Int
    var isSelected: Bool
    var exists: Bool

    var formattedSize: String {
        ByteCountFormatter.string(fromByteCount: byteCount, countStyle: .file)
    }
}

struct DiskSnapshot: Equatable {
    var totalBytes: Int64
    var freeBytes: Int64
    var usedBytes: Int64

    var usedFraction: Double {
        guard totalBytes > 0 else { return 0 }
        return Double(usedBytes) / Double(totalBytes)
    }

    var freeFormatted: String {
        ByteCountFormatter.string(fromByteCount: freeBytes, countStyle: .file)
    }

    var usedFormatted: String {
        ByteCountFormatter.string(fromByteCount: usedBytes, countStyle: .file)
    }

    var totalFormatted: String {
        ByteCountFormatter.string(fromByteCount: totalBytes, countStyle: .file)
    }
}
