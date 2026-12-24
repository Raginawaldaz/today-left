import Cocoa
import Carbon.HIToolbox
import SwiftUI

final class PetWindow: NSPanel {
    override var canBecomeKey: Bool { false }
    override var canBecomeMain: Bool { false }
}

final class ClickThroughWindow: NSPanel {
    override var canBecomeKey: Bool { false }
    override var canBecomeMain: Bool { false }
}

final class BoardPanel: NSPanel {
    override var canBecomeKey: Bool { true }
    override var canBecomeMain: Bool { false }
}

final class AppDelegate: NSObject, NSApplicationDelegate {
    private let state = AppState()
    private var statusItem: NSStatusItem!
    private var petWindow: PetWindow!
    private var bubbleWindow: ClickThroughWindow!
    private var orbitalPanel: BoardPanel!
    private var contextPanel: BoardPanel!
    private var boardPanel: BoardPanel!
    private var behaviorEngine: PetBehaviorEngine!

    private var dbPollTimer: Timer?
    private var reminderClockTimer: Timer?
    private var sigusr1Source: DispatchSourceSignal?
    private var globalMouseMonitor: Any?
    private var localKeyMonitor: Any?
    private var hotKeyRef: EventHotKeyRef?
    private var petHotKeyRef: EventHotKeyRef?
    private var lastAutoSlotChecked: String = ""

    private static weak var sharedDelegate: AppDelegate?

    func applicationDidFinishLaunching(_ notification: Notification) {
        AppDelegate.sharedDelegate = self
        NSApp.setActivationPolicy(.accessory)

        state.onPetSizeChanged = { [weak self] _ in self?.resizePetWindowKeepingCenter() }
        state.onDockEdgeChanged = { [weak self] edge in self?.applyDockEdgeLayout(edge) }
        state.onBubbleChanged = { [weak self] in self?.syncBubbleWindow() }

        setupMenuBar()
        setupPetWindow()
        setupBubbleWindow()
        setupOrbitalPanel()
        setupContextPanel()
        setupBoardPanel()
        if state.dockedEdge != .none {
            applyDockEdgeLayout(state.dockedEdge)
        } else {
            clampPetToScreen()
        }

        behaviorEngine = PetBehaviorEngine(
            state: state,
            petWindow: petWindow,
            isAnyOverlayVisible: { [weak self] in
                guard let self else { return false }
                return self.orbitalPanel.isVisible || self.contextPanel.isVisible || self.boardPanel.isVisible
            },
            onFrameMoved: { [weak self] in self?.syncBubbleWindow() }
        )

        state.refreshAll()
        state.refreshDetectedAgents()
        startTimers()
        behaviorEngine.start()
        setupMonitorsAndHotKeys()

        NotificationCenter.default.addObserver(
            self,
            selector: #selector(handleScreenChange),
            name: NSApplication.didChangeScreenParametersNotification,
            object: nil
        )

        signal(SIGUSR1, SIG_IGN)
        let sigSource = DispatchSource.makeSignalSource(signal: SIGUSR1, queue: .main)
        sigSource.setEventHandler { [weak self] in self?.handleExternalRefresh() }
        sigSource.resume()
        self.sigusr1Source = sigSource

        DispatchQueue.main.asyncAfter(deadline: .now() + 0.35) { [weak self] in
            self?.state.performAction(.happy, bubble: "咩~ 懒羊羊来啦!", duration: 2.0, jump: true, particleSymbols: ["✨"])
        }
    }

    func applicationWillTerminate(_ notification: Notification) {
        if let globalMouseMonitor { NSEvent.removeMonitor(globalMouseMonitor) }
        if let localKeyMonitor { NSEvent.removeMonitor(localKeyMonitor) }
        if let hotKeyRef { UnregisterEventHotKey(hotKeyRef) }
        if let petHotKeyRef { UnregisterEventHotKey(petHotKeyRef) }
    }

    func applicationShouldHandleReopen(_ sender: NSApplication, hasVisibleWindows flag: Bool) -> Bool {
        if state.petHiddenInMenuBar || !petWindow.isVisible { togglePetVisibility() }
        return true
    }

