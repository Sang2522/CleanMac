import SwiftUI

struct ContentView: View {
    @StateObject private var model = CleanerViewModel()

    var body: some View {
        ZStack {
            BackgroundView()

            VStack(spacing: 0) {
                HeaderBar(model: model)
                    .padding(.horizontal, 24)
                    .padding(.top, 20)
                    .padding(.bottom, 16)

                DiskOverviewCard(disk: model.disk, junkBytes: model.totalJunkBytes)
                    .padding(.horizontal, 24)
                    .padding(.bottom, 16)

                CategoryList(model: model)
                    .padding(.horizontal, 24)

                FooterBar(model: model)
                    .padding(.horizontal, 24)
                    .padding(.vertical, 18)
            }
        }
        .frame(minWidth: 780, minHeight: 620)
        .onAppear { model.refreshDisk() }
    }
}

private struct BackgroundView: View {
    var body: some View {
        LinearGradient(
            colors: [
                Color(red: 0.07, green: 0.09, blue: 0.12),
                Color(red: 0.10, green: 0.14, blue: 0.16),
                Color(red: 0.06, green: 0.10, blue: 0.11)
            ],
            startPoint: .topLeading,
            endPoint: .bottomTrailing
        )
        .ignoresSafeArea()
        .overlay {
            Circle()
                .fill(Color(red: 0.20, green: 0.72, blue: 0.62).opacity(0.12))
                .frame(width: 360, height: 360)
                .blur(radius: 80)
                .offset(x: 280, y: -220)
        }
        .overlay {
            Circle()
                .fill(Color(red: 0.15, green: 0.45, blue: 0.55).opacity(0.18))
                .frame(width: 280, height: 280)
                .blur(radius: 70)
                .offset(x: -300, y: 260)
        }
    }
}

private struct HeaderBar: View {
    @ObservedObject var model: CleanerViewModel

    var body: some View {
        HStack(alignment: .center) {
            VStack(alignment: .leading, spacing: 4) {
                Text("CleanMac")
                    .font(.system(size: 28, weight: .bold, design: .rounded))
                    .foregroundStyle(.white)

                Text(model.statusText)
                    .font(.system(size: 13, weight: .medium))
                    .foregroundStyle(Color.white.opacity(0.55))
                    .lineLimit(1)
            }

            Spacer()

            if model.isScanning || model.isCleaning {
                ProgressView()
                    .controlSize(.small)
                    .padding(.trailing, 8)
            }

            Button {
                model.scan()
            } label: {
                Label(model.isScanning ? "Đang quét..." : "Quét máy", systemImage: "magnifyingglass")
                    .font(.system(size: 13, weight: .semibold))
                    .padding(.horizontal, 14)
                    .padding(.vertical, 9)
            }
            .buttonStyle(AccentButtonStyle(filled: false))
            .disabled(model.isScanning || model.isCleaning)
        }
    }
}

private struct DiskOverviewCard: View {
    let disk: DiskSnapshot
    let junkBytes: Int64

    var body: some View {
        HStack(spacing: 20) {
            ZStack {
                Circle()
                    .stroke(Color.white.opacity(0.08), lineWidth: 10)

                Circle()
                    .trim(from: 0, to: disk.usedFraction)
                    .stroke(
                        AngularGradient(
                            colors: [
                                Color(red: 0.20, green: 0.80, blue: 0.68),
                                Color(red: 0.95, green: 0.72, blue: 0.28),
                                Color(red: 0.92, green: 0.35, blue: 0.30)
                            ],
                            center: .center
                        ),
                        style: StrokeStyle(lineWidth: 10, lineCap: .round)
                    )
                    .rotationEffect(.degrees(-90))
                    .animation(.easeInOut(duration: 0.6), value: disk.usedFraction)

                VStack(spacing: 2) {
                    Text("\(Int(disk.usedFraction * 100))%")
                        .font(.system(size: 22, weight: .bold, design: .rounded))
                        .foregroundStyle(.white)
                    Text("đã dùng")
                        .font(.system(size: 11, weight: .medium))
                        .foregroundStyle(Color.white.opacity(0.45))
                }
            }
            .frame(width: 110, height: 110)

            VStack(alignment: .leading, spacing: 12) {
                Text("Ổ đĩa hệ thống")
                    .font(.system(size: 15, weight: .semibold))
                    .foregroundStyle(.white)

                HStack(spacing: 24) {
                    Metric(title: "Còn trống", value: disk.freeFormatted)
                    Metric(title: "Đã dùng", value: disk.usedFormatted)
                    Metric(title: "Tổng", value: disk.totalFormatted)
                    Metric(
                        title: "Rác phát hiện",
                        value: ByteCountFormatter.string(fromByteCount: junkBytes, countStyle: .file)
                    )
                }
            }

            Spacer(minLength: 0)
        }
        .padding(20)
        .background(
            RoundedRectangle(cornerRadius: 18, style: .continuous)
                .fill(Color.white.opacity(0.05))
                .overlay(
                    RoundedRectangle(cornerRadius: 18, style: .continuous)
                        .stroke(Color.white.opacity(0.08), lineWidth: 1)
                )
        )
    }
}

