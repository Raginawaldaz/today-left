import SwiftUI
import AppKit

struct BoardCardView: View {
    @ObservedObject var state: AppState
    var onBackToOrbital: () -> Void
    var onSummonPet: () -> Void
    var onResizeForMode: (PetCardMode) -> Void
    var onCloseBoard: () -> Void

    @State private var quickTitle: String = ""
    @State private var quickPriority: String = "medium"
    @State private var quickDueMode: String = "today"
    @State private var showLater: Bool = false

    @State private var aiInputText: String = ""

    @State private var editingTask: TaskItem? = nil
    @State private var editTitle: String = ""
    @State private var editDetail: String = ""
    @State private var editPriority: String = "medium"
    @State private var editHasDue: Bool = false
    @State private var editDueDate: Date = Date()
    @State private var editProject: String = ""

    @State private var newProjectName: String = ""
    @State private var weeklyPreset: String = "this-week"
    @State private var includeIncomplete: Bool = false
    @State private var copiedFeedback: Bool = false

    // Visual Settings states
    @State private var selectedProvider: String = "agy"
    @State private var agyModelInput: String = ""
    @State private var openaiBaseInput: String = ""
    @State private var openaiKeyInput: String = ""
    @State private var openaiModelInput: String = ""
    @State private var time1Input: String = "11:30"
    @State private var time2Input: String = "17:30"
    @State private var useLaunchdAuto: Bool = true

    private func loadMiniSheep() -> NSImage? {
        if let url = Bundle.main.url(forResource: "sheep_menubar", withExtension: "png") {
            return NSImage(contentsOf: url)
        }
        return nil
    }

    var body: some View {
        ZStack {
            VStack(spacing: 0) {
                warmHeader
                Divider().overlay(CreamTheme.border.opacity(0.75))
                switch state.activeCardMode {
                case .today:
                    todayBody
                case .aiCapture:
                    aiCaptureBody
                case .weekly:
                    weeklyBody
                case .projects:
                    projectsBody
                case .settings:
                    settingsBody
                }
            }

            if let task = editingTask {
                taskEditorOverlay(task)
            }
        }
        .frame(width: state.activeCardMode.size.width, height: state.activeCardMode.size.height)
        .background(CreamTheme.cardBg)
        .clipShape(RoundedRectangle(cornerRadius: 18, style: .continuous))
        .overlay(
            RoundedRectangle(cornerRadius: 18, style: .continuous)
                .stroke(CreamTheme.border, lineWidth: 1.1)
        )
        .onAppear {
            state.refreshAll()
            if state.activeCardMode == .weekly {
                state.loadWeekly(preset: weeklyPreset, includeIncomplete: includeIncomplete)
            } else if state.activeCardMode == .settings {
                state.refreshDetectedAgents()
            }
        }
        .onChange(of: state.detectedAgents) { _, payload in
            guard let cfg = payload?.config else { return }
            selectedProvider = cfg.aiProvider
            agyModelInput = cfg.agyModel
            openaiBaseInput = cfg.openaiBaseUrl
            openaiModelInput = cfg.openaiModel
            if cfg.reminderTimes.count >= 1 { time1Input = cfg.reminderTimes[0] }
            if cfg.reminderTimes.count >= 2 { time2Input = cfg.reminderTimes[1] }
            useLaunchdAuto = payload?.automations.launchdActive ?? true
        }
    }

