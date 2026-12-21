import Foundation
import SwiftUI

@MainActor
final class CleanerViewModel: ObservableObject {
    @Published var disk = DiskInfo.snapshot()
    @Published var items: [CleanupItem] = []
    @Published var isScanning = false
    @Published var isCleaning = false
    @Published var statusText = "Sẵn sàng quét file rác và cache"
    @Published var lastFreedBytes: Int64 = 0
    @Published var lastDeletedFiles = 0
    @Published var errorMessage: String?

    private let scanner = CleanupScanner()
    private let cleaner = CleanupCleaner()

    var selectedBytes: Int64 {
        items.filter(\.isSelected).reduce(0) { $0 + $1.byteCount }
    }

    var selectedCount: Int {
        items.filter { $0.isSelected && $0.byteCount > 0 }.count
    }

    var totalJunkBytes: Int64 {
        items.reduce(0) { $0 + $1.byteCount }
    }

    var canClean: Bool {
        !isScanning && !isCleaning && selectedBytes > 0
    }

    func refreshDisk() {
        disk = DiskInfo.snapshot()
    }

    func toggleSelection(for id: UUID) {
        guard let index = items.firstIndex(where: { $0.id == id }) else { return }
        items[index].isSelected.toggle()
    }

    func selectAllSafe() {
        for index in items.indices {
            items[index].isSelected = items[index].exists
                && items[index].byteCount > 0
                && items[index].kind.isSafeByDefault
        }
    }

    func deselectAll() {
        for index in items.indices {
            items[index].isSelected = false
        }
    }

    func scan() {
        guard !isScanning, !isCleaning else { return }

        isScanning = true
        errorMessage = nil
        lastFreedBytes = 0
        statusText = "Đang quét..."
        refreshDisk()

        Task {
            let scanned = await scanner.scanAll { [weak self] name in
                Task { @MainActor in
                    self?.statusText = "Đang quét: \(name)"
                }
            }

            items = scanned.filter { $0.exists && $0.byteCount > 0 }
            if items.isEmpty {
                // Keep empty categories visible with zero for clarity after first scan
                items = scanned
            }

            refreshDisk()
            statusText = "Tìm thấy \(ByteCountFormatter.string(fromByteCount: totalJunkBytes, countStyle: .file)) có thể dọn"
            isScanning = false
        }
    }

    func cleanSelected() {
        guard canClean else { return }

        isCleaning = true
        errorMessage = nil
        statusText = "Đang dọn dẹp..."

        let targets = items.filter(\.isSelected)

        Task {
            let result = await cleaner.clean(items: targets) { [weak self] name in
                Task { @MainActor in
                    self?.statusText = "Đang xóa: \(name)"
                }
            }

            lastFreedBytes = result.freedBytes
            lastDeletedFiles = result.deletedFiles

            if !result.failedPaths.isEmpty {
                errorMessage = "Một số mục không xóa được (\(result.failedPaths.count)). Có thể do quyền hệ thống."
            }

            // Rescan to reflect reality
            let scanned = await scanner.scanAll { [weak self] name in
                Task { @MainActor in
                    self?.statusText = "Quét lại: \(name)"
                }
            }
            items = scanned.filter { $0.exists && $0.byteCount > 0 }
            if items.isEmpty { items = scanned }

            refreshDisk()

            let freedText = ByteCountFormatter.string(fromByteCount: max(result.freedBytes, 0), countStyle: .file)
            statusText = "Đã giải phóng khoảng \(freedText)"
            isCleaning = false
        }
    }
}
