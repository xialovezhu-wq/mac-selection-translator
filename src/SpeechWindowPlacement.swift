import CoreGraphics

struct SpeechWindowPlacement {
    let visible: CGRect

    var content: CGRect {
        topLeft(size: CGSize(width: min(620, visible.width - 48),
                             height: min(720, visible.height - 96)))
    }

    // AppKit may constrain the initial panel to another display. Re-anchor
    // the measured outer frame in global coordinates before showing it.
    func apply(frameForContent: (CGRect) -> CGRect, setFrame: (CGRect, Bool) -> Void) {
        let outer = frameForContent(CGRect(origin: .zero, size: content.size))
        setFrame(topLeft(size: outer.size), false)
    }

    private func topLeft(size: CGSize) -> CGRect {
        let origin = CGPoint(x: visible.minX + 24, y: visible.maxY - size.height - 24)
        return CGRect(origin: origin, size: size)
    }
}
