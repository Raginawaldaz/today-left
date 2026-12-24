import Foundation
import AppKit

final class AppState: ObservableObject {
    @Published var board: BoardPayload?
    @Published var projects: [ProjectItem] = []
    @Published var detectedAgents: DetectAgentsPayload?
    @Published var weeklyText: String = ""
    @Published var weeklySuggestedName: String = "weekly-report.txt"
    @Published var petHiddenInMenuBar: Bool = false
    @Published var dockedEdge: DockEdge = {
        let raw = UserDefaults.standard.string(forKey: "pet_docked_edge") ?? "none"
        return DockEdge(rawValue: raw) ?? .none
    }()

    @Published var petSize: CGFloat = {
        let saved = UserDefaults.standard.double(forKey: "pet_size_pt")
        return saved >= 56 && saved <= 136 ? CGFloat(saved) : 84.0
    }()

    @Published var orbitalMenuOpen: Bool = false
    @Published var orbitalPlacement: OrbitalPlacement = .topArc
    @Published var isHovered: Bool = false
    @Published var isDraggingPet: Bool = false
    @Published var dragTiltDegrees: Double = 0
    @Published var facingLeft: Bool = false
    @Published var currentAction: SheepAction = .idle
    @Published var actionStartTime: TimeInterval = Date().timeIntervalSinceReferenceDate
    @Published var landSquashTime: TimeInterval = 0
    @Published var jumpImpulseTime: TimeInterval = 0
    @Published var particles: [FloatingParticle] = []

    @Published var activeCardMode: PetCardMode = .today
    @Published var isCardOpen: Bool = false
    @Published var isAIWorking: Bool = false
    @Published var aiErrorText: String? = nil

    @Published var strollEnabled: Bool = {
        if UserDefaults.standard.object(forKey: "pet_stroll_enabled") == nil { return true }
        return UserDefaults.standard.bool(forKey: "pet_stroll_enabled")
    }()
    @Published var reminderMode: String = "dialog"
    @Published var reactionBubble: String? = nil
    @Published var usesMainApp: Bool = {
        if UserDefaults.standard.object(forKey: "pet_use_main_app") == nil { return true }
        return UserDefaults.standard.bool(forKey: "pet_use_main_app")
    }()
    @Published var connectionMessage: String? = nil

    var onPetSizeChanged: ((CGFloat) -> Void)?
    var onDockEdgeChanged: ((DockEdge) -> Void)?
    var onBubbleChanged: (() -> Void)?

    private var actionResetWork: DispatchWorkItem?
    private var bubbleResetWork: DispatchWorkItem?
    private var lastDbModDate: Date?
    private let cli: CLIClientProtocol
    private let switchableCli: SwitchableCLIClient?

    init(cli: CLIClientProtocol? = nil) {
        if let cli {
            self.cli = cli
            self.switchableCli = cli as? SwitchableCLIClient
        } else {
            let client = SwitchableCLIClient()
            self.cli = client
            self.switchableCli = client
        }
        self.switchableCli?.useMainApp = usesMainApp
    }

    var petWindowSize: NSSize {
        if dockedEdge != .none {
            return NSSize(width: max(54, petSize * 0.78), height: petSize + 22)
        }
        return NSSize(width: petSize + 22, height: petSize + 22)
    }

    func setDockedEdge(_ edge: DockEdge, announce: Bool = true) {
        dockedEdge = edge
        UserDefaults.standard.set(edge.rawValue, forKey: "pet_docked_edge")
        if edge == .right { facingLeft = true }
        else if edge == .left { facingLeft = false }
        onDockEdgeChanged?(edge)
        if announce {
            switch edge {
            case .left:
                performAction(.draft, bubble: "藏左边偷看你~", duration: 2.0, jump: false)
            case .right:
                performAction(.draft, bubble: "藏右边偷看你~", duration: 2.0, jump: false)
            case .none:
                performAction(.happy, bubble: "咩~ 出来玩啦!", duration: 1.8, jump: true, particleSymbols: ["✨"])
            }
        }
    }

