import SwiftUI
import AppKit

struct PetSpriteView: View {
    @ObservedObject var state: AppState

    var body: some View {
        TimelineView(.animation(minimumInterval: state.preferredFrameInterval, paused: state.petHiddenInMenuBar)) { timeline in
            let now = timeline.date.timeIntervalSinceReferenceDate
            let action = state.effectiveAction
            let elapsed = max(0, now - state.actionStartTime)
            let s = state.petSize
            let docked = state.dockedEdge
            let winSize = state.petWindowSize
            let boxW = winSize.width
            let boxH = winSize.height

            let jumpElapsed = now - state.jumpImpulseTime
            let jumpY: CGFloat = (jumpElapsed >= 0 && jumpElapsed < 0.48)
                ? -abs(sin(jumpElapsed * .pi / 0.48)) * (s * 0.16)
                : 0.0

            let landElapsed = now - state.landSquashTime
            let landFactor: CGFloat = (landElapsed >= 0 && landElapsed < 0.42)
                ? CGFloat(exp(-landElapsed * 8.0) * sin(landElapsed * 22.0))
                : 0.0

            let motion = computeMotion(action: action, now: now, elapsed: elapsed, size: s)
            let finalScaleX = motion.scaleX * (1.0 + landFactor * 0.20) * (state.isHovered && !state.isDraggingPet ? 1.04 : 1.0)
            let finalScaleY = motion.scaleY * (1.0 - landFactor * 0.18) * (state.isHovered && !state.isDraggingPet ? 1.04 : 1.0)
            let finalOffsetY = motion.offsetY + jumpY

            // Horizontal wall-peek: rotate ~80 deg so ONLY the cute head peeks out from the bezel!
            let peekExtend: Bool = state.isHovered || state.orbitalMenuOpen || state.isCardOpen
            let peekOffsetX: CGFloat = {
                switch docked {
                case .right: return peekExtend ? (s * 0.22) : (s * 0.34)
                case .left: return peekExtend ? (-s * 0.22) : (-s * 0.34)
                case .none: return 0
                }
            }()
            let peekTilt: Double = {
                switch docked {
                case .right: return peekExtend ? -74.0 : -82.0
                case .left: return peekExtend ? 74.0 : 82.0
                case .none: return 0
                }
            }()
            let finalTilt = state.isDraggingPet ? state.dragTiltDegrees : (docked != .none ? (peekTilt + motion.tiltDeg * 0.35) : motion.tiltDeg)
            let faceLeft = docked == .right ? false : (docked == .left ? true : state.facingLeft)
            let dockedSpriteName: String = {
                if docked == .none { return motion.spriteName }
                if peekExtend || action == .happy || action == .petted { return "happy" }
                if action == .urgent || action == .draft { return "urgent" }
                return "idle"
            }()

            ZStack(alignment: docked == .none ? .bottom : .center) {
                if docked == .none {
                    Ellipse()
                        .fill(Color.black.opacity(state.isDraggingPet ? 0.05 : 0.14))
                        .frame(width: max(s * 0.36, s * 0.58 + finalOffsetY * 0.5), height: max(6, s * 0.08))
                        .blur(radius: 2.5)
                        .offset(y: -4)
                }

                if let img = SpriteLoader.image(named: "sheep_\(dockedSpriteName)") {
                    Image(nsImage: img)
                        .resizable()
                        .interpolation(.high)
                        .aspectRatio(contentMode: .fit)
                        .frame(width: s, height: s)
                        .scaleEffect(
                            x: (faceLeft ? -1.0 : 1.0) * finalScaleX,
                            y: finalScaleY,
                            anchor: docked == .none ? .bottom : .center
                        )
                        .rotation3DEffect(.degrees(motion.spinDegY), axis: (x: 0, y: 1, z: 0))
                        .rotationEffect(.degrees(finalTilt), anchor: state.isDraggingPet ? .top : (docked == .none ? .bottom : .center))
                        .offset(
                            x: (docked == .none ? motion.offsetX : 0) + peekOffsetX,
                            y: docked == .none ? (finalOffsetY - 5) : (motion.offsetY * 0.4)
                        )
                }

                if action == .eat {
                    let cakeAnim = computeCakeAnimation(elapsed: elapsed, size: s, facingLeft: state.facingLeft)
                    if cakeAnim.scale > 0.02 {
                        Text("🍰")
                            .font(.system(size: s * 0.26))
                            .scaleEffect(cakeAnim.scale)
                            .rotationEffect(.degrees(cakeAnim.rot))
                            .shadow(color: .black.opacity(0.12), radius: 2, y: 1)
                            .offset(x: cakeAnim.x, y: cakeAnim.y)
                            .opacity(cakeAnim.opacity)
                    }
                }

                if action == .walk {
                    let puffPhase = (now * 2.6).truncatingRemainder(dividingBy: 1.0)
                    Text("💨")
                        .font(.system(size: max(9, s * 0.12)))
                        .scaleEffect(x: state.facingLeft ? -1 : 1, y: 1)
                        .offset(
                            x: (state.facingLeft ? s * 0.34 : -s * 0.34) + CGFloat(puffPhase) * (state.facingLeft ? 10 : -10),
                            y: -8 - CGFloat(puffPhase) * 4
                        )
                        .opacity(1.0 - puffPhase)
                }

                if action == .sleep {
                    ForEach(0..<3, id: \.self) { idx in
                        let phase = ((now * 0.48) + Double(idx) * 0.33).truncatingRemainder(dividingBy: 1.0)
                        Text(idx == 0 ? "Z" : "z")
                            .font(.system(size: idx == 0 ? max(10, s * 0.13) : max(8, s * 0.10), weight: .bold, design: .rounded))
                            .foregroundColor(Color.indigo.opacity(0.75))
                            .offset(
                                x: s * 0.24 + CGFloat(phase) * 10,
                                y: -s * 0.68 - CGFloat(phase) * (s * 0.24)
                            )
                            .opacity(sin(phase * .pi))
                    }
                }

                ForEach(state.particles) { p in
                    let pe = now - p.startTime
                    if pe >= 0 && pe <= p.duration {
                        let prog = pe / p.duration
                        Text(p.symbol)
                            .font(.system(size: max(10, s * 0.15)))
                            .offset(
                                x: p.offsetX + p.driftX * CGFloat(prog),
                                y: -s * 0.65 - p.rise * CGFloat(prog)
                            )
                            .scaleEffect(0.75 + CGFloat(sin(prog * .pi)) * 0.4)
                            .opacity(1.0 - pow(prog, 1.6))
                    }
                }
            }
            .frame(width: boxW, height: boxH)
            .clipped()
            .animation(.spring(response: 0.28, dampingFraction: 0.72), value: peekExtend)
            .animation(.spring(response: 0.32, dampingFraction: 0.75), value: docked)
        }
    }