    private var warmHeader: some View {
        let counts = state.board?.counts
        let remaining = counts?.remaining ?? 0
        let done = counts?.doneToday ?? 0
        let total = done + remaining
        let ratio = total == 0 ? 0.0 : Double(done) / Double(total)

        return HStack(spacing: 8) {
            Button(action: onBackToOrbital) {
                Image(systemName: "chevron.left")
                    .font(.system(size: 11, weight: .bold))
                    .foregroundColor(CreamTheme.muted)
                    .frame(width: 24, height: 24)
                    .background(Color.white.opacity(0.85))
                    .clipShape(Circle())
                    .overlay(Circle().stroke(CreamTheme.border, lineWidth: 0.8))
            }
            .buttonStyle(.plain)
            .help("返回三选一气泡")

            if let img = loadMiniSheep() {
                Image(nsImage: img)
                    .resizable()
                    .frame(width: 24, height: 24)
            }

            VStack(alignment: .leading, spacing: 2) {
                Text(headerTitle(remaining: remaining))
                    .font(.system(size: 13.5, weight: .bold, design: .rounded))
                    .foregroundColor(CreamTheme.ink)
                if state.activeCardMode == .today {
                    HStack(spacing: 6) {
                        GeometryReader { geo in
                            ZStack(alignment: .leading) {
                                Capsule().fill(CreamTheme.border.opacity(0.5))
                                Capsule()
                                    .fill(remaining == 0 && done > 0 ? CreamTheme.mint : CreamTheme.honey)
                                    .frame(width: max(0, geo.size.width * ratio))
                            }
                        }
                        .frame(width: 66, height: 5)
                        Text("\(done)/\(total)")
                            .font(.system(size: 10, weight: .semibold, design: .rounded))
                            .foregroundColor(CreamTheme.muted)
                    }
                }
            }

            Spacer()

            if state.petHiddenInMenuBar {
                Button("召唤小羊") {
                    onSummonPet()
                }
                .font(.system(size: 10.5, weight: .bold, design: .rounded))
                .foregroundColor(.white)
                .padding(.horizontal, 8)
                .padding(.vertical, 4)
                .background(CreamTheme.honey)
                .clipShape(Capsule())
                .buttonStyle(.plain)
            }

            if state.activeCardMode == .today && !state.usesMainApp {
                iconHeaderBtn(icon: "folder", tip: "项目管理") {
                    state.activeCardMode = .projects
                    onResizeForMode(.projects)
                }
                iconHeaderBtn(icon: "slider.horizontal.3", tip: "AI 与自动化设置") {
                    state.activeCardMode = .settings
                    state.refreshDetectedAgents()
                    onResizeForMode(.settings)
                }
            } else if state.activeCardMode == .projects || state.activeCardMode == .settings {
                Button("返回待办") {
                    state.activeCardMode = .today
                    onResizeForMode(.today)
                }
                .font(.system(size: 11, weight: .semibold, design: .rounded))
                .foregroundColor(CreamTheme.honey)
                .buttonStyle(.plain)
            }

            Button(action: onCloseBoard) {
                Image(systemName: "xmark")
                    .font(.system(size: 10, weight: .bold))
                    .foregroundColor(CreamTheme.muted)
                    .frame(width: 22, height: 22)
                    .background(Color.white.opacity(0.85))
                    .clipShape(Circle())
                    .overlay(Circle().stroke(CreamTheme.border, lineWidth: 0.8))
            }
            .buttonStyle(.plain)
        }
        .padding(.horizontal, 12)
        .padding(.vertical, 10)
        .background(
            LinearGradient(
                colors: [CreamTheme.headerBg, CreamTheme.cardBg],
                startPoint: .top,
                endPoint: .bottom
            )
        )
    }

    private func iconHeaderBtn(icon: String, tip: String, tap: @escaping () -> Void) -> some View {
        Button(action: tap) {
            Image(systemName: icon)
                .font(.system(size: 11.5, weight: .semibold))
                .foregroundColor(CreamTheme.muted)
                .frame(width: 24, height: 24)
                .background(Color.white.opacity(0.85))
                .clipShape(Circle())
                .overlay(Circle().stroke(CreamTheme.border, lineWidth: 0.8))
        }
        .buttonStyle(.plain)
        .help(tip)
    }

    private func headerTitle(remaining: Int) -> String {
        switch state.activeCardMode {
        case .today: return remaining == 0 ? "今日已清空 ✨" : "今天还差 \(remaining) 件"
        case .aiCapture: return "AI 智能整理"
        case .weekly: return "周报摘要"
        case .projects: return "项目管理"
        case .settings: return "AI 与自动化设置"
        }
    }

    // MARK: - Today Body (Warm Cream Pastel!)