    func setPetSize(_ newSize: CGFloat) {
        let clamped = max(56, min(136, newSize))
        petSize = clamped
        UserDefaults.standard.set(Double(clamped), forKey: "pet_size_pt")
        onPetSizeChanged?(clamped)
    }

    var baselineAction: SheepAction {
        guard let counts = board?.counts else { return .idle }
        if counts.overdue > 0 { return .urgent }
        if counts.drafts > 0 { return .draft }
        return .idle
    }

    var effectiveAction: SheepAction {
        if isDraggingPet { return .carry }
        if currentAction != .idle { return currentAction }
        return baselineAction
    }

    var preferredFrameInterval: TimeInterval {
        if isDraggingPet || !particles.isEmpty { return 1.0 / 30.0 }
        switch effectiveAction {
        case .idle, .sleep:
            return 1.0 / 12.0
        default:
            return 1.0 / 30.0
        }
    }

    var statusBubbleText: String? {
        if orbitalMenuOpen || isCardOpen { return nil }
        if isDraggingPet { return "呀~ 飞起来啦!" }
        if isAIWorking { return "AI 思考中... ✨" }
        if let reactionBubble, !reactionBubble.trimmingCharacters(in: .whitespacesAndNewlines).isEmpty {
            return reactionBubble
        }
        if currentAction == .sleep { return nil }
        if let connectionMessage { return connectionMessage }
        guard let counts = board?.counts else { return nil }
        if counts.drafts > 0 && counts.overdue > 0 {
            return "草稿 \(counts.drafts) · 逾期 \(counts.overdue)!"
        }
        if counts.drafts > 0 { return "草稿 \(counts.drafts) 条待确认" }
        if counts.overdue > 0 { return "逾期 \(counts.overdue) 件啦!" }
        if counts.remaining > 0 { return "还差 \(counts.remaining) 件" }
        return nil
    }

    // MARK: - Animations & Reactions

    func spawnParticles(_ symbols: [String], count: Int = 3) {
        let now = Date().timeIntervalSinceReferenceDate
        for i in 0..<count {
            let sym = symbols[i % symbols.count]
            let p = FloatingParticle(
                symbol: sym,
                startTime: now + Double(i) * 0.12,
                offsetX: CGFloat.random(in: -20...20),
                driftX: CGFloat.random(in: -14...14),
                rise: CGFloat.random(in: 24...44),
                duration: Double.random(in: 0.95...1.4)
            )
            particles.append(p)
        }
        DispatchQueue.main.asyncAfter(deadline: .now() + 2.0) { [weak self] in
            let cutoff = Date().timeIntervalSinceReferenceDate
            self?.particles.removeAll { cutoff - $0.startTime > $0.duration + 0.2 }
        }
    }

    func performAction(
        _ action: SheepAction,
        bubble: String? = nil,
        duration: TimeInterval? = 3.2,
        jump: Bool = false,
        particleSymbols: [String]? = nil
    ) {
        actionResetWork?.cancel()
        currentAction = action
        actionStartTime = Date().timeIntervalSinceReferenceDate
        if jump { jumpImpulseTime = actionStartTime }
        if let particleSymbols { spawnParticles(particleSymbols, count: 4) }
        if let bubble { showBubble(bubble, duration: duration ?? 2.8) }
        onBubbleChanged?()
        if let duration {
            let work = DispatchWorkItem { [weak self] in
                guard let self else { return }
                if self.currentAction == action {
                    self.currentAction = .idle
                    self.onBubbleChanged?()
                }
            }
            actionResetWork = work
            DispatchQueue.main.asyncAfter(deadline: .now() + duration, execute: work)
        }
    }

    func showBubble(_ text: String, duration: TimeInterval = 2.6) {
        bubbleResetWork?.cancel()
        reactionBubble = text
        onBubbleChanged?()
        let work = DispatchWorkItem { [weak self] in
            self?.reactionBubble = nil
            self?.onBubbleChanged?()
        }
        bubbleResetWork = work
        DispatchQueue.main.asyncAfter(deadline: .now() + duration, execute: work)
    }