    private struct CakeFrame {
        var x: CGFloat
        var y: CGFloat
        var scale: CGFloat
        var rot: Double
        var opacity: Double
    }

    private func computeCakeAnimation(elapsed: TimeInterval, size s: CGFloat, facingLeft: Bool) -> CakeFrame {
        let dir: CGFloat = facingLeft ? -1 : 1
        let mouthX = dir * s * 0.05
        let mouthY = -s * 0.42

        if elapsed < 0.7 {
            let t = CGFloat(elapsed / 0.7)
            let eased = 1 - pow(1 - t, 3)
            return CakeFrame(
                x: dir * s * 0.26 * (1 - eased) + mouthX * eased,
                y: -s * 0.16 * (1 - eased) + mouthY * eased,
                scale: 1.0,
                rot: Double(dir) * Double(1 - eased) * 18.0,
                opacity: 1.0
            )
        } else if elapsed < 1.8 {
            let local = elapsed - 0.7
            return CakeFrame(x: mouthX, y: mouthY + CGFloat(sin(local * 14.0)) * 2.0, scale: 0.72, rot: Double(sin(local * 10) * 8), opacity: 1.0)
        } else if elapsed < 2.9 {
            let local = elapsed - 1.8
            return CakeFrame(x: mouthX, y: mouthY + CGFloat(sin(local * 16.0)) * 2.0, scale: 0.44, rot: Double(sin(local * 12) * 10), opacity: 1.0)
        } else if elapsed < 3.6 {
            let t = CGFloat((elapsed - 2.9) / 0.7)
            return CakeFrame(x: mouthX, y: mouthY - t * 4, scale: max(0, 0.44 * (1 - t)), rot: 0, opacity: Double(1 - t))
        }
        return CakeFrame(x: mouthX, y: mouthY, scale: 0, rot: 0, opacity: 0)
    }