    private var todayBody: some View {
        VStack(spacing: 0) {
            // Sleek white capsule quick-add bar
            HStack(spacing: 6) {
                TextField("写下一件事（支持 !高 #明天 @项目）", text: $quickTitle)
                    .textFieldStyle(.plain)
                    .font(.system(size: 12.5, design: .rounded))
                    .foregroundColor(CreamTheme.ink)
                    .onSubmit(submitQuickAdd)

                Button(action: cyclePriority) {
                    Circle()
                        .fill(priorityColor(quickPriority))
                        .frame(width: 9, height: 9)
                }
                .buttonStyle(.plain)
                .help("优先级：\(priorityLabel(quickPriority))")

                Button(action: cycleDueMode) {
                    Text(dueLabel(quickDueMode))
                        .font(.system(size: 10, weight: .semibold, design: .rounded))
                        .foregroundColor(CreamTheme.muted)
                        .padding(.horizontal, 7)
                        .padding(.vertical, 2.5)
                        .background(CreamTheme.subtleBg)
                        .clipShape(Capsule())
                }
                .buttonStyle(.plain)

                Button(action: submitQuickAdd) {
                    Image(systemName: "arrow.up.circle.fill")
                        .font(.system(size: 18))
                        .foregroundColor(quickTitle.trimmingCharacters(in: .whitespaces).isEmpty ? CreamTheme.border : CreamTheme.honey)
                }
                .buttonStyle(.plain)
                .disabled(quickTitle.trimmingCharacters(in: .whitespaces).isEmpty)
            }
            .padding(.horizontal, 11)
            .padding(.vertical, 8)
            .background(CreamTheme.surfaceBg)
            .clipShape(RoundedRectangle(cornerRadius: 12, style: .continuous))
            .overlay(RoundedRectangle(cornerRadius: 12, style: .continuous).stroke(CreamTheme.border, lineWidth: 1))
            .shadow(color: Color.black.opacity(0.03), radius: 3, y: 1)
            .padding(.horizontal, 12)
            .padding(.top, 10)
            .padding(.bottom, 6)

            ScrollView {
                LazyVStack(alignment: .leading, spacing: 10) {
                    if let board = state.board {
                        if !board.drafts.isEmpty {
                            draftsSection(board.drafts)
                        }
                        if !board.overdue.isEmpty {
                            taskGroup("已逾期", tasks: board.overdue, accent: CreamTheme.coral)
                        }
                        if !board.dueToday.isEmpty {
                            taskGroup("今天到期", tasks: board.dueToday, accent: CreamTheme.honey)
                        }
                        if !board.inProgress.isEmpty {
                            taskGroup("进行中", tasks: board.inProgress, accent: CreamTheme.sky)
                        }
                        if !board.later.isEmpty {
                            VStack(alignment: .leading, spacing: 5) {
                                Button(action: { showLater.toggle() }) {
                                    HStack {
                                        Text("以后 (\(board.later.count))")
                                            .font(.system(size: 11, weight: .semibold, design: .rounded))
                                            .foregroundColor(CreamTheme.muted)
                                        Spacer()
                                        Image(systemName: showLater ? "chevron.down" : "chevron.right")
                                            .font(.system(size: 10))
                                            .foregroundColor(CreamTheme.muted)
                                    }
                                }
                                .buttonStyle(.plain)
                                if showLater {
                                    ForEach(board.later) { t in taskRow(t) }
                                }
                            }
                        }
                        if !board.doneToday.isEmpty {
                            taskGroup("今天已完成", tasks: board.doneToday, accent: CreamTheme.mint)
                        }
                        if board.drafts.isEmpty && board.overdue.isEmpty && board.dueToday.isEmpty && board.inProgress.isEmpty && board.later.isEmpty && board.doneToday.isEmpty {
                            VStack(spacing: 6) {
                                Text("🐑 今天还是空的")
                                    .font(.system(size: 13.5, weight: .bold, design: .rounded))
                                    .foregroundColor(CreamTheme.ink)
                                Text(state.usesMainApp ? "在上方记一笔，或到主窗口添加待办" : "在上方记一笔，或点「AI 整理」自动拆解待办")
                                    .font(.system(size: 11, design: .rounded))
                                    .foregroundColor(CreamTheme.muted)
                            }
                            .frame(maxWidth: .infinity)
                            .padding(.vertical, 42)
                        }
                    }
                }
                .padding(.horizontal, 12)
                .padding(.vertical, 8)
            }
        }
    }

    // MARK: - AI Capture Body

    private var aiCaptureBody: some View {
        VStack(alignment: .leading, spacing: 9) {
            Text("粘贴聊天记录或需求，AI 自动归类项目、优先级与日期：")
                .font(.system(size: 11, design: .rounded))
                .foregroundColor(CreamTheme.muted)

            TextEditor(text: $aiInputText)
                .font(.system(size: 12))
                .scrollContentBackground(.hidden)
                .padding(8)
                .frame(height: 92)
                .background(CreamTheme.surfaceBg)
                .clipShape(RoundedRectangle(cornerRadius: 12, style: .continuous))
                .overlay(RoundedRectangle(cornerRadius: 12, style: .continuous).stroke(CreamTheme.border, lineWidth: 1))

            Button(action: {
                state.aiExtract(text: aiInputText) { ok in
                    if ok { aiInputText = "" }
                }
            }) {
                HStack(spacing: 6) {
                    if state.isAIWorking {
                        ProgressView().controlSize(.small)
                    } else {
                        Image(systemName: "sparkles")
                    }
                    Text(state.isAIWorking ? "AI 正在整理..." : "交给 AI 拆解成草稿")
                }
                .font(.system(size: 12, weight: .bold, design: .rounded))
                .foregroundColor(.white)
                .frame(maxWidth: .infinity)
                .padding(.vertical, 8)
                .background(
                    (state.isAIWorking || aiInputText.trimmingCharacters(in: .whitespacesAndNewlines).isEmpty)
                    ? CreamTheme.honey.opacity(0.45)
                    : CreamTheme.honey
                )
                .clipShape(RoundedRectangle(cornerRadius: 10, style: .continuous))
            }
            .buttonStyle(.plain)
            .disabled(state.isAIWorking || aiInputText.trimmingCharacters(in: .whitespacesAndNewlines).isEmpty)

            if let err = state.aiErrorText {
                Text(err).font(.system(size: 10.5)).foregroundColor(CreamTheme.coral).lineLimit(2)
            }

            ScrollView {
                if let drafts = state.board?.drafts, !drafts.isEmpty {
                    draftsSection(drafts)
                } else {
                    Text("当前没有待确认草稿")
                        .font(.system(size: 11, design: .rounded))
                        .foregroundColor(CreamTheme.muted)
                        .frame(maxWidth: .infinity)
                        .padding(.top, 12)
                }
            }
        }
        .padding(12)
    }

    // MARK: - Weekly Body