    @objc private func handleScreenChange() {
        clampPetToScreen()
        syncBubbleWindow()
    }

    @objc private func handleExternalRefresh() {
        state.refreshAll()
        state.performAction(.draft, bubble: "列表更新啦~", duration: 2.2, jump: true, particleSymbols: ["✨"])
    }

    private func setupMonitorsAndHotKeys() {
        globalMouseMonitor = NSEvent.addGlobalMonitorForEvents(matching: [.leftMouseDown, .rightMouseDown]) { [weak self] _ in
            guard let self else { return }
            if NSApp.modalWindow != nil { return }
            let loc = NSEvent.mouseLocation
            if self.petWindow.frame.contains(loc) { return }
            DispatchQueue.main.async {
                if self.orbitalPanel.isVisible && !self.orbitalPanel.frame.contains(loc) { self.closeOrbitalMenu() }
                if self.contextPanel.isVisible && !self.contextPanel.frame.contains(loc) { self.contextPanel.orderOut(nil) }
                if self.boardPanel.isVisible && !self.boardPanel.frame.contains(loc) { self.closeBoard() }
            }
        }

        localKeyMonitor = NSEvent.addLocalMonitorForEvents(matching: .keyDown) { [weak self] event in
            if event.keyCode == 53, let self {
                if self.boardPanel.isVisible { self.closeBoard(); return nil }
                if self.orbitalPanel.isVisible { self.closeOrbitalMenu(); return nil }
                if self.contextPanel.isVisible { self.contextPanel.orderOut(nil); return nil }
            }
            return event
        }

        let boardHotKeyID = EventHotKeyID(signature: OSType(0x544C5054), id: 1)
        let petHotKeyID = EventHotKeyID(signature: OSType(0x544C5054), id: 2)
        var eventType = EventTypeSpec(eventClass: OSType(kEventClassKeyboard), eventKind: UInt32(kEventHotKeyPressed))
        InstallEventHandler(GetApplicationEventTarget(), { _, event, _ -> OSStatus in
            var hkID = EventHotKeyID()
            GetEventParameter(event, EventParamName(kEventParamDirectObject), EventParamType(typeEventHotKeyID), nil, MemoryLayout<EventHotKeyID>.size, nil, &hkID)
            DispatchQueue.main.async {
                if hkID.id == 2 { AppDelegate.sharedDelegate?.togglePetVisibility() }
                else { AppDelegate.sharedDelegate?.toggleBoardViaHotKey() }
            }
            return noErr
        }, 1, &eventType, nil, nil)
        RegisterEventHotKey(UInt32(kVK_ANSI_L), UInt32(cmdKey | shiftKey), boardHotKeyID, GetApplicationEventTarget(), 0, &hotKeyRef)
        RegisterEventHotKey(UInt32(kVK_ANSI_P), UInt32(cmdKey | shiftKey), petHotKeyID, GetApplicationEventTarget(), 0, &petHotKeyRef)
    }

    private func toggleBoardViaHotKey() {
        if boardPanel.isVisible { closeBoard() } else { openCard(mode: .today) }
    }

    // MARK: - Menu Bar

    private func setupMenuBar() {
        statusItem = NSStatusBar.system.statusItem(withLength: NSStatusItem.variableLength)
        if let btn = statusItem.button {
            if let img = SpriteLoader.image(named: "sheep_menubar") {
                img.size = NSSize(width: 18, height: 18)
                btn.image = img
                btn.imagePosition = .imageLeading
            } else {
                btn.title = "🐑"
            }
            btn.title = ""
        }
        rebuildMenu()
    }

    private func updateMenuBarBadge() {
        guard let btn = statusItem.button else { return }
        if let counts = state.board?.counts {
            btn.title = counts.unconfirmedTotal > 0 ? " \(counts.unconfirmedTotal)" : " ✓"
        }
        rebuildMenu()
    }