    private struct MotionFrame {
        var spriteName: String
        var offsetX: CGFloat = 0
        var offsetY: CGFloat = 0
        var scaleX: CGFloat = 1.0
        var scaleY: CGFloat = 1.0
        var tiltDeg: Double = 0
        var spinDegY: Double = 0
    }

    private func computeMotion(action: SheepAction, now: TimeInterval, elapsed: TimeInterval, size s: CGFloat) -> MotionFrame {
        let scaleUnit = s / 100.0
        switch action {
        case .idle:
            let breath = sin(now * 1.8)
            return MotionFrame(spriteName: "idle", offsetY: CGFloat(breath) * 1.0 * scaleUnit, scaleX: 1.0 - CGFloat(breath) * 0.014, scaleY: 1.0 + CGFloat(breath) * 0.022, tiltDeg: sin(now * 0.9) * 1.2)
        case .draft:
            let cycle = now.truncatingRemainder(dividingBy: 4.5)
            let hop: CGFloat = cycle < 0.6 ? -abs(sin(cycle * .pi / 0.3)) * 4.5 * scaleUnit : 0
            return MotionFrame(spriteName: "draft", offsetY: hop, scaleX: 1.0 - CGFloat(sin(now * 2.4)) * 0.012, scaleY: 1.0 + CGFloat(sin(now * 2.4)) * 0.02, tiltDeg: sin(now * 1.7) * 2.5)
        case .urgent:
            let cycle = now.truncatingRemainder(dividingBy: 3.4)
            let hop: CGFloat = cycle < 0.65 ? -abs(sin(cycle * .pi / 0.325)) * 7.5 * scaleUnit : 0
            let shake: Double = cycle < 0.65 ? sin(cycle * 28.0) * 4.5 : sin(now * 2.0) * 1.4
            return MotionFrame(spriteName: "urgent", offsetY: hop, scaleX: 1.0 + (hop < -2 ? -0.04 : 0.02), scaleY: 1.0 + (hop < -2 ? 0.05 : -0.01), tiltDeg: shake)
        case .happy:
            let bounce = abs(sin(now * 5.2))
            return MotionFrame(spriteName: "happy", offsetY: -CGFloat(bounce) * 6.5 * scaleUnit, scaleX: 1.0 - CGFloat(bounce) * 0.03, scaleY: 1.0 + CGFloat(bounce) * 0.05, tiltDeg: sin(now * 5.2) * 4.2)
        case .petted:
            let wiggle = sin(now * 14.0)
            return MotionFrame(spriteName: "happy", offsetY: -abs(CGFloat(wiggle)) * 4.0 * scaleUnit, scaleX: 1.04 + CGFloat(sin(now * 9.0)) * 0.04, scaleY: 0.96 - CGFloat(sin(now * 9.0)) * 0.03, tiltDeg: wiggle * 7.0)
        case .eat:
            if elapsed >= 3.7 {
                let b = abs(sin(now * 6.5))
                return MotionFrame(spriteName: "happy", offsetY: -CGFloat(b) * 7.0 * scaleUnit, scaleX: 1.0 - CGFloat(b) * 0.03, scaleY: 1.0 + CGFloat(b) * 0.05, tiltDeg: sin(now * 6.5) * 5.0)
            }
            let chew = abs(sin(now * 10.5))
            return MotionFrame(spriteName: "urgent", offsetY: -CGFloat(chew) * 1.8 * scaleUnit, scaleX: 1.02 + CGFloat(chew) * 0.05, scaleY: 0.98 - CGFloat(chew) * 0.04, tiltDeg: sin(now * 5.25) * 4.0)
        case .sleep:
            let deepBreath = sin(now * 1.15)
            return MotionFrame(spriteName: "idle", offsetY: 3.0 * scaleUnit + CGFloat(deepBreath) * 1.0, scaleX: 1.06 + CGFloat(deepBreath) * 0.025, scaleY: 0.90 + CGFloat(deepBreath) * 0.03, tiltDeg: -6.0 + deepBreath * 1.2)
        case .walk:
            let stride = abs(sin(now * 10.5))
            return MotionFrame(spriteName: stride > 0.45 ? "happy" : "draft", offsetY: -CGFloat(stride) * 8.0 * scaleUnit, scaleX: 1.0 - CGFloat(stride) * 0.04, scaleY: 1.0 + CGFloat(stride) * 0.06, tiltDeg: sin(now * 10.5) * 6.0)
        case .carry:
            return MotionFrame(spriteName: "draft", offsetY: -4.0, scaleX: 0.95, scaleY: 1.06, tiltDeg: state.dragTiltDegrees)
        case .stretch:
            let p = min(1.0, elapsed / 2.2)
            let sx: CGFloat; let sy: CGFloat; let tilt: Double
            if p < 0.25 {
                let k = p / 0.25; sx = 1.0 + CGFloat(k) * 0.14; sy = 1.0 - CGFloat(k) * 0.12; tilt = -4.0 * k
            } else if p < 0.72 {
                let k = sin(((p - 0.25) / 0.47) * .pi); sx = 1.0 - CGFloat(k) * 0.12; sy = 1.0 + CGFloat(k) * 0.16; tilt = 5.0 * k
            } else {
                let k = (p - 0.72) / 0.28; sx = 1.0 + CGFloat(sin(k * .pi)) * 0.06; sy = 1.0 - CGFloat(sin(k * .pi)) * 0.05; tilt = 0
            }
            return MotionFrame(spriteName: p > 0.25 && p < 0.75 ? "happy" : "idle", offsetY: sy > 1.0 ? -(sy - 1.0) * 10.0 * scaleUnit : 0, scaleX: sx, scaleY: sy, tiltDeg: tilt)
        case .spin:
            let p = min(1.0, elapsed / 0.72)
            let eased = p < 0.5 ? 2 * p * p : 1 - pow(-2 * p + 2, 2) / 2
            return MotionFrame(spriteName: "happy", offsetY: -CGFloat(sin(p * .pi)) * 12.0 * scaleUnit, scaleX: 1.0, scaleY: 1.04, tiltDeg: 0, spinDegY: eased * 360.0)
        case .dance:
            let beat = sin(now * 7.5); let hop = abs(beat)
            return MotionFrame(spriteName: beat > 0 ? "happy" : "draft", offsetX: CGFloat(beat) * 5.0 * scaleUnit, offsetY: -CGFloat(hop) * 7.0 * scaleUnit, scaleX: 1.0 - CGFloat(hop) * 0.03, scaleY: 1.0 + CGFloat(hop) * 0.05, tiltDeg: beat * 10.0)
        }
    }
}

