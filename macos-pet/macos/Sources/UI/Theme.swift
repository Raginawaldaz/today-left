import SwiftUI
import AppKit

enum CreamTheme {
    static let cardBg = Color(red: 1.0, green: 0.992, blue: 0.972)
    static let headerBg = Color(red: 1.0, green: 0.968, blue: 0.905)
    static let surfaceBg = Color.white
    static let subtleBg = Color(red: 0.976, green: 0.953, blue: 0.914)
    static let border = Color(red: 0.918, green: 0.878, blue: 0.816)
    static let ink = Color(red: 0.24, green: 0.18, blue: 0.14)
    static let muted = Color(red: 0.55, green: 0.47, blue: 0.41)
    static let honey = Color(red: 0.94, green: 0.62, blue: 0.20)
    static let coral = Color(red: 0.91, green: 0.41, blue: 0.34)
    static let mint = Color(red: 0.28, green: 0.69, blue: 0.48)
    static let sky = Color(red: 0.31, green: 0.56, blue: 0.88)
    static let berry = Color(red: 0.59, green: 0.42, blue: 0.84)
}

enum SpriteLoader {
    private static var cache: [String: NSImage] = [:]

    static func image(named name: String) -> NSImage? {
        if let cached = cache[name] { return cached }
        if let url = Bundle.main.url(forResource: name, withExtension: "png"),
           let img = NSImage(contentsOf: url) {
            cache[name] = img
            return img
        }
        return nil
    }
}
