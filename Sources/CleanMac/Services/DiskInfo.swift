import Foundation

enum DiskInfo {
    static func snapshot(for path: String = "/") -> DiskSnapshot {
        do {
            let values = try URL(fileURLWithPath: path).resourceValues(forKeys: [
                .volumeTotalCapacityKey,
                .volumeAvailableCapacityForImportantUsageKey,
                .volumeAvailableCapacityKey
            ])

            let total = Int64(values.volumeTotalCapacity ?? 0)
            let free = Int64(
                values.volumeAvailableCapacityForImportantUsage
                    ?? Int64(values.volumeAvailableCapacity ?? 0)
            )
            let used = max(total - free, 0)
            return DiskSnapshot(totalBytes: total, freeBytes: free, usedBytes: used)
        } catch {
            return DiskSnapshot(totalBytes: 0, freeBytes: 0, usedBytes: 0)
        }
    }
}