    private var weeklyBody: some View {
        VStack(alignment: .leading, spacing: 9) {
            HStack(spacing: 6) {
                presetChip("本周", tag: "this-week")
                presetChip("上周", tag: "last-week")
                presetChip("近7天", tag: "last-7")
                Spacer()
                Button(action: {
                    state.aiPolishWeekly(preset: weeklyPreset, includeIncomplete: includeIncomplete)
                }) {
                    HStack(spacing: 4) {
                        if state.isAIWorking { ProgressView().controlSize(.mini) }
                        else { Image(systemName: "sparkles") }
                        Text(state.isAIWorking ? "润色中" : "AI 润色")
                    }
                    .font(.system(size: 11, weight: .bold, design: .rounded))
                    .foregroundColor(.white)
                    .padding(.horizontal, 10)
                    .padding(.vertical, 5)
                    .background(CreamTheme.berry)
                    .clipShape(Capsule())
                }
                .buttonStyle(.plain)
                .disabled(state.isAIWorking)
            }

            Toggle("附带未完成任务作参考", isOn: $includeIncomplete)
                .font(.system(size: 11, design: .rounded))
                .foregroundColor(CreamTheme.muted)
                .onChange(of: includeIncomplete) { _, newVal in
                    state.loadWeekly(preset: weeklyPreset, includeIncomplete: newVal)
                }

            TextEditor(text: $state.weeklyText)
                .font(.system(size: 11.5))
                .scrollContentBackground(.hidden)
                .padding(8)
                .background(CreamTheme.surfaceBg)
                .clipShape(RoundedRectangle(cornerRadius: 12, style: .continuous))
                .overlay(RoundedRectangle(cornerRadius: 12, style: .continuous).stroke(CreamTheme.border, lineWidth: 1))

            HStack(spacing: 8) {
                Button(copiedFeedback ? "已复制 ✓" : "复制周报") {
                    NSPasteboard.general.clearContents()
                    NSPasteboard.general.setString(state.weeklyText, forType: .string)
                    copiedFeedback = true
                    DispatchQueue.main.asyncAfter(deadline: .now() + 1.5) { copiedFeedback = false }
                }
                .font(.system(size: 11.5, weight: .semibold, design: .rounded))
                .foregroundColor(CreamTheme.ink)
                .padding(.horizontal, 12)
                .padding(.vertical, 6)
                .background(CreamTheme.subtleBg)
                .clipShape(Capsule())
                .buttonStyle(.plain)

                Button("导出 .txt") {
                    let panel = NSSavePanel()
                    panel.nameFieldStringValue = state.weeklySuggestedName
                    panel.allowedContentTypes = [.plainText]
                    if panel.runModal() == .OK, let url = panel.url {
                        try? state.weeklyText.write(to: url, atomically: true, encoding: .utf8)
                    }
                }
                .font(.system(size: 11.5, weight: .semibold, design: .rounded))
                .foregroundColor(CreamTheme.ink)
                .padding(.horizontal, 12)
                .padding(.vertical, 6)
                .background(CreamTheme.subtleBg)
                .clipShape(Capsule())
                .buttonStyle(.plain)
                Spacer()
            }
        }
        .padding(12)
        .onAppear {
            state.loadWeekly(preset: weeklyPreset, includeIncomplete: includeIncomplete)
        }
    }

    private func presetChip(_ title: String, tag: String) -> some View {
        let on = weeklyPreset == tag
        return Button(action: {
            weeklyPreset = tag
            state.loadWeekly(preset: tag, includeIncomplete: includeIncomplete)
        }) {
            Text(title)
                .font(.system(size: 11, weight: .semibold, design: .rounded))
                .foregroundColor(on ? .white : CreamTheme.muted)
                .padding(.horizontal, 9)
                .padding(.vertical, 4)
                .background(on ? CreamTheme.honey : CreamTheme.subtleBg)
                .clipShape(Capsule())
        }
        .buttonStyle(.plain)
    }

    // MARK: - Visual AI & Automation Settings Body (Auto-Detected Local Agents!)