private struct Metric: View {
    let title: String
    let value: String

    var body: some View {
        VStack(alignment: .leading, spacing: 4) {
            Text(title)
                .font(.system(size: 11, weight: .medium))
                .foregroundStyle(Color.white.opacity(0.45))
            Text(value)
                .font(.system(size: 15, weight: .semibold, design: .rounded))
                .foregroundStyle(.white)
        }
    }
}

private struct CategoryList: View {
    @ObservedObject var model: CleanerViewModel

    var body: some View {
        VStack(alignment: .leading, spacing: 10) {
            HStack {
                Text("Danh mục dọn dẹp")
                    .font(.system(size: 14, weight: .semibold))
                    .foregroundStyle(Color.white.opacity(0.8))

                Spacer()

                Button("Chọn an toàn") { model.selectAllSafe() }
                    .buttonStyle(.plain)
                    .font(.system(size: 12, weight: .medium))
                    .foregroundStyle(Color(red: 0.35, green: 0.85, blue: 0.72))
                    .disabled(model.items.isEmpty || model.isScanning || model.isCleaning)

                Text("·")
                    .foregroundStyle(Color.white.opacity(0.3))

                Button("Bỏ chọn") { model.deselectAll() }
                    .buttonStyle(.plain)
                    .font(.system(size: 12, weight: .medium))
                    .foregroundStyle(Color.white.opacity(0.55))
                    .disabled(model.items.isEmpty || model.isScanning || model.isCleaning)
            }

            if model.items.isEmpty {
                EmptyScanState(isBusy: model.isScanning)
            } else {
                ScrollView {
                    LazyVStack(spacing: 8) {
                        ForEach(model.items) { item in
                            CategoryRow(item: item) {
                                model.toggleSelection(for: item.id)
                            }
                            .disabled(model.isScanning || model.isCleaning)
                        }
                    }
                    .padding(.bottom, 4)
                }
            }

            if let error = model.errorMessage {
                Text(error)
                    .font(.system(size: 12))
                    .foregroundStyle(Color.orange.opacity(0.9))
                    .padding(.top, 4)
            }
        }
        .frame(maxHeight: .infinity, alignment: .top)
    }
}

private struct EmptyScanState: View {
    let isBusy: Bool

    var body: some View {
        VStack(spacing: 12) {
            Image(systemName: isBusy ? "hourglass" : "sparkles")
                .font(.system(size: 28, weight: .light))
                .foregroundStyle(Color(red: 0.35, green: 0.85, blue: 0.72))
            Text(isBusy ? "Đang quét cache và file rác..." : "Nhấn “Quét máy” để tìm file rác, cache hệ thống và cache công cụ lập trình.")
                .font(.system(size: 13))
                .foregroundStyle(Color.white.opacity(0.55))
                .multilineTextAlignment(.center)
                .frame(maxWidth: 420)
        }
        .frame(maxWidth: .infinity, minHeight: 260)
        .background(
            RoundedRectangle(cornerRadius: 16, style: .continuous)
                .strokeBorder(style: StrokeStyle(lineWidth: 1, dash: [6]))
                .foregroundStyle(Color.white.opacity(0.12))
        )
    }
}

private struct CategoryRow: View {
    let item: CleanupItem
    let onToggle: () -> Void

