import Foundation

actor CleanupScanner {
    private let fileManager = FileManager.default

    func scanAll(progress: @Sendable @escaping (String) -> Void) async -> [CleanupItem] {
        var items: [CleanupItem] = []

        for kind in CleanupKind.allCases {
            progress(kind.title)
            let result = measure(kind: kind)
            items.append(result)
            // Yield so UI can update between categories
            await Task.yield()
        }

        return items.sorted { $0.byteCount > $1.byteCount }
    }

    private func measure(kind: CleanupKind) -> CleanupItem {
        var totalBytes: Int64 = 0
        var totalFiles = 0
        var found = false

        for path in kind.searchPaths {
            guard fileManager.fileExists(atPath: path.path) else { continue }
            found = true

            if kind == .dockerCache {
                // Avoid deep scan of huge Docker VM; estimate folder size shallowly
                let size = directorySize(at: path, maxDepth: 3, skipping: [])
                totalBytes += size.bytes
                totalFiles += size.files
            } else if kind == .systemUpdates {
                // Chỉ đo payload trong /Library/Updates, bỏ metadata nhỏ
                if path.lastPathComponent == "Updates",
                   path.path == "/Library/Updates",
                   let children = try? fileManager.contentsOfDirectory(
                       at: path,
                       includingPropertiesForKeys: nil,
                       options: []
                   ) {
                    for child in children where !["index.plist", "ProductMetadata.plist"].contains(child.lastPathComponent) {
                        let size = directorySize(at: child, maxDepth: nil, skipping: [])
                        totalBytes += size.bytes
                        totalFiles += size.files
                    }
                } else {
                    let size = directorySize(at: path, maxDepth: nil, skipping: [])
                    totalBytes += size.bytes
                    totalFiles += size.files
                }
            } else if kind == .userCaches {
                // Avoid double-counting categories that have their own rows
                let skip: Set<String> = [
                    "Homebrew",
                    "pip",
                    "Yarn",
                    "com.apple.Safari",
                    "CloudKit",
                    "com.apple.accountsd",
                    "FamilyCircle"
                ]
                let size = directorySize(at: path, maxDepth: nil, skipping: skip)
                totalBytes += size.bytes
                totalFiles += size.files
            } else {
                let size = directorySize(at: path, maxDepth: nil, skipping: [])
                totalBytes += size.bytes
                totalFiles += size.files
            }
        }

        return CleanupItem(
            kind: kind,
            byteCount: totalBytes,
            fileCount: totalFiles,
            isSelected: found && kind.isSafeByDefault && totalBytes > 0,
            exists: found
        )
    }

    private func directorySize(at url: URL, maxDepth: Int?, skipping: Set<String>) -> (bytes: Int64, files: Int) {
        var bytes: Int64 = 0
        var files = 0

        // Top-level skip for Library/Caches children
        if !skipping.isEmpty,
           let children = try? fileManager.contentsOfDirectory(
               at: url,
               includingPropertiesForKeys: [.isDirectoryKey],
               options: [.skipsHiddenFiles]
           ) {
            for child in children {
                if skipping.contains(child.lastPathComponent) { continue }
                let nested = directorySize(at: child, maxDepth: maxDepth, skipping: [])
                bytes += nested.bytes
                files += nested.files
            }
            return (bytes, files)
        }

        guard let enumerator = fileManager.enumerator(
            at: url,
            includingPropertiesForKeys: [.isRegularFileKey, .totalFileAllocatedSizeKey, .fileSizeKey, .isDirectoryKey],
            options: [.skipsHiddenFiles, .skipsPackageDescendants]
        ) else {
            return (0, 0)
        }

        let rootDepth = url.pathComponents.count

        for case let fileURL as URL in enumerator {
            if let maxDepth {
                let depth = fileURL.pathComponents.count - rootDepth
                if depth > maxDepth {
                    enumerator.skipDescendants()
                    continue
                }
            }

            do {
                let values = try fileURL.resourceValues(forKeys: [
                    .isRegularFileKey,
                    .totalFileAllocatedSizeKey,
                    .fileSizeKey
                ])

                guard values.isRegularFile == true else { continue }
                let size = Int64(values.totalFileAllocatedSize ?? values.fileSize ?? 0)
                bytes += size
                files += 1
            } catch {
                continue
            }
        }

        return (bytes, files)
    }
}