final class PetInteractiveHostingView<Content: View>: NSHostingView<Content> {
    var onSingleClickSheep: (() -> Void)?
    var onDoubleClickSheep: (() -> Void)?
    var onRightClickSheep: (() -> Void)?
    var onHoverChanged: ((Bool) -> Void)?
    var onRubPetted: (() -> Void)?
    var onDragStateChanged: ((Bool) -> Void)?
    var onDragVelocity: ((Double) -> Void)?
    var onDragMoved: ((NSPoint) -> Void)?
    var onDropText: ((String) -> Void)?
    var onDropFiles: (([URL]) -> Void)?

    private var dragStartMouse: NSPoint = .zero
    private var lastDragMouse: NSPoint = .zero
    private var dragStartWindowOrigin: NSPoint = .zero
    private var isDragging = false
    private var singleClickWork: DispatchWorkItem?
    private var trackingArea: NSTrackingArea?

    private var lastHoverPoint: NSPoint?
    private var rubDistance: CGFloat = 0
    private var rubWindowStart: TimeInterval = 0
    private var lastPetTriggerTime: TimeInterval = 0

    required init(rootView: Content) {
        super.init(rootView: rootView)
        registerForDraggedTypes([.string, .fileURL])
    }

    @available(*, unavailable)
    @MainActor required dynamic init?(coder aDecoder: NSCoder) {
        fatalError("init(coder:) has not been implemented")
    }