    func triggerLandingBounce() { landSquashTime = Date().timeIntervalSinceReferenceDate }

    func triggerPetted() {
        let lines = ["咩哈哈~ 摸头好舒服!", "再挠挠下巴嘛~", "被顺毛了，干劲 +100!", "呼噜呼噜~ 最喜欢你!"]
        performAction(.petted, bubble: lines.randomElement() ?? "咩~", duration: 2.6, jump: true, particleSymbols: ["❤️", "✨", "💕"])
    }

    func triggerEatSnack() {
        performAction(.eat, bubble: "啊呜~ 吃小蛋糕!", duration: 5.2, jump: false, particleSymbols: ["✨"])
        DispatchQueue.main.asyncAfter(deadline: .now() + 1.1) { [weak self] in
            guard self?.currentAction == .eat else { return }
            self?.spawnParticles(["✨", "·"], count: 3)
        }
        DispatchQueue.main.asyncAfter(deadline: .now() + 2.3) { [weak self] in
            guard self?.currentAction == .eat else { return }
            self?.showBubble("嚼嚼嚼~ 真香!", duration: 1.6)
            self?.spawnParticles(["✨", "·"], count: 3)
        }
        DispatchQueue.main.asyncAfter(deadline: .now() + 3.9) { [weak self] in
            guard self?.currentAction == .eat else { return }
            self?.showBubble("吃光光啦! 满足~", duration: 1.5)
            self?.jumpImpulseTime = Date().timeIntervalSinceReferenceDate
            self?.spawnParticles(["❤️", "✨", "⭐"], count: 4)
        }
    }

    func triggerStretch() {
        performAction(.stretch, bubble: "哈啊~ 伸个大懒腰!", duration: 2.4, jump: false, particleSymbols: ["✨"])
    }

    func triggerSpin() {
        performAction(.spin, bubble: "转圈圈~ 咩!", duration: 1.5, jump: true, particleSymbols: ["✨", "⭐", "🎵"])
    }

    func triggerDance() {
        performAction(.dance, bubble: "♪ 哒哒哒 跳支舞 ♪", duration: 3.8, jump: true, particleSymbols: ["🎵", "🎶", "✨"])
    }

    func triggerSleep() {
        performAction(.sleep, bubble: "困困的... 眯一会儿", duration: nil, jump: false)
        DispatchQueue.main.asyncAfter(deadline: .now() + 2.0) { [weak self] in
            if self?.currentAction == .sleep {
                self?.reactionBubble = nil
                self?.onBubbleChanged?()
            }
        }
    }

    func wakeUpIfSleeping() {
        if currentAction == .sleep {
            performAction(.happy, bubble: "咩?! 我没睡着!", duration: 1.8, jump: true, particleSymbols: ["✨"])
        }
    }

    // MARK: - Data Sync & Actions

    func refreshAll() {
        cli.run(["board", "--json"]) { [weak self] data, err in
            DispatchQueue.main.async {
                guard let self else { return }
                if let data, let decoded = try? JSONDecoder().decode(BoardPayload.self, from: data) {
                    self.board = decoded
                    self.connectionMessage = nil
                } else if self.usesMainApp {
                    self.board = nil
                    self.connectionMessage = err ?? "主程序未运行"
                }
                self.onBubbleChanged?()
            }
        }
        if usesMainApp { return }
        cli.run(["projects", "list", "--include-archived", "--json"]) { [weak self] data, _ in
            guard let data, let decoded = try? JSONDecoder().decode([ProjectItem].self, from: data) else { return }
            DispatchQueue.main.async { self?.projects = decoded }
        }
        cli.run(["settings", "get", "reminder_mode", "--json"]) { [weak self] data, _ in
            guard let data, let decoded = try? JSONDecoder().decode(SettingValue.self, from: data) else { return }
            DispatchQueue.main.async { self?.reminderMode = decoded.value == "banner" ? "banner" : "dialog" }
        }
    }

