import SwiftUI

@main
struct CleanMacApp: App {
    var body: some Scene {
        WindowGroup {
            ContentView()
        }
        .windowStyle(.hiddenTitleBar)
        .defaultSize(width: 860, height: 680)
        .commands {
            CommandGroup(replacing: .newItem) {}
        }
    }
}