    var body: some View {
        Button(action: onToggle) {
            HStack(spacing: 14) {
                Image(systemName: item.isSelected ? "checkmark.circle.fill" : "circle")
                    .font(.system(size: 18))
                    .foregroundStyle(
                        item.isSelected
                            ? Color(red: 0.30, green: 0.85, blue: 0.70)
                            : Color.white.opacity(0.25)
                    )

                ZStack {
                    RoundedRectangle(cornerRadius: 10, style: .continuous)
                        .fill(Color.white.opacity(0.06))
                        .frame(width: 36, height: 36)
                    Image(systemName: item.kind.systemImage)
                        .font(.system(size: 14, weight: .semibold))
                        .foregroundStyle(Color(red: 0.45, green: 0.88, blue: 0.78))
                }

                VStack(alignment: .leading, spacing: 2) {
                    HStack(spacing: 8) {
                        Text(item.kind.title)
                            .font(.system(size: 13, weight: .semibold))
                            .foregroundStyle(.white)

                        if !item.kind.isSafeByDefault {
                            Text("CẨN THẬN")
                                .font(.system(size: 9, weight: .bold))
                                .padding(.horizontal, 6)
                                .padding(.vertical, 2)
                                .background(Color.orange.opacity(0.2))
                                .foregroundStyle(Color.orange)
                                .clipShape(Capsule())
                        }
                    }

                    Text(item.kind.subtitle)
                        .font(.system(size: 11))
                        .foregroundStyle(Color.white.opacity(0.45))
                        .lineLimit(1)
                }

                Spacer()

                VStack(alignment: .trailing, spacing: 2) {
                    Text(item.formattedSize)
                        .font(.system(size: 13, weight: .semibold, design: .rounded))
                        .foregroundStyle(.white)
                    Text("\(item.fileCount) mục")
                        .font(.system(size: 11))
                        .foregroundStyle(Color.white.opacity(0.4))
                }
            }
            .padding(.horizontal, 14)
            .padding(.vertical, 12)
            .background(
                RoundedRectangle(cornerRadius: 14, style: .continuous)
                    .fill(item.isSelected ? Color.white.opacity(0.07) : Color.white.opacity(0.035))
                    .overlay(
                        RoundedRectangle(cornerRadius: 14, style: .continuous)
                            .stroke(
                                item.isSelected
                                    ? Color(red: 0.30, green: 0.85, blue: 0.70).opacity(0.35)
                                    : Color.white.opacity(0.06),
                                lineWidth: 1
                            )
                    )
            )
        }
        .buttonStyle(.plain)
        .opacity(item.byteCount == 0 ? 0.45 : 1)
        .disabled(item.byteCount == 0)
    }
}

private struct FooterBar: View {
    @ObservedObject var model: CleanerViewModel

    var body: some View {
        HStack(spacing: 16) {
            VStack(alignment: .leading, spacing: 3) {
                Text("Đã chọn \(model.selectedCount) danh mục")
                    .font(.system(size: 12, weight: .medium))
                    .foregroundStyle(Color.white.opacity(0.5))
                Text(ByteCountFormatter.string(fromByteCount: model.selectedBytes, countStyle: .file))
                    .font(.system(size: 20, weight: .bold, design: .rounded))
                    .foregroundStyle(.white)
            }

            Spacer()

            if model.lastFreedBytes > 0 {
                Text("Lần dọn gần nhất: +\(ByteCountFormatter.string(fromByteCount: model.lastFreedBytes, countStyle: .file)) trống")
                    .font(.system(size: 12, weight: .medium))
                    .foregroundStyle(Color(red: 0.35, green: 0.85, blue: 0.72))
                    .padding(.trailing, 8)
            }

            Button {
                model.cleanSelected()
            } label: {
                Label(
                    model.isCleaning ? "Đang dọn..." : "Dọn đã chọn",
                    systemImage: "trash.fill"
                )
                .font(.system(size: 13, weight: .semibold))
                .padding(.horizontal, 18)
                .padding(.vertical, 11)
            }
            .buttonStyle(AccentButtonStyle(filled: true))
            .disabled(!model.canClean)
        }
        .padding(16)
        .background(
            RoundedRectangle(cornerRadius: 16, style: .continuous)
                .fill(Color.black.opacity(0.28))
                .overlay(
                    RoundedRectangle(cornerRadius: 16, style: .continuous)
                        .stroke(Color.white.opacity(0.08), lineWidth: 1)
                )
        )
    }
}

private struct AccentButtonStyle: ButtonStyle {
    let filled: Bool

    func makeBody(configuration: Configuration) -> some View {
        configuration.label
            .foregroundStyle(filled ? Color(red: 0.05, green: 0.12, blue: 0.11) : Color.white)
            .background(
                RoundedRectangle(cornerRadius: 12, style: .continuous)
                    .fill(
                        filled
                            ? Color(red: 0.32, green: 0.88, blue: 0.74)
                            : Color.white.opacity(0.08)
                    )
            )
            .overlay(
                RoundedRectangle(cornerRadius: 12, style: .continuous)
                    .stroke(Color.white.opacity(filled ? 0 : 0.12), lineWidth: 1)
            )
            .opacity(configuration.isPressed ? 0.85 : 1)
            .scaleEffect(configuration.isPressed ? 0.98 : 1)
            .animation(.easeOut(duration: 0.12), value: configuration.isPressed)
    }
}

#Preview {
    ContentView()
}