    func setUsesMainApp(_ enabled: Bool) {
        usesMainApp = enabled
        switchableCli?.useMainApp = enabled
        UserDefaults.standard.set(enabled, forKey: "pet_use_main_app")
        board = nil
        connectionMessage = nil
        refreshAll()
        let tip = enabled ? "已连接主系统" : "已切回独立清单"
        performAction(.happy, bubble: tip, duration: 2.0, jump: true)
    }

    func refreshDetectedAgents() {
        cli.run(["detect-agents"]) { [weak self] data, _ in
            guard let data, let decoded = try? JSONDecoder().decode(DetectAgentsPayload.self, from: data) else { return }
            DispatchQueue.main.async { self?.detectedAgents = decoded }
        }
    }

    func saveAIConfig(provider: String, agyModel: String, baseUrl: String, apiKey: String, model: String) {
        let updates: [(String, String)] = [
            ("ai_provider", provider),
            ("agy_model", agyModel),
            ("openai_base_url", baseUrl),
            ("openai_model", model),
        ]
        for (k, v) in updates { cli.run(["config", "set", k, v]) { _, _ in } }
        let trimmedKey = apiKey.trimmingCharacters(in: .whitespacesAndNewlines)
        if !trimmedKey.isEmpty { cli.run(["config", "set", "openai_api_key", trimmedKey]) { _, _ in } }
        DispatchQueue.main.asyncAfter(deadline: .now() + 0.35) { [weak self] in
            self?.refreshDetectedAgents()
            self?.performAction(.happy, bubble: "AI 引擎已切换!", duration: 2.0, jump: true)
        }
    }

    func saveSchedule(times: [String], useLaunchd: Bool) {
        var args = ["set-schedule", "--launchd", useLaunchd ? "1" : "0", "--times"]
        args.append(contentsOf: times)
        cli.run(args) { [weak self] _, _ in
            DispatchQueue.main.async {
                self?.refreshDetectedAgents()
                self?.performAction(.happy, bubble: "定时提醒已更新!", duration: 2.0, jump: true)
            }
        }
    }

    func checkDbFileChanged() {
        if usesMainApp {
            refreshAll()
            return
        }
        let dbPath = FileManager.default.homeDirectoryForCurrentUser.appendingPathComponent(".today-left/tasks.db").path
        guard let attrs = try? FileManager.default.attributesOfItem(atPath: dbPath),
              let mod = attrs[.modificationDate] as? Date else { return }
        if lastDbModDate == nil || mod != lastDbModDate {
            lastDbModDate = mod
            refreshAll()
        }
    }

    func smartAddTask(rawInput: String, fallbackProject: String?, fallbackPriority: String, fallbackDue: String?, status: String = "todo") {
        let tokens = rawInput.split(whereSeparator: \.isWhitespace).map(String.init)
        var titleParts: [String] = []
        var priority = fallbackPriority
        var due = fallbackDue
        var project = fallbackProject

        let fmt = DateFormatter()
        fmt.dateFormat = "yyyy-MM-dd"
        let cal = Calendar.current

        for tok in tokens {
            let lower = tok.lowercased()
            if lower == "!高" || lower == "!high" { priority = "high" }
            else if lower == "!中" || lower == "!medium" { priority = "medium" }
            else if lower == "!低" || lower == "!low" { priority = "low" }
            else if lower == "#今天" || lower == "#today" { due = fmt.string(from: Date()) }
            else if lower == "#明天" || lower == "#tomorrow" { due = fmt.string(from: cal.date(byAdding: .day, value: 1, to: Date()) ?? Date()) }
            else if lower == "#无" || lower == "#none" { due = nil }
            else if tok.hasPrefix("#"), tok.count == 11, fmt.date(from: String(tok.dropFirst())) != nil { due = String(tok.dropFirst()) }
            else if tok.hasPrefix("@"), tok.count > 1 { project = String(tok.dropFirst()) }
            else { titleParts.append(tok) }
        }

        let finalTitle = titleParts.joined(separator: " ").trimmingCharacters(in: .whitespacesAndNewlines)
        guard !finalTitle.isEmpty else { return }
        addTask(title: finalTitle, project: project, priority: priority, due: due, status: status)
    }