    private func rebuildMenu() {
        let menu = NSMenu()
        let counts = state.board?.counts
        let summary = counts == nil ? "今日待办 (⌘⇧L)" : "今日待办（还差 \(counts!.remaining) · 草稿 \(counts!.drafts)）"
        let openItem = NSMenuItem(title: summary, action: #selector(openTodayFromMenu), keyEquivalent: "l")
        openItem.keyEquivalentModifierMask = [.command, .shift]
        openItem.target = self
        menu.addItem(openItem)

        if !state.usesMainApp {
            for (title, sel) in [
                ("AI 智能整理", #selector(openAICaptureFromMenu)),
                ("周报摘要", #selector(openWeeklyFromMenu)),
                ("AI 引擎、大小与自动化设置", #selector(openSettingsFromMenu)),
            ] {
                let item = NSMenuItem(title: title, action: sel, keyEquivalent: "")
                item.target = self
                menu.addItem(item)
            }
        }

        let modeTitle = state.usesMainApp ? "切回独立清单" : "连接主系统"
        let modeItem = NSMenuItem(title: modeTitle, action: #selector(toggleMainAppMode), keyEquivalent: "")
        modeItem.target = self
        menu.addItem(modeItem)

        menu.addItem(NSMenuItem.separator())
        let togglePetTitle = state.petHiddenInMenuBar ? "召唤懒羊羊回桌面 (⌘⇧P)" : "隐藏懒羊羊到菜单栏 (⌘⇧P)"
        let petItem = NSMenuItem(title: togglePetTitle, action: #selector(togglePetVisibility), keyEquivalent: "p")
        petItem.keyEquivalentModifierMask = [.command, .shift]
        petItem.target = self
        menu.addItem(petItem)

        let dockRightItem = NSMenuItem(title: "贴右边探头躲藏", action: #selector(dockRightFromMenu), keyEquivalent: "")
        dockRightItem.state = state.dockedEdge == .right ? .on : .off
        dockRightItem.target = self
        menu.addItem(dockRightItem)

        let dockLeftItem = NSMenuItem(title: "贴左边探头躲藏", action: #selector(dockLeftFromMenu), keyEquivalent: "")
        dockLeftItem.state = state.dockedEdge == .left ? .on : .off
        dockLeftItem.target = self
        menu.addItem(dockLeftItem)

        let resetPosItem = NSMenuItem(title: "回到桌面右下角", action: #selector(resetPetPosition), keyEquivalent: "")
        resetPosItem.target = self
        menu.addItem(resetPosItem)

        menu.addItem(NSMenuItem.separator())
        let quitItem = NSMenuItem(title: "退出 TodayLeftPet", action: #selector(quitApp), keyEquivalent: "q")
        quitItem.target = self
        menu.addItem(quitItem)

        statusItem.menu = menu
    }

    // MARK: - Windows

    private func setupPetWindow() {
        let size = state.petWindowSize
        let screenFrame = NSScreen.main?.visibleFrame ?? NSRect(x: 0, y: 0, width: 1280, height: 800)
        let savedX = UserDefaults.standard.object(forKey: "pet_pos_x") as? CGFloat
        let savedY = UserDefaults.standard.object(forKey: "pet_pos_y") as? CGFloat
        let origin = NSPoint(x: savedX ?? (screenFrame.maxX - size.width - 20), y: savedY ?? (screenFrame.minY + 14))

        petWindow = PetWindow(contentRect: NSRect(origin: origin, size: size), styleMask: [.borderless, .nonactivatingPanel], backing: .buffered, defer: false)
        petWindow.isOpaque = false
        petWindow.backgroundColor = .clear
        petWindow.hasShadow = false
        petWindow.level = .floating
        petWindow.collectionBehavior = [.canJoinAllSpaces, .fullScreenAuxiliary]

        let hosting = PetInteractiveHostingView(rootView: PetSpriteView(state: state))
        hosting.frame = NSRect(origin: .zero, size: size)
        hosting.onSingleClickSheep = { [weak self] in self?.handleSheepClick() }
        hosting.onDoubleClickSheep = { [weak self] in self?.hidePetToMenuBar() }
        hosting.onRightClickSheep = { [weak self] in self?.toggleContextPanelBesidePet() }
        hosting.onHoverChanged = { [weak self] inside in
            DispatchQueue.main.async {
                guard let self else { return }
                let wasHovered = self.state.isHovered
                self.state.isHovered = inside
                if inside && !wasHovered {
                    self.behaviorEngine?.stopCurrentWalk()
                    self.state.wakeUpIfSleeping()
                }
            }
        }
        hosting.onRubPetted = { [weak self] in DispatchQueue.main.async { self?.state.triggerPetted() } }
        hosting.onDragStateChanged = { [weak self] dragging in
            DispatchQueue.main.async {
                guard let self else { return }
                self.state.isDraggingPet = dragging
                if dragging {
                    self.closeOrbitalMenu()
                    self.contextPanel.orderOut(nil)
                    self.behaviorEngine?.stopCurrentWalk()
                } else {
                    self.state.dragTiltDegrees = 0
                    self.snapOrClampAfterDrag()
                    self.state.triggerLandingBounce()
                }
                self.syncBubbleWindow()
            }
        }
        hosting.onDragVelocity = { [weak self] tilt in DispatchQueue.main.async { self?.state.dragTiltDegrees = tilt } }
        hosting.onDragMoved = { [weak self] origin in
            guard let self else { return }
            UserDefaults.standard.set(origin.x, forKey: "pet_pos_x")
            UserDefaults.standard.set(origin.y, forKey: "pet_pos_y")
            if self.state.dockedEdge != .none {
                let vis = self.petWindow.screen?.visibleFrame ?? NSScreen.main?.visibleFrame ?? NSRect(x: 0, y: 0, width: 1280, height: 800)
                let movedInward = (self.state.dockedEdge == .right && (vis.maxX - (origin.x + self.petWindow.frame.width)) > 26)
                    || (self.state.dockedEdge == .left && (origin.x - vis.minX) > 26)
                if movedInward {
                    self.state.setDockedEdge(.none, announce: false)
                }
            }
            self.syncBubbleWindow()
        }
        hosting.onDropText = { [weak self] text in self?.state.importDroppedText(text) }
        hosting.onDropFiles = { [weak self] urls in self?.state.importDroppedFiles(urls) }

        petWindow.contentView = hosting
        petWindow.orderFrontRegardless()
    }

    private func applyDockEdgeLayout(_ edge: DockEdge) {
        guard let petWindow else { return }
        let vis = petWindow.screen?.visibleFrame ?? NSScreen.main?.visibleFrame ?? NSRect(x: 0, y: 0, width: 1280, height: 800)
        let newSize = state.petWindowSize
        let clampedY = min(max(petWindow.frame.origin.y, vis.minY + 4), vis.maxY - newSize.height - 4)
        let newX: CGFloat
        switch edge {
        case .right:
            newX = vis.maxX - newSize.width
        case .left:
            newX = vis.minX
        case .none:
            newX = min(max(petWindow.frame.midX - newSize.width / 2, vis.minX + 18), vis.maxX - newSize.width - 18)
        }
        petWindow.setFrame(NSRect(origin: NSPoint(x: newX, y: clampedY), size: newSize), display: true, animate: true)
        petWindow.contentView?.frame = NSRect(origin: .zero, size: newSize)
        UserDefaults.standard.set(newX, forKey: "pet_pos_x")
        UserDefaults.standard.set(clampedY, forKey: "pet_pos_y")
        syncBubbleWindow()
        rebuildMenu()
    }

    private func snapOrClampAfterDrag() {
        guard let petWindow else { return }
        let frame = petWindow.frame
        let center = NSPoint(x: frame.midX, y: frame.midY)
        let targetScreen = NSScreen.screens.first(where: { $0.visibleFrame.contains(center) })
            ?? NSScreen.screens.first(where: { $0.visibleFrame.intersects(frame) })
            ?? NSScreen.main
        guard let vis = targetScreen?.visibleFrame else { return }
        let distRight = vis.maxX - frame.maxX
        let distLeft = frame.minX - vis.minX
        if distRight <= 12 {
            state.setDockedEdge(.right, announce: true)
            return
        }
        if distLeft <= 12 {
            state.setDockedEdge(.left, announce: true)
            return
        }
        if state.dockedEdge != .none {
            state.setDockedEdge(.none, announce: false)
        }
        clampPetToScreen()
    }

    private func resizePetWindowKeepingCenter() {
        guard let petWindow else { return }
        if state.dockedEdge != .none {
            applyDockEdgeLayout(state.dockedEdge)
            return
        }
        let old = petWindow.frame
        let newSize = state.petWindowSize
        let newOrigin = NSPoint(x: old.midX - newSize.width / 2, y: old.minY)
        petWindow.setFrame(NSRect(origin: newOrigin, size: newSize), display: true)
        petWindow.contentView?.frame = NSRect(origin: .zero, size: newSize)
        clampPetToScreen()
        syncBubbleWindow()
        if orbitalPanel.isVisible { positionOrbitalAroundPet() }
    }

    private func clampPetToScreen() {
        guard let petWindow else { return }
        let frame = petWindow.frame
        let center = NSPoint(x: frame.midX, y: frame.midY)
        let targetScreen = NSScreen.screens.first(where: { $0.visibleFrame.contains(center) })
            ?? NSScreen.screens.first(where: { $0.visibleFrame.intersects(frame) })
            ?? NSScreen.main
        guard let vis = targetScreen?.visibleFrame else { return }
        let next = NSPoint(
            x: min(max(frame.origin.x, vis.minX + 2), vis.maxX - frame.width - 2),
            y: min(max(frame.origin.y, vis.minY + 2), vis.maxY - frame.height - 2)
        )
        if next != frame.origin {
            petWindow.setFrameOrigin(next)
            UserDefaults.standard.set(next.x, forKey: "pet_pos_x")
            UserDefaults.standard.set(next.y, forKey: "pet_pos_y")
        }
    }

    private func setupBubbleWindow() {
        bubbleWindow = ClickThroughWindow(contentRect: NSRect(x: 0, y: 0, width: 256, height: 40), styleMask: [.borderless, .nonactivatingPanel], backing: .buffered, defer: false)
        bubbleWindow.isOpaque = false
        bubbleWindow.backgroundColor = .clear
        bubbleWindow.hasShadow = false
        bubbleWindow.level = .floating
        bubbleWindow.collectionBehavior = [.canJoinAllSpaces, .fullScreenAuxiliary]
        bubbleWindow.ignoresMouseEvents = true
        bubbleWindow.contentViewController = NSHostingController(rootView: SpeechBubbleView(state: state))
    }

    private func syncBubbleWindow() {
        DispatchQueue.main.async { [weak self] in
            guard let self, let bubbleWindow = self.bubbleWindow, let petWindow = self.petWindow else { return }
            let rawText = self.state.statusBubbleText?.trimmingCharacters(in: .whitespacesAndNewlines) ?? ""
            if self.state.petHiddenInMenuBar || !petWindow.isVisible || rawText.isEmpty || self.state.orbitalMenuOpen || self.state.isCardOpen {
                bubbleWindow.orderOut(nil)
                return
            }
            let bw = bubbleWindow.frame.width
            let bh = bubbleWindow.frame.height
            let pf = petWindow.frame
            let vis = petWindow.screen?.visibleFrame ?? NSScreen.main?.visibleFrame ?? NSRect(x: 0, y: 0, width: 1280, height: 800)
            let x = min(max(pf.midX - bw / 2, vis.minX + 6), vis.maxX - bw - 6)
            var y = pf.maxY - 6
            if y + bh > vis.maxY - 4 { y = max(vis.minY + 4, pf.minY - bh + 4) }
            bubbleWindow.setFrameOrigin(NSPoint(x: x, y: y))
            bubbleWindow.orderFrontRegardless()
        }
    }

    private func setupOrbitalPanel() {
        let initial = OrbitalPlacement.topArc.panelSize
        orbitalPanel = BoardPanel(contentRect: NSRect(origin: .zero, size: initial), styleMask: [.borderless, .nonactivatingPanel], backing: .buffered, defer: false)
        orbitalPanel.isOpaque = false
        orbitalPanel.backgroundColor = .clear
        orbitalPanel.hasShadow = false
        orbitalPanel.level = .floating
        orbitalPanel.collectionBehavior = [.canJoinAllSpaces, .fullScreenAuxiliary]
        orbitalPanel.contentViewController = NSHostingController(rootView: OrbitalArcView(state: state) { [weak self] mode in self?.openCard(mode: mode) })
    }

    private func positionOrbitalAroundPet() {
        let vis = petWindow.screen?.visibleFrame ?? NSScreen.main?.visibleFrame ?? NSRect(x: 0, y: 0, width: 1280, height: 800)
        let pf = petWindow.frame
        let topArcW = OrbitalPlacement.topArc.panelSize.width
        let topArcH = OrbitalPlacement.topArc.panelSize.height

        let nearRight = (pf.midX + topArcW / 2) > (vis.maxX - 6)
        let nearLeft = (pf.midX - topArcW / 2) < (vis.minX + 6)
        let hasSpaceAbove = (pf.maxY + topArcH - 18) <= vis.maxY

        let placement: OrbitalPlacement
        if nearRight {
            placement = .leftHug
        } else if nearLeft {
            placement = .rightHug
        } else if hasSpaceAbove {
            placement = .topArc
        } else {
            placement = .bottomArc
        }

        state.orbitalPlacement = placement
        let sz = placement.panelSize
        var origin: NSPoint

        switch placement {
        case .topArc:
            origin = NSPoint(x: pf.midX - sz.width / 2, y: pf.maxY - 22)
        case .bottomArc:
            origin = NSPoint(x: pf.midX - sz.width / 2, y: pf.minY - sz.height + 22)
        case .leftHug:
            let y = min(max(pf.midY - sz.height / 2, vis.minY + 6), vis.maxY - sz.height - 6)
            origin = NSPoint(x: max(vis.minX + 6, pf.minX - sz.width + 10), y: y)
        case .rightHug:
            let y = min(max(pf.midY - sz.height / 2, vis.minY + 6), vis.maxY - sz.height - 6)
            origin = NSPoint(x: min(vis.maxX - sz.width - 6, pf.maxX - 10), y: y)
        }

        orbitalPanel.setFrame(NSRect(origin: origin, size: sz), display: true)
    }

    private func closeOrbitalMenu() {
        state.orbitalMenuOpen = false
        orbitalPanel.orderOut(nil)
        syncBubbleWindow()
    }

    private func handleSheepClick() {
        behaviorEngine?.stopCurrentWalk()
        contextPanel.orderOut(nil)
        state.wakeUpIfSleeping()
        if boardPanel.isVisible { closeBoard() }
        if state.usesMainApp {
            openCard(mode: .today)
            return
        }
        if orbitalPanel.isVisible { closeOrbitalMenu(); return }
        state.refreshAll()
        state.orbitalMenuOpen = true
        syncBubbleWindow()
        positionOrbitalAroundPet()
        orbitalPanel.makeKeyAndOrderFront(nil)
        NSApp.activate(ignoringOtherApps: true)
        state.performAction(.happy, bubble: nil, duration: 0.9, jump: true, particleSymbols: ["✨"])
    }

    private func setupContextPanel() {
        contextPanel = BoardPanel(contentRect: NSRect(x: 0, y: 0, width: 222, height: 336), styleMask: [.borderless, .nonactivatingPanel], backing: .buffered, defer: false)
        contextPanel.isOpaque = false
        contextPanel.backgroundColor = .clear
        contextPanel.hasShadow = true
        contextPanel.level = .floating
        contextPanel.collectionBehavior = [.canJoinAllSpaces, .fullScreenAuxiliary]
        contextPanel.contentViewController = NSHostingController(rootView: PetContextCardView(state: state) { [weak self] action in self?.handleCustomContextAction(action) })
    }

    private func toggleContextPanelBesidePet() {
        closeOrbitalMenu()
        if contextPanel.isVisible { contextPanel.orderOut(nil); return }
        behaviorEngine?.stopCurrentWalk()
        let vis = petWindow.screen?.visibleFrame ?? NSScreen.main?.visibleFrame ?? NSRect(x: 0, y: 0, width: 1280, height: 800)
        let pf = petWindow.frame
        let cw = contextPanel.frame.width; let ch = contextPanel.frame.height
        var x = pf.minX - cw - 8
        if x < vis.minX + 10 { x = min(vis.maxX - cw - 10, pf.maxX + 8) }
        var y = pf.minY
        if y + ch > vis.maxY - 10 { y = vis.maxY - ch - 10 }
        if y < vis.minY + 10 { y = vis.minY + 10 }
        contextPanel.setFrameOrigin(NSPoint(x: x, y: y))
        contextPanel.makeKeyAndOrderFront(nil)
        NSApp.activate(ignoringOtherApps: true)
    }

    private func handleCustomContextAction(_ action: String) {
        if action != "toggleStroll" { contextPanel.orderOut(nil) }
        switch action {
        case "pat": state.triggerPetted()
        case "eat": state.triggerEatSnack()
        case "dance": state.triggerDance()
        case "sleep": state.triggerSleep()
        case "toggleStroll": state.toggleStrollEnabled()
        case "settings": openCard(mode: .settings)
        case "remind": runManualReminder()
        case "hide": hidePetToMenuBar()
        case "quit": quitApp()
        default: break
        }
    }

    private func setupBoardPanel() {
        boardPanel = BoardPanel(contentRect: NSRect(origin: .zero, size: PetCardMode.today.size), styleMask: [.borderless, .nonactivatingPanel], backing: .buffered, defer: false)
        boardPanel.isOpaque = false
        boardPanel.backgroundColor = .clear
        boardPanel.hasShadow = true
        boardPanel.level = .floating
        boardPanel.collectionBehavior = [.canJoinAllSpaces, .fullScreenAuxiliary]
        boardPanel.contentViewController = NSHostingController(rootView: BoardCardView(
            state: state,
            onBackToOrbital: { [weak self] in self?.closeBoard(); self?.handleSheepClick() },
            onSummonPet: { [weak self] in if self?.state.petHiddenInMenuBar == true { self?.togglePetVisibility() } },
            onResizeForMode: { [weak self] mode in self?.positionBoardHuggingPet(for: mode) },
            onCloseBoard: { [weak self] in self?.closeBoard() }
        ))
    }

    private func closeBoard() {
        boardPanel.orderOut(nil)
        state.isCardOpen = false
        syncBubbleWindow()
    }

    private func positionBoardHuggingPet(for mode: PetCardMode) {
        let size = mode.size
        let screen = petWindow.screen?.visibleFrame ?? NSScreen.main?.visibleFrame ?? NSRect(x: 0, y: 0, width: 1280, height: 800)
        if !state.petHiddenInMenuBar && petWindow.isVisible {
            let pf = petWindow.frame
            var x = pf.minX - size.width - 8
            var cardIsOnLeft = true
            if x < screen.minX + 10 { x = min(screen.maxX - size.width - 10, pf.maxX + 8); cardIsOnLeft = false }
            var y = pf.maxY - size.height
            if y < screen.minY + 10 { y = screen.minY + 10 }
            if y + size.height > screen.maxY - 10 { y = screen.maxY - size.height - 10 }
            state.facingLeft = cardIsOnLeft
            boardPanel.setFrame(NSRect(origin: NSPoint(x: x, y: y), size: size), display: true)
        } else {
            boardPanel.setFrame(NSRect(origin: NSPoint(x: screen.maxX - size.width - 18, y: screen.maxY - size.height - 16), size: size), display: true)
        }
    }

    private func openCard(mode: PetCardMode) {
        behaviorEngine?.stopCurrentWalk()
        closeOrbitalMenu()
        contextPanel.orderOut(nil)
        let resolved = state.usesMainApp ? PetCardMode.today : mode
        state.activeCardMode = resolved
        state.isCardOpen = true
        syncBubbleWindow()
        state.refreshAll()
        if resolved == .weekly { state.loadWeekly(preset: "this-week", includeIncomplete: false) }
        if resolved == .settings { state.refreshDetectedAgents() }
        positionBoardHuggingPet(for: resolved)
        boardPanel.makeKeyAndOrderFront(nil)
        NSApp.activate(ignoringOtherApps: true)
    }

    @objc private func openTodayFromMenu() { openCard(mode: .today) }
    @objc private func openAICaptureFromMenu() { openCard(mode: .aiCapture) }
    @objc private func openWeeklyFromMenu() { openCard(mode: .weekly) }
    @objc private func openSettingsFromMenu() { openCard(mode: .settings) }

    @objc private func toggleMainAppMode() {
        state.setUsesMainApp(!state.usesMainApp)
        rebuildMenu()
    }

    @objc private func dockRightFromMenu() {
        if state.petHiddenInMenuBar { togglePetVisibility() }
        state.setDockedEdge(.right, announce: true)
    }

    @objc private func dockLeftFromMenu() {
        if state.petHiddenInMenuBar { togglePetVisibility() }
        state.setDockedEdge(.left, announce: true)
    }

    @objc private func resetPetPosition() {
        behaviorEngine?.stopCurrentWalk()
        if state.dockedEdge != .none {
            state.setDockedEdge(.none, announce: false)
        }
        let vis = NSScreen.main?.visibleFrame ?? NSRect(x: 0, y: 0, width: 1280, height: 800)
        let origin = NSPoint(x: vis.maxX - petWindow.frame.width - 24, y: vis.minY + 14)
        petWindow.setFrameOrigin(origin)
        UserDefaults.standard.set(origin.x, forKey: "pet_pos_x")
        UserDefaults.standard.set(origin.y, forKey: "pet_pos_y")
        state.facingLeft = false
        if state.petHiddenInMenuBar { togglePetVisibility() }
        else { state.performAction(.spin, bubble: "回到右下角啦~", duration: 2.0, jump: true, particleSymbols: ["✨"]) }
        syncBubbleWindow()
    }

    @objc private func hidePetToMenuBar() {
        behaviorEngine?.stopCurrentWalk()
        closeOrbitalMenu()
        contextPanel.orderOut(nil)
        state.petHiddenInMenuBar = true
        petWindow.orderOut(nil)
        bubbleWindow.orderOut(nil)
        rebuildMenu()
    }

    @objc private func togglePetVisibility() {
        if state.petHiddenInMenuBar || !petWindow.isVisible {
            state.petHiddenInMenuBar = false
            clampPetToScreen()
            petWindow.orderFrontRegardless()
            state.performAction(.spin, bubble: "咩~ 我回来啦!", duration: 2.2, jump: true, particleSymbols: ["✨", "❤️"])
            rebuildMenu()
        } else {
            hidePetToMenuBar()
        }
    }

    @objc private func runManualReminder() {
        state.performAction(.urgent, bubble: "AI 分析待办中...", duration: 3.0, jump: true)
        state.triggerReminderCheck(slot: "manual", force: true)
    }

    @objc private func quitApp() { NSApp.terminate(nil) }

    private func startTimers() {
        dbPollTimer = Timer.scheduledTimer(withTimeInterval: 1.5, repeats: true) { [weak self] _ in
            self?.state.checkDbFileChanged()
            self?.updateMenuBarBadge()
        }
        reminderClockTimer = Timer.scheduledTimer(withTimeInterval: 30.0, repeats: true) { [weak self] _ in
            guard let self, !self.state.usesMainApp else { return }
            self.checkScheduledReminderSlot()
        }
    }

    private func checkScheduledReminderSlot() {
        let cal = Calendar.current
        let comps = cal.dateComponents([.year, .month, .day, .hour, .minute], from: Date())
        guard let h = comps.hour, let m = comps.minute,
              let y = comps.year, let mo = comps.month, let d = comps.day else { return }
        let hm = h * 60 + m
        let slot: String?
        if hm >= 11 * 60 + 30 && hm < 11 * 60 + 35 { slot = "1130" }
        else if hm >= 17 * 60 + 30 && hm < 17 * 60 + 35 { slot = "1730" }
        else { slot = nil }
        guard let s = slot else { return }
        let stamp = "\(y)-\(mo)-\(d)-\(s)"
        guard stamp != lastAutoSlotChecked else { return }
        lastAutoSlotChecked = stamp
        state.triggerReminderCheck(slot: s, force: false)
    }
}

@main
struct TodayLeftPetMain {
    static func main() {
        let app = NSApplication.shared
        let delegate = AppDelegate()
        app.delegate = delegate
        app.run()
    }
}
