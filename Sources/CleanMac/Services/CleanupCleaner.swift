import Foundation

struct CleanResult: Sendable {
    var freedBytes: Int64
    var deletedFiles: Int
    var failedPaths: [String]
}

actor CleanupCleaner {
    private let fileManager = FileManager.default

    func clean(items: [CleanupItem], progress: @Sendable @escaping (String) -> Void) async -> CleanResult {
        var freed: Int64 = 0
        var deleted = 0
        var failed: [String] = []

        for item in items where item.isSelected && item.byteCount > 0 {
            progress(item.kind.title)

            for path in item.kind.searchPaths {
                guard fileManager.fileExists(atPath: path.path) else { continue }

                if item.kind == .dockerCache {
                    // Don't wipe Docker data directory blindly — run prune if docker exists
                    let prune = await pruneDocker()
                    freed += prune.freedBytes
                    deleted += prune.deletedFiles
                    failed.append(contentsOf: prune.failedPaths)
                    continue
                }

                if item.kind == .systemUpdates {
                    // Giữ thư mục gốc Updates/Caches; chỉ xóa gói đã tải
                    let keepRoot = ["Updates", "Caches", "HTTPStorages", "SplunkHistory"].contains(path.lastPathComponent)
                        || path.path.hasSuffix("Software Updates")
                    if keepRoot {
                        let skip: Set<String> = path.lastPathComponent == "Updates"
                            ? ["index.plist", "ProductMetadata.plist"]
                            : []
                        let result = clearContents(of: path, keepRoot: true, skipping: skip)
                        freed += result.freedBytes
                        deleted += result.deletedFiles
                        failed.append(contentsOf: result.failedPaths)
                    } else {
                        let sizeBefore = allocatedSize(of: path)
                        do {
                            try fileManager.removeItem(at: path)
                            freed += sizeBefore
                            deleted += 1
                        } catch {
                            failed.append(path.path)
                        }
                    }
                    continue
                }

                let skip = item.kind == .userCaches ? protectedCacheNames : []
                let result = clearContents(of: path, keepRoot: true, skipping: skip)
                freed += result.freedBytes
                deleted += result.deletedFiles
                failed.append(contentsOf: result.failedPaths)
            }

            await Task.yield()
        }

        return CleanResult(freedBytes: freed, deletedFiles: deleted, failedPaths: failed)
    }

    private var protectedCacheNames: Set<String> {
        [
            "CloudKit",
            "com.apple.accountsd",
            "com.apple.Safari",
            "FamilyCircle",
            "Homebrew",
            "pip",
            "Yarn"
        ]
    }

    private func clearContents(of url: URL, keepRoot: Bool, skipping: Set<String> = []) -> CleanResult {
        var freed: Int64 = 0
        var deleted = 0
        var failed: [String] = []

        guard let children = try? fileManager.contentsOfDirectory(
            at: url,
            includingPropertiesForKeys: [.isDirectoryKey, .totalFileAllocatedSizeKey, .fileSizeKey],
            options: []
        ) else {
            return CleanResult(freedBytes: 0, deletedFiles: 0, failedPaths: [url.path])
        }

        for child in children {
            if skipping.contains(child.lastPathComponent) {
                continue
            }

            let sizeBefore = allocatedSize(of: child)

            do {
                try fileManager.removeItem(at: child)
                freed += sizeBefore
                deleted += 1
            } catch {
                // If directory removal fails, try recursive best-effort
                let nested = clearContents(of: child, keepRoot: false, skipping: [])
                freed += nested.freedBytes
                deleted += nested.deletedFiles
                if nested.freedBytes == 0 {
                    failed.append(child.path)
                }
            }
        }

        if !keepRoot {
            try? fileManager.removeItem(at: url)
        }

        return CleanResult(freedBytes: freed, deletedFiles: deleted, failedPaths: failed)
    }

    private func allocatedSize(of url: URL) -> Int64 {
        guard let enumerator = fileManager.enumerator(
            at: url,
            includingPropertiesForKeys: [.isRegularFileKey, .totalFileAllocatedSizeKey, .fileSizeKey],
            options: [.skipsPackageDescendants]
        ) else {
            return 0
        }

        var total: Int64 = 0
        for case let fileURL as URL in enumerator {
            guard let values = try? fileURL.resourceValues(forKeys: [
                .isRegularFileKey,
                .totalFileAllocatedSizeKey,
                .fileSizeKey
            ]), values.isRegularFile == true else { continue }
            total += Int64(values.totalFileAllocatedSize ?? values.fileSize ?? 0)
        }

        // Also count the item itself if it's a file
        if let values = try? url.resourceValues(forKeys: [.isRegularFileKey, .totalFileAllocatedSizeKey, .fileSizeKey]),
           values.isRegularFile == true {
            total += Int64(values.totalFileAllocatedSize ?? values.fileSize ?? 0)
        }

        return total
    }

    private func pruneDocker() async -> CleanResult {
        let docker = URL(fileURLWithPath: "/usr/local/bin/docker")
        let brewDocker = URL(fileURLWithPath: "/opt/homebrew/bin/docker")
        let binary = fileManager.isExecutableFile(atPath: brewDocker.path) ? brewDocker
            : fileManager.isExecutableFile(atPath: docker.path) ? docker
            : nil

        guard let binary else {
            return CleanResult(freedBytes: 0, deletedFiles: 0, failedPaths: ["Docker CLI không tìm thấy"])
        }

        let process = Process()
        process.executableURL = binary
        process.arguments = ["system", "prune", "-af"]
        let pipe = Pipe()
        process.standardOutput = pipe
        process.standardError = pipe

        do {
            try process.run()
            process.waitUntilExit()
            // Docker doesn't easily report bytes; leave as 0 and rely on rescan
            return CleanResult(freedBytes: 0, deletedFiles: process.terminationStatus == 0 ? 1 : 0, failedPaths: [])
        } catch {
            return CleanResult(freedBytes: 0, deletedFiles: 0, failedPaths: [error.localizedDescription])
        }
    }
}