    func addTask(title: String, detail: String = "", project: String?, priority: String, due: String?, status: String = "todo") {
        var args = ["add", "--title", title, "--priority", priority, "--status", status, "--json"]
        if !detail.isEmpty { args += ["--detail", detail] }
        if let project, !project.isEmpty { args += ["--project", project] }
        if let due, !due.isEmpty { args += ["--due", due] }
        cli.run(args) { [weak self] _, _ in
            DispatchQueue.main.async {
                self?.refreshAll()
                let msg = status == "draft" ? "收到草稿! 等你确认~" : "记下啦~ 咩!"
                self?.performAction(.draft, bubble: msg, duration: 2.2, jump: true, particleSymbols: ["📝"])
            }
        }
    }

    func aiExtract(text: String, completion: @escaping (Bool) -> Void) {
        if usesMainApp {
            performAction(.draft, bubble: "请在主窗口整理", duration: 2.2)
            completion(false)
            return
        }
        let trimmed = text.trimmingCharacters(in: .whitespacesAndNewlines)
        guard !trimmed.isEmpty else { return }
        DispatchQueue.main.async {
            self.isAIWorking = true
            self.aiErrorText = nil
            self.performAction(.draft, bubble: "AI 拆解中... ✨", duration: 30.0, jump: true, particleSymbols: ["✨"])
        }
        cli.run(["ai-extract", "--text", trimmed, "--status", "draft", "--json"]) { [weak self] data, err in
            DispatchQueue.main.async {
                self?.isAIWorking = false
                if data != nil {
                    self?.refreshAll()
                    self?.performAction(.spin, bubble: "AI 拆好草稿啦~ ✨", duration: 2.6, jump: true, particleSymbols: ["✨", "🎉"])
                    completion(true)
                } else {
                    self?.aiErrorText = err ?? "AI 整理失败"
                    self?.performAction(.urgent, bubble: "AI 没连上，点设置检查~", duration: 2.5)
                    completion(false)
                }
            }
        }
    }

    func aiPolishWeekly(preset: String, includeIncomplete: Bool) {
        DispatchQueue.main.async {
            self.isAIWorking = true
            self.aiErrorText = nil
            self.performAction(.draft, bubble: "AI 润色周报中...", duration: 30.0, jump: true, particleSymbols: ["✨"])
        }
        var args = ["ai-weekly", "--preset", preset, "--json"]
        if includeIncomplete { args.append("--include-incomplete") }
        cli.run(args) { [weak self] data, err in
            DispatchQueue.main.async {
                self?.isAIWorking = false
                if let data, let decoded = try? JSONDecoder().decode(AIWeeklyPayload.self, from: data) {
                    self?.weeklyText = decoded.text
                    self?.weeklySuggestedName = decoded.suggestedFilename
                    self?.performAction(.dance, bubble: "AI 周报写好啦! 🎵", duration: 3.0, jump: true, particleSymbols: ["✨", "🎵"])
                } else {
                    self?.aiErrorText = err ?? "AI 周报生成失败"
                    self?.performAction(.urgent, bubble: "周报润色失败了~", duration: 2.5)
                }
            }
        }
    }

    func updateTask(id: Int, title: String, detail: String, priority: String, due: String?, project: String?) {
        var args = ["update", String(id), "--title", title, "--detail", detail, "--priority", priority]
        if let due, !due.isEmpty { args += ["--due", due] } else { args.append("--clear-due") }
        if let project, !project.isEmpty { args += ["--project", project] } else { args.append("--clear-project") }
        args.append("--json")
        cli.run(args) { [weak self] _, _ in
            DispatchQueue.main.async {
                self?.refreshAll()
                self?.performAction(.happy, bubble: "已更新~", duration: 1.8, jump: true)
            }
        }
    }

    func importDroppedText(_ raw: String) {
        if usesMainApp {
            addTask(title: String(raw.prefix(200)), project: nil, priority: "medium", due: nil, status: "todo")
            return
        }
        aiExtract(text: raw) { _ in }
    }