    private var settingsBody: some View {
        ScrollView {
            VStack(alignment: .leading, spacing: 12) {
                // 1. Pet Size Slider
                VStack(alignment: .leading, spacing: 6) {
                    HStack {
                        Text("宠物大小")
                            .font(.system(size: 12, weight: .bold, design: .rounded))
                            .foregroundColor(CreamTheme.ink)
                        Spacer()
                        Text("\(Int(state.petSize)) px")
                            .font(.system(size: 11, weight: .semibold, design: .monospaced))
                            .foregroundColor(CreamTheme.honey)
                    }
                    Slider(
                        value: Binding(
                            get: { Double(state.petSize) },
                            set: { state.setPetSize(CGFloat($0)) }
                        ),
                        in: 56...132,
                        step: 2
                    )
                    .tint(CreamTheme.honey)
                }
                .padding(10)
                .background(CreamTheme.surfaceBg)
                .clipShape(RoundedRectangle(cornerRadius: 12, style: .continuous))
                .overlay(RoundedRectangle(cornerRadius: 12, style: .continuous).stroke(CreamTheme.border, lineWidth: 0.9))

                // 2. Auto-detected Local AI Agents
                VStack(alignment: .leading, spacing: 7) {
                    HStack {
                        Text("内置 AI 引擎（已自动扫描本机）")
                            .font(.system(size: 12, weight: .bold, design: .rounded))
                            .foregroundColor(CreamTheme.ink)
                        Spacer()
                        Button("重扫") { state.refreshDetectedAgents() }
                            .font(.system(size: 10.5, weight: .semibold))
                            .foregroundColor(CreamTheme.honey)
                            .buttonStyle(.plain)
                    }

                    if let agents = state.detectedAgents?.agents {
                        ForEach(agents) { ag in
                            let isSelected = selectedProvider == ag.id
                            Button(action: {
                                guard ag.available else { return }
                                selectedProvider = ag.id
                            }) {
                                HStack(spacing: 8) {
                                    Image(systemName: isSelected ? "checkmark.circle.fill" : "circle")
                                        .foregroundColor(isSelected ? CreamTheme.honey : CreamTheme.border)
                                    VStack(alignment: .leading, spacing: 1) {
                                        HStack(spacing: 5) {
                                            Text(ag.name)
                                                .font(.system(size: 12, weight: .semibold, design: .rounded))
                                                .foregroundColor(ag.available ? CreamTheme.ink : CreamTheme.muted)
                                            Circle()
                                                .fill(ag.available ? CreamTheme.mint : Color.gray.opacity(0.35))
                                                .frame(width: 6, height: 6)
                                        }
                                        Text(ag.note)
                                            .font(.system(size: 10))
                                            .foregroundColor(CreamTheme.muted)
                                    }
                                    Spacer()
                                }
                                .padding(8)
                                .background(isSelected ? CreamTheme.headerBg : CreamTheme.subtleBg.opacity(0.5))
                                .clipShape(RoundedRectangle(cornerRadius: 10, style: .continuous))
                                .overlay(
                                    RoundedRectangle(cornerRadius: 10, style: .continuous)
                                        .stroke(isSelected ? CreamTheme.honey.opacity(0.6) : Color.clear, lineWidth: 1)
                                )
                            }
                            .buttonStyle(.plain)
                            .disabled(!ag.available)
                        }
                    }

                    if selectedProvider == "openai" {
                        VStack(spacing: 6) {
                            TextField("Base URL (如 https://api.openai.com/v1)", text: $openaiBaseInput)
                                .textFieldStyle(.roundedBorder).font(.system(size: 11))
                            TextField("Model (如 gpt-4o-mini / qwen-plus)", text: $openaiModelInput)
                                .textFieldStyle(.roundedBorder).font(.system(size: 11))
                            SecureField(
                                (state.detectedAgents?.config.openaiApiKeySet ?? false) ? "API Key（已保存，留空不变）" : "API Key",
                                text: $openaiKeyInput
                            )
                            .textFieldStyle(.roundedBorder).font(.system(size: 11))
                        }
                        .padding(.top, 2)
                    }

                    Button("保存内置 AI 选择") {
                        state.saveAIConfig(
                            provider: selectedProvider,
                            agyModel: agyModelInput,
                            baseUrl: openaiBaseInput,
                            apiKey: openaiKeyInput,
                            model: openaiModelInput
                        )
                        openaiKeyInput = ""
                    }
                    .font(.system(size: 11.5, weight: .bold, design: .rounded))
                    .foregroundColor(.white)
                    .frame(maxWidth: .infinity)
                    .padding(.vertical, 7)
                    .background(CreamTheme.honey)
                    .clipShape(RoundedRectangle(cornerRadius: 9, style: .continuous))
                    .buttonStyle(.plain)
                }
                .padding(10)
                .background(CreamTheme.surfaceBg)
                .clipShape(RoundedRectangle(cornerRadius: 12, style: .continuous))
                .overlay(RoundedRectangle(cornerRadius: 12, style: .continuous).stroke(CreamTheme.border, lineWidth: 0.9))

                // 3. Automation Schedule & Backend
                VStack(alignment: .leading, spacing: 8) {
                    Text("定时 AI 提醒自动化")
                        .font(.system(size: 12, weight: .bold, design: .rounded))
                        .foregroundColor(CreamTheme.ink)

                    Toggle("本机后台自动运行（macOS launchd + 已选 AI）", isOn: $useLaunchdAuto)
                        .font(.system(size: 11.5, design: .rounded))
                        .foregroundColor(CreamTheme.ink)
                        .tint(CreamTheme.honey)

                    HStack(spacing: 8) {
                        Text("提醒时间").font(.system(size: 11)).foregroundColor(CreamTheme.muted)
                        TextField("11:30", text: $time1Input)
                            .textFieldStyle(.roundedBorder).font(.system(size: 11.5, design: .monospaced)).frame(width: 66)
                        Text("和").font(.system(size: 11)).foregroundColor(CreamTheme.muted)
                        TextField("17:30", text: $time2Input)
                            .textFieldStyle(.roundedBorder).font(.system(size: 11.5, design: .monospaced)).frame(width: 66)
                        Spacer()
                    }

                    HStack {
                        Text("提醒方式").font(.system(size: 11)).foregroundColor(CreamTheme.muted)
                        Spacer()
                        Button(state.reminderMode == "dialog" ? "强力确认弹窗" : "温和横幅通知") {
                            state.toggleReminderMode()
                        }
                        .font(.system(size: 11, weight: .semibold, design: .rounded))
                        .foregroundColor(CreamTheme.honey)
                        .padding(.horizontal, 10)
                        .padding(.vertical, 4)
                        .background(CreamTheme.headerBg)
                        .clipShape(Capsule())
                        .buttonStyle(.plain)
                    }

                    if state.detectedAgents?.automations.antigravitySidecarsReady == true {
                        Text("注：Antigravity 原生定时任务也已就绪，可在 Antigravity 的 Automations 面板中单独开关。")
                            .font(.system(size: 10))
                            .foregroundColor(CreamTheme.muted)
                    }

                    Button("应用定时设置") {
                        state.saveSchedule(times: [time1Input, time2Input], useLaunchd: useLaunchdAuto)
                    }
                    .font(.system(size: 11.5, weight: .bold, design: .rounded))
                    .foregroundColor(CreamTheme.ink)
                    .frame(maxWidth: .infinity)
                    .padding(.vertical, 7)
                    .background(CreamTheme.subtleBg)
                    .clipShape(RoundedRectangle(cornerRadius: 9, style: .continuous))
                    .buttonStyle(.plain)
                }
                .padding(10)
                .background(CreamTheme.surfaceBg)
                .clipShape(RoundedRectangle(cornerRadius: 12, style: .continuous))
                .overlay(RoundedRectangle(cornerRadius: 12, style: .continuous).stroke(CreamTheme.border, lineWidth: 0.9))
            }
            .padding(12)
        }
    }