    override func acceptsFirstMouse(for event: NSEvent?) -> Bool { true }

    override func updateTrackingAreas() {
        super.updateTrackingAreas()
        if let existing = trackingArea { removeTrackingArea(existing) }
        let area = NSTrackingArea(rect: bounds, options: [.mouseEnteredAndExited, .mouseMoved, .activeAlways, .inVisibleRect], owner: self, userInfo: nil)
        addTrackingArea(area)
        trackingArea = area
    }

    override func mouseEntered(with event: NSEvent) { onHoverChanged?(true) }

    override func mouseExited(with event: NSEvent) {
        lastHoverPoint = nil; rubDistance = 0; onHoverChanged?(false)
    }

    override func mouseMoved(with event: NSEvent) {
        let pt = convert(event.locationInWindow, from: nil)
        let now = Date().timeIntervalSinceReferenceDate
        if let prev = lastHoverPoint {
            let step = hypot(pt.x - prev.x, pt.y - prev.y)
            if now - rubWindowStart > 0.85 { rubDistance = 0; rubWindowStart = now }
            rubDistance += step
            if rubDistance > 115 && now - lastPetTriggerTime > 2.6 {
                lastPetTriggerTime = now; rubDistance = 0; onRubPetted?()
            }
        } else {
            rubWindowStart = now
        }
        lastHoverPoint = pt
    }

    override func mouseDown(with event: NSEvent) {
        dragStartMouse = NSEvent.mouseLocation
        lastDragMouse = dragStartMouse
        dragStartWindowOrigin = window?.frame.origin ?? .zero
        isDragging = false
    }

    override func mouseDragged(with event: NSEvent) {
        let cur = NSEvent.mouseLocation
        let dx = cur.x - dragStartMouse.x
        let dy = cur.y - dragStartMouse.y
        let vx = cur.x - lastDragMouse.x
        lastDragMouse = cur
        if hypot(dx, dy) >= 4.0 {
            if !isDragging { isDragging = true; onDragStateChanged?(true) }
            onDragVelocity?(max(-24.0, min(24.0, Double(-vx) * 1.4)))
            let nextOrigin = NSPoint(x: dragStartWindowOrigin.x + dx, y: dragStartWindowOrigin.y + dy)
            window?.setFrameOrigin(nextOrigin)
            onDragMoved?(nextOrigin)
        }
    }

    override func mouseUp(with event: NSEvent) {
        if isDragging {
            isDragging = false; onDragVelocity?(0); onDragStateChanged?(false); return
        }
        if event.clickCount >= 2 {
            singleClickWork?.cancel(); singleClickWork = nil; onDoubleClickSheep?(); return
        }
        singleClickWork?.cancel()
        let work = DispatchWorkItem { [weak self] in self?.onSingleClickSheep?() }
        singleClickWork = work
        DispatchQueue.main.asyncAfter(deadline: .now() + 0.20, execute: work)
    }

    override func rightMouseDown(with event: NSEvent) { onRightClickSheep?() }
    override func draggingEntered(_ sender: NSDraggingInfo) -> NSDragOperation { onHoverChanged?(true); return .copy }
    override func draggingExited(_ sender: NSDraggingInfo?) { onHoverChanged?(false) }

    override func performDragOperation(_ sender: NSDraggingInfo) -> Bool {
        onHoverChanged?(false)
        let pb = sender.draggingPasteboard
        if let urls = pb.readObjects(forClasses: [NSURL.self], options: [.urlReadingFileURLsOnly: true]) as? [URL], !urls.isEmpty {
            onDropFiles?(urls); return true
        }
        if let text = pb.string(forType: .string), !text.trimmingCharacters(in: .whitespacesAndNewlines).isEmpty {
            onDropText?(text); return true
        }
        return false
    }
}