    func importDroppedFiles(_ urls: [URL]) {
        let status = usesMainApp ? "todo" : "draft"
        for url in urls.prefix(4) {
            addTask(title: "处理文件：\(url.lastPathComponent)", detail: "文件路径：\(url.path)", project: nil, priority: "medium", due: nil, status: status)
        }
    }

    func toggleDone(task: TaskItem) {
        let cmd = task.status == "done" ? "reopen" : "done"
        cli.run([cmd, String(task.id), "--json"]) { [weak self] _, _ in
            DispatchQueue.main.async {
                self?.refreshAll()
                if cmd == "done" {
                    self?.performAction(.spin, bubble: "太棒啦! 完成 +1 🎉", duration: 2.4, jump: true, particleSymbols: ["🎉", "✨", "⭐"])
                }
            }
        }
    }

    func confirmDraft(id: Int? = nil, all: Bool = false) {
        var args = ["confirm"]
        if all { args.append("--all") } else if let id { args.append(String(id)) }
        args.append("--json")
        cli.run(args) { [weak self] _, _ in
            DispatchQueue.main.async {
                self?.refreshAll()
                self?.performAction(.happy, bubble: "已确认入库! 咩~", duration: 2.4, jump: true, particleSymbols: ["✨"])
            }
        }
    }

    func discardDraft(id: Int) {
        cli.run(["discard", String(id), "--json"]) { [weak self] _, _ in DispatchQueue.main.async { self?.refreshAll() } }
    }

    func deleteTask(id: Int) {
        cli.run(["delete", String(id), "--json"]) { [weak self] _, _ in DispatchQueue.main.async { self?.refreshAll() } }
    }

    func createProject(name: String, summary: String) {
        cli.run(["projects", "create", "--name", name, "--summary", summary, "--json"]) { [weak self] _, _ in
            DispatchQueue.main.async { self?.refreshAll() }
        }
    }

    func toggleArchiveProject(_ project: ProjectItem) {
        cli.run(["projects", "update", String(project.id), "--archived", project.archived ? "0" : "1", "--json"]) { [weak self] _, _ in
            DispatchQueue.main.async { self?.refreshAll() }
        }
    }

    func deleteProject(_ project: ProjectItem) {
        cli.run(["projects", "delete", String(project.id), "--json"]) { [weak self] _, _ in
            DispatchQueue.main.async { self?.refreshAll() }
        }
    }

    func loadWeekly(preset: String, includeIncomplete: Bool) {
        var args = ["weekly", "--preset", preset, "--json"]
        if includeIncomplete { args.append("--include-incomplete") }
        cli.run(args) { [weak self] data, _ in
            guard let data, let decoded = try? JSONDecoder().decode(WeeklyPayload.self, from: data) else { return }
            DispatchQueue.main.async {
                self?.weeklyText = decoded.plainText
                self?.weeklySuggestedName = decoded.suggestedFilename
            }
        }
    }

    func triggerReminderCheck(slot: String = "manual", force: Bool = false) {
        if usesMainApp { return }
        var args = ["remind", "--slot", slot, "--json"]
        if force { args.append("--force") }
        cli.run(args) { [weak self] _, _ in DispatchQueue.main.async { self?.refreshAll() } }
    }

    func toggleReminderMode() {
        let next = reminderMode == "dialog" ? "banner" : "dialog"
        reminderMode = next
        cli.run(["settings", "set", "reminder_mode", next, "--json"]) { _, _ in }
        let tip = next == "dialog" ? "已切为强力确认弹窗" : "已切为温和横幅通知"
        performAction(.draft, bubble: tip, duration: 2.2, jump: true)
    }

    func toggleStrollEnabled() {
        strollEnabled.toggle()
        UserDefaults.standard.set(strollEnabled, forKey: "pet_stroll_enabled")
        if !strollEnabled {
            if currentAction == .walk { currentAction = .idle }
            facingLeft = false
            performAction(.idle, bubble: "好嘞，安静蹲守~", duration: 2.0)
        } else {
            performAction(.happy, bubble: "可以去桌面散步啦~", duration: 2.0, jump: true)
        }
    }
}