    // MARK: - Projects Body

    private var projectsBody: some View {
        VStack(spacing: 8) {
            HStack(spacing: 6) {
                TextField("新项目名称...", text: $newProjectName)
                    .textFieldStyle(.roundedBorder)
                    .font(.system(size: 12))
                Button("添加") {
                    let n = newProjectName.trimmingCharacters(in: .whitespaces)
                    guard !n.isEmpty else { return }
                    state.createProject(name: n, summary: "")
                    newProjectName = ""
                }
                .font(.system(size: 11.5, weight: .bold, design: .rounded))
                .foregroundColor(.white)
                .padding(.horizontal, 10)
                .padding(.vertical, 5)
                .background(CreamTheme.honey)
                .clipShape(Capsule())
                .buttonStyle(.plain)
                .disabled(newProjectName.trimmingCharacters(in: .whitespaces).isEmpty)
            }
            .padding(.horizontal, 12)
            .padding(.top, 10)

            ScrollView {
                LazyVStack(spacing: 6) {
                    ForEach(state.projects) { p in
                        HStack {
                            Text(p.name)
                                .font(.system(size: 12.5, weight: .semibold, design: .rounded))
                                .foregroundColor(p.archived ? CreamTheme.muted : CreamTheme.ink)
                            Text("\(p.openCount)")
                                .font(.system(size: 10, weight: .semibold))
                                .foregroundColor(CreamTheme.muted)
                                .padding(.horizontal, 6)
                                .padding(.vertical, 1)
                                .background(CreamTheme.subtleBg)
                                .clipShape(Capsule())
                            Spacer()
                            Button(p.archived ? "恢复" : "归档") { state.toggleArchiveProject(p) }
                                .font(.system(size: 10.5)).foregroundColor(CreamTheme.muted).buttonStyle(.plain)
                            Button(action: { state.deleteProject(p) }) {
                                Image(systemName: "trash").font(.system(size: 11)).foregroundColor(CreamTheme.coral)
                            }
                            .buttonStyle(.plain)
                        }
                        .padding(.horizontal, 10)
                        .padding(.vertical, 8)
                        .background(CreamTheme.surfaceBg)
                        .clipShape(RoundedRectangle(cornerRadius: 10, style: .continuous))
                        .overlay(RoundedRectangle(cornerRadius: 10, style: .continuous).stroke(CreamTheme.border.opacity(0.8), lineWidth: 0.8))
                    }
                }
                .padding(.horizontal, 12)
                .padding(.bottom, 10)
            }
        }
    }

    // MARK: - Helpers & Shared Rows

    private func cyclePriority() {
        switch quickPriority {
        case "medium": quickPriority = "high"
        case "high": quickPriority = "low"
        default: quickPriority = "medium"
        }
    }

    private func cycleDueMode() {
        switch quickDueMode {
        case "today": quickDueMode = "tomorrow"
        case "tomorrow": quickDueMode = "none"
        default: quickDueMode = "today"
        }
    }

    private func priorityLabel(_ p: String) -> String {
        switch p {
        case "high": return "高"
        case "low": return "低"
        default: return "中"
        }
    }

