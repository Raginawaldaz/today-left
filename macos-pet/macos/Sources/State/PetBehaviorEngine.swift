import Cocoa

final class PetBehaviorEngine {
    private let state: AppState
    private weak var petWindow: NSWindow?
    private let isAnyOverlayVisible: () -> Bool
    private let onFrameMoved: () -> Void

    private var behaviorTimer: Timer?
    private var strollStepTimer: Timer?

    init(
        state: AppState,
        petWindow: NSWindow,
        isAnyOverlayVisible: @escaping () -> Bool,
        onFrameMoved: @escaping () -> Void
    ) {
        self.state = state
        self.petWindow = petWindow
        self.isAnyOverlayVisible = isAnyOverlayVisible
        self.onFrameMoved = onFrameMoved
    }

    func start() {
        scheduleNext()
    }

    func stopCurrentWalk() {
        strollStepTimer?.invalidate()
        strollStepTimer = nil
        if state.currentAction == .walk {
            state.currentAction = .idle
        }
    }

    private func scheduleNext() {
        behaviorTimer?.invalidate()
        let delay = TimeInterval.random(in: 6.0...12.5)
        behaviorTimer = Timer.scheduledTimer(withTimeInterval: delay, repeats: false) { [weak self] _ in
            self?.tick()
            self?.scheduleNext()
        }
    }

    private func tick() {
        guard state.strollEnabled,
              !state.petHiddenInMenuBar,
              !state.isHovered,
              !state.isDraggingPet,
              !isAnyOverlayVisible(),
              !state.isAIWorking else { return }

        if state.currentAction == .sleep {
            if Int.random(in: 0..<100) < 22 { state.triggerStretch() }
            return
        }
        guard state.currentAction == .idle else { return }

        let roll = Int.random(in: 0..<100)
        let hasUrgent = (state.board?.counts.overdue ?? 0) > 0 || (state.board?.counts.drafts ?? 0) > 0

        if state.dockedEdge != .none {
            // While peeking from screen edge, stay tucked in and only do cute in-place reactions
            if roll < 30 { state.triggerEatSnack() }
            else if roll < 55 && !hasUrgent { state.triggerSleep() }
            else if roll < 75 { state.performAction(.draft, bubble: hasUrgent ? nil : "偷看你在干嘛~", duration: 2.4, jump: false) }
            return
        }

        if roll < 30 { performOrganicStroll() }
        else if roll < 50 { state.triggerEatSnack() }
        else if roll < 66 { state.triggerStretch() }
        else if roll < 80 && !hasUrgent { state.triggerSleep() }
        else if roll < 92 { if Bool.random() { state.triggerDance() } else { state.triggerSpin() } }
        else { state.facingLeft.toggle() }
    }

    private func performOrganicStroll() {
        guard let petWindow else { return }
        let vis = petWindow.screen?.visibleFrame ?? NSScreen.main?.visibleFrame ?? NSRect(x: 0, y: 0, width: 1280, height: 800)
        let cur = petWindow.frame.origin
        let minX = vis.minX + 6
        let maxX = vis.maxX - petWindow.frame.width - 6
        let delta = CGFloat.random(in: 60...150) * (Bool.random() ? 1 : -1)
        var targetX = cur.x + delta
        if targetX < minX { targetX = min(maxX, cur.x + abs(delta)) }
        if targetX > maxX { targetX = max(minX, cur.x - abs(delta)) }
        let dist = targetX - cur.x
        guard abs(dist) >= 22 else { return }

        state.facingLeft = dist < 0
        state.performAction(.walk, bubble: nil, duration: nil, jump: false)

        let totalSteps = Int(max(32, abs(dist) * 0.40))
        var step = 0
        let startX = cur.x
        let y = cur.y
        strollStepTimer?.invalidate()
        strollStepTimer = Timer.scheduledTimer(withTimeInterval: 0.03, repeats: true) { [weak self] timer in
            guard let self, let win = self.petWindow else { timer.invalidate(); return }
            if self.state.isDraggingPet || self.state.isHovered || self.isAnyOverlayVisible() || !self.state.strollEnabled {
                timer.invalidate()
                if self.state.currentAction == .walk { self.state.currentAction = .idle }
                return
            }
            step += 1
            let t = CGFloat(step) / CGFloat(totalSteps)
            let eased = t * t * (3 - 2 * t)
            let nx = startX + dist * eased
            win.setFrameOrigin(NSPoint(x: nx, y: y))
            self.onFrameMoved()
            if step >= totalSteps {
                timer.invalidate()
                if self.state.currentAction == .walk { self.state.currentAction = .idle }
                UserDefaults.standard.set(nx, forKey: "pet_pos_x")
                UserDefaults.standard.set(y, forKey: "pet_pos_y")
            }
        }
    }
}
