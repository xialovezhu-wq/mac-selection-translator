// The production settings controller runs unchanged with no AppKit or voice service.
import CoreGraphics
import Foundation

struct SpeechVoice {
    let name, identifier, language, qualityName: String
    let recommended: Bool
}
func speechCatalog() -> [SpeechVoice] { [] }

typealias NSDeviceDescriptionKey = String
struct NSScreen {
    let id: Int
    let localizedName: String
    let visibleFrame: CGRect
    let titleBar: CGFloat
    var deviceDescription: [String: Any] { ["NSScreenNumber": NSNumber(value: id)] }

    static let screens = [
        NSScreen(id: 7, localizedName: "Main", visibleFrame: CGRect(x: 0, y: 0, width: 1920, height: 1000), titleBar: 28),
        NSScreen(id: 42, localizedName: "Left", visibleFrame: CGRect(x: -1470, y: 124, width: 1470, height: 923), titleBar: 32),
        NSScreen(id: 99, localizedName: "Small", visibleFrame: CGRect(x: 1920, y: -600, width: 600, height: 460), titleBar: 40),
        NSScreen(id: 3, localizedName: "OpenDisplay iPad", visibleFrame: .zero, titleBar: 0)
    ]
    static var main: NSScreen? { screens.first }
}

@MainActor
final class NSPanel {
    static var events: [[String: Any]] = []
    enum Style { case titled, closable, nonactivatingPanel }
    enum Backing { case buffered }
    enum Collection { case canJoinAllSpaces, fullScreenAuxiliary }
    var collectionBehavior: [Collection] = []
    var title = ""
    var isReleasedWhenClosed = false, isFloatingPanel = false
    var hidesOnDeactivate = false, becomesKeyOnlyIfNeeded = false
    weak var delegate: AnyObject?
    var contentView: NSView?
    private let screen: NSScreen
    private let styles: [Style]
    private(set) var frame: CGRect

    init(contentRect: CGRect, styleMask: [Style], backing: Backing, defer: Bool, screen: NSScreen? = nil) {
        self.screen = screen ?? NSScreen.main!
        styles = styleMask
        contentView = NSView(frame: contentRect)
        // Simulate a newly created panel constrained to the default display.
        frame = CGRect(origin: .zero, size: contentRect.size)
    }
    func frameRect(forContentRect content: CGRect) -> CGRect {
        CGRect(x: 0, y: 0, width: content.width, height: content.height + screen.titleBar)
    }
    func setFrame(_ rect: CGRect, display: Bool) {
        frame = rect
        if display { orderFrontRegardless() }
    }
    func orderFrontRegardless() {
        Self.events.append(["screen": screen.id, "nonactivating": styles.contains(.nonactivatingPanel),
                            "frame": [frame.minX, frame.minY, frame.width, frame.height]])
    }
    func orderOut(_ sender: Any?) { Self.events.append(["hidden": true]) }
}

@main
struct SettingsProbe {
    @MainActor static func main() throws {
        let accepted = runSpeechSettings(arguments: CommandLine.arguments)
        let report: [String: Any] = ["accepted": accepted, "shown": NSPanel.events]
        FileHandle.standardOutput.write(try JSONSerialization.data(withJSONObject: report))
    }
}

// Unrelated controls have no display, rendering, audio, or event loop.
protocol NSWindowDelegate: AnyObject {}
extension CGRect { func fill() {} }
enum NSColor {
    case windowBackgroundColor, secondaryLabelColor
    func setFill() {}
}
struct NSFont {
    static func systemFont(ofSize size: CGFloat) -> NSFont { NSFont() }
}
struct Bitmap {
    enum Format { case png }
    func representation(using: Format, properties: [String: String]) -> Data? { nil }
}
@MainActor
class NSView {
    enum Resize { case width, height }
    enum Bezel { case rounded }
    var isFlipped: Bool { false }
    var frame: CGRect
    var bounds: CGRect { frame }
    var autoresizingMask: [Resize] = []
    var hasVerticalScroller = false, autohidesScrollers = false, drawsBackground = false
    var backgroundColor, textColor: NSColor?
    var documentView: NSView?
    var font: NSFont?
    var bezelStyle: Bezel?
    weak var target: AnyObject?
    var action: Selector?
    var stringValue = ""
    var doubleValue = 0.0
    var numberOfTickMarks = 0
    var indexOfSelectedItem = 0
    init(frame: CGRect = .zero) { self.frame = frame }
    convenience init(labelWithString: String) { self.init() }
    convenience init(wrappingLabelWithString: String) { self.init() }
    convenience init(title: String, target: AnyObject?, action: Selector?) { self.init() }
    convenience init(value: Double, minValue: Double, maxValue: Double, target: AnyObject?, action: Selector?) { self.init() }
    func draw(_ rect: CGRect) {}
    func addSubview(_ view: NSView) {}
    func addItems(withTitles: [String]) {}
    func selectItem(at index: Int) { indexOfSelectedItem = index }
    func removeAllItems() {}
    func addItem(withTitle: String) {}
    func layoutSubtreeIfNeeded() {}
    func bitmapImageRepForCachingDisplay(in rect: CGRect) -> Bitmap? { nil }
    func cacheDisplay(in rect: CGRect, to bitmap: Bitmap) {}
}
typealias NSPopUpButton = NSView
typealias NSSlider = NSView
typealias NSTextField = NSView
typealias NSScrollView = NSView
typealias NSButton = NSView

struct NSApplication {
    static let shared = NSApplication()
    enum Policy { case accessory }
    func setActivationPolicy(_ policy: Policy) {}
    func terminate(_ sender: Any?) {}
    func run() {}
}