    private func priorityColor(_ p: String) -> Color {
        switch p {
        case "high": return CreamTheme.coral
        case "low": return CreamTheme.muted
        default: return CreamTheme.sky
        }
    }

    private func dueLabel(_ mode: String) -> String {
        switch mode {
        case "today": return "今天"
        case "tomorrow": return "明天"
        default: return "无期"
        }
    }

    private func submitQuickAdd() {
        let trimmed = quickTitle.trimmingCharacters(in: .whitespacesAndNewlines)
        guard !trimmed.isEmpty else { return }
        let cal = Calendar.current
        let fmt = DateFormatter()
        fmt.dateFormat = "yyyy-MM-dd"
        let dueStr: String? = {
            switch quickDueMode {
            case "today": return fmt.string(from: Date())
            case "tomorrow": return fmt.string(from: cal.date(byAdding: .day, value: 1, to: Date()) ?? Date())
            default: return nil
            }
        }()
        state.smartAddTask(rawInput: trimmed, fallbackProject: nil, fallbackPriority: quickPriority, fallbackDue: dueStr)
        quickTitle = ""
    }

    private func draftsSection(_ drafts: [TaskItem]) -> some View {
        VStack(alignment: .leading, spacing: 6) {
            HStack {
                Label("待确认草稿 (\(drafts.count))", systemImage: "sparkles")
                    .font(.system(size: 11, weight: .bold, design: .rounded))
                    .foregroundColor(CreamTheme.honey)
                Spacer()
                Button("全部确认") { state.confirmDraft(all: true) }
                    .font(.system(size: 10.5, weight: .bold, design: .rounded))
                    .foregroundColor(.white)
                    .padding(.horizontal, 8)
                    .padding(.vertical, 3)
                    .background(CreamTheme.honey)
                    .clipShape(Capsule())
                    .buttonStyle(.plain)
            }
            ForEach(drafts) { item in
                HStack(spacing: 8) {
                    VStack(alignment: .leading, spacing: 2) {
                        Text(item.title)
                            .font(.system(size: 12, weight: .semibold, design: .rounded))
                            .foregroundColor(CreamTheme.ink)
                        if item.projectName != nil || item.dueDate != nil {
                            HStack(spacing: 5) {
                                if let proj = item.projectName {
                                    Text(proj).font(.system(size: 9.5, weight: .medium)).foregroundColor(CreamTheme.honey)
                                }
                                if let due = item.dueDate {
                                    Text(due).font(.system(size: 9.5)).foregroundColor(CreamTheme.muted)
                                }
                            }
                        }
                    }
                    .frame(maxWidth: .infinity, alignment: .leading)
                    .contentShape(Rectangle())
                    .onTapGesture { openEditor(item) }

                    Button(action: { state.confirmDraft(id: item.id) }) {
                        Image(systemName: "checkmark.circle.fill").font(.system(size: 15)).foregroundColor(CreamTheme.mint)
                    }
                    .buttonStyle(.plain)
                    Button(action: { state.discardDraft(id: item.id) }) {
                        Image(systemName: "xmark.circle").font(.system(size: 14)).foregroundColor(CreamTheme.muted)
                    }
                    .buttonStyle(.plain)
                }
                .padding(.horizontal, 9)
                .padding(.vertical, 7)
                .background(CreamTheme.surfaceBg)
                .clipShape(RoundedRectangle(cornerRadius: 10, style: .continuous))
            }
        }
        .padding(9)
        .background(CreamTheme.headerBg)
        .clipShape(RoundedRectangle(cornerRadius: 12, style: .continuous))
        .overlay(RoundedRectangle(cornerRadius: 12, style: .continuous).stroke(CreamTheme.honey.opacity(0.3), lineWidth: 1))
    }

    private func taskGroup(_ title: String, tasks: [TaskItem], accent: Color) -> some View {
        VStack(alignment: .leading, spacing: 6) {
            HStack(spacing: 5) {
                Circle().fill(accent).frame(width: 6, height: 6)
                Text(title)
                    .font(.system(size: 11, weight: .bold, design: .rounded))
                    .foregroundColor(CreamTheme.muted)
                Text("\(tasks.count)")
                    .font(.system(size: 10, weight: .semibold))
                    .foregroundColor(CreamTheme.muted.opacity(0.8))
                Spacer()
            }
            ForEach(tasks) { t in taskRow(t) }
        }
    }

    private func taskRow(_ task: TaskItem) -> some View {
        let isDone = task.status == "done"
        return HStack(alignment: .center, spacing: 9) {
            Button(action: { state.toggleDone(task: task) }) {
                Image(systemName: isDone ? "checkmark.circle.fill" : "circle")
                    .font(.system(size: 15, weight: .medium))
                    .foregroundColor(isDone ? CreamTheme.mint : priorityColor(task.priority))
            }
            .buttonStyle(.plain)

            VStack(alignment: .leading, spacing: 2) {
                Text(task.title)
                    .font(.system(size: 12.5, weight: .medium, design: .rounded))
                    .strikethrough(isDone, color: CreamTheme.muted)
                    .foregroundColor(isDone ? CreamTheme.muted : CreamTheme.ink)
                    .lineLimit(2)

                if task.projectName != nil || task.dueDate != nil {
                    HStack(spacing: 6) {
                        if let proj = task.projectName {
                            Text(proj)
                                .font(.system(size: 9.5, weight: .semibold, design: .rounded))
                                .foregroundColor(CreamTheme.honey)
                                .padding(.horizontal, 5)
                                .padding(.vertical, 1)
                                .background(CreamTheme.headerBg)
                                .clipShape(Capsule())
                        }
                        if let due = task.dueDate {
                            Text(due)
                                .font(.system(size: 9.5, design: .rounded))
                                .foregroundColor(CreamTheme.muted)
                        }
                    }
                }
            }
            .frame(maxWidth: .infinity, alignment: .leading)
            .contentShape(Rectangle())
            .onTapGesture { openEditor(task) }

            Button(action: { state.deleteTask(id: task.id) }) {
                Image(systemName: "trash")
                    .font(.system(size: 11))
                    .foregroundColor(CreamTheme.muted.opacity(0.55))
            }
            .buttonStyle(.plain)
        }
        .padding(.horizontal, 10)
        .padding(.vertical, 8)
        .background(CreamTheme.surfaceBg)
        .clipShape(RoundedRectangle(cornerRadius: 11, style: .continuous))
        .overlay(RoundedRectangle(cornerRadius: 11, style: .continuous).stroke(CreamTheme.border.opacity(0.85), lineWidth: 0.9))
        .shadow(color: Color.black.opacity(0.025), radius: 2, y: 1)
    }

    private func openEditor(_ task: TaskItem) {
        editTitle = task.title
        editDetail = task.detail
        editPriority = task.priority
        editProject = task.projectName ?? ""
        if let d = task.dueDate {
            let fmt = DateFormatter()
            fmt.dateFormat = "yyyy-MM-dd"
            editDueDate = fmt.date(from: d) ?? Date()
            editHasDue = true
        } else {
            editDueDate = Date()
            editHasDue = false
        }
        editingTask = task
    }

    private func taskEditorOverlay(_ task: TaskItem) -> some View {
        ZStack {
            Color.black.opacity(0.22).onTapGesture { editingTask = nil }

            VStack(alignment: .leading, spacing: 8) {
                HStack {
                    Text("编辑任务").font(.system(size: 13, weight: .bold, design: .rounded)).foregroundColor(CreamTheme.ink)
                    Spacer()
                    Button(action: { editingTask = nil }) {
                        Image(systemName: "xmark.circle.fill").foregroundColor(CreamTheme.muted)
                    }
                    .buttonStyle(.plain)
                }

                TextField("标题", text: $editTitle).textFieldStyle(.roundedBorder).font(.system(size: 12))

                TextEditor(text: $editDetail)
                    .font(.system(size: 11.5))
                    .frame(height: 54)
                    .padding(4)
                    .background(CreamTheme.subtleBg)
                    .cornerRadius(8)

                HStack {
                    Picker("", selection: $editPriority) {
                        Text("高").tag("high")
                        Text("中").tag("medium")
                        Text("低").tag("low")
                    }
                    .labelsHidden()
                    .frame(width: 68)

                    Picker("", selection: $editProject) {
                        Text("无项目").tag("")
                        ForEach(state.projects) { p in Text(p.name).tag(p.name) }
                    }
                    .labelsHidden()
                }
                .controlSize(.small)

                Toggle("截止日期", isOn: $editHasDue).font(.system(size: 11.5))
                if editHasDue {
                    DatePicker("", selection: $editDueDate, displayedComponents: .date)
                        .labelsHidden().controlSize(.small)
                }

                HStack {
                    Spacer()
                    Button("取消") { editingTask = nil }.controlSize(.small)
                    Button("保存") {
                        let t = editTitle.trimmingCharacters(in: .whitespacesAndNewlines)
                        guard !t.isEmpty else { return }
                        let fmt = DateFormatter()
                        fmt.dateFormat = "yyyy-MM-dd"
                        let dueStr = editHasDue ? fmt.string(from: editDueDate) : nil
                        state.updateTask(
                            id: task.id,
                            title: t,
                            detail: editDetail,
                            priority: editPriority,
                            due: dueStr,
                            project: editProject.isEmpty ? nil : editProject
                        )
                        editingTask = nil
                    }
                    .buttonStyle(.borderedProminent)
                    .tint(CreamTheme.honey)
                    .controlSize(.small)
                }
            }
            .padding(14)
            .frame(width: 274)
            .background(CreamTheme.cardBg)
            .clipShape(RoundedRectangle(cornerRadius: 14, style: .continuous))
            .overlay(RoundedRectangle(cornerRadius: 14, style: .continuous).stroke(CreamTheme.border, lineWidth: 1))
            .shadow(color: .black.opacity(0.20), radius: 12, y: 4)
        }
    }
}
