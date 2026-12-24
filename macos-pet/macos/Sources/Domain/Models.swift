import Foundation
import AppKit

struct BoardCounts: Codable, Equatable {
    let drafts: Int
    let overdue: Int
    let dueToday: Int
    let inProgress: Int
    let later: Int
    let doneToday: Int
    let remaining: Int
    let unconfirmedTotal: Int

    enum CodingKeys: String, CodingKey {
        case drafts, overdue, later, remaining
        case dueToday = "due_today"
        case inProgress = "in_progress"
        case doneToday = "done_today"
        case unconfirmedTotal = "unconfirmed_total"
    }
}

struct TaskItem: Codable, Identifiable, Equatable {
    let id: Int
    let projectId: Int?
    let projectName: String?
    let title: String
    let detail: String
    let priority: String
    let dueDate: String?
    let status: String
    let createdAt: String
    let completedAt: String?

    enum CodingKeys: String, CodingKey {
        case id, title, detail, priority, status
        case projectId = "project_id"
        case projectName = "project_name"
        case dueDate = "due_date"
        case createdAt = "created_at"
        case completedAt = "completed_at"
    }
}

struct ProjectItem: Codable, Identifiable, Equatable {
    let id: Int
    let name: String
    let summary: String
    let archived: Bool
    let createdAt: String
    let openCount: Int
    let draftCount: Int

    enum CodingKeys: String, CodingKey {
        case id, name, summary, archived
        case createdAt = "created_at"
        case openCount = "open_count"
        case draftCount = "draft_count"
    }
}

struct BoardPayload: Codable, Equatable {
    let today: String
    let drafts: [TaskItem]
    let overdue: [TaskItem]
    let dueToday: [TaskItem]
    let inProgress: [TaskItem]
    let later: [TaskItem]
    let doneToday: [TaskItem]
    let counts: BoardCounts
    let needsReminder: Bool
    let snoozeUntil: String?

    enum CodingKeys: String, CodingKey {
        case today, drafts, overdue, later, counts
        case dueToday = "due_today"
        case inProgress = "in_progress"
        case doneToday = "done_today"
        case needsReminder = "needs_reminder"
        case snoozeUntil = "snooze_until"
    }
}

struct WeeklyRange: Codable {
    let start: String
    let end: String
}

struct WeeklyPayload: Codable {
    let range: WeeklyRange
    let plainText: String
    let suggestedFilename: String

    enum CodingKeys: String, CodingKey {
        case range
        case plainText = "plain_text"
        case suggestedFilename = "suggested_filename"
    }
}

struct AIWeeklyPayload: Codable {
    let range: WeeklyRange
    let text: String
    let suggestedFilename: String

    enum CodingKeys: String, CodingKey {
        case range, text
        case suggestedFilename = "suggested_filename"
    }
}

struct SettingValue: Codable {
    let key: String
    let value: String
}

struct DetectedAgent: Codable, Identifiable, Equatable {
    let id: String
    let name: String
    let available: Bool
    let path: String
    let note: String
}

struct DetectedConfig: Codable, Equatable {
    let aiProvider: String
    let agyModel: String
    let openaiBaseUrl: String
    let openaiApiKeySet: Bool
    let openaiModel: String
    let reminderTimes: [String]
    let automationBackend: String
    let weeklyReportPrompt: String

    enum CodingKeys: String, CodingKey {
        case aiProvider = "ai_provider"
        case agyModel = "agy_model"
        case openaiBaseUrl = "openai_base_url"
        case openaiApiKeySet = "openai_api_key_set"
        case openaiModel = "openai_model"
        case reminderTimes = "reminder_times"
        case automationBackend = "automation_backend"
        case weeklyReportPrompt = "weekly_report_prompt"
    }
}

struct DetectedAutomations: Codable, Equatable {
    let launchdInstalled: Bool
    let launchdActive: Bool
    let antigravitySidecarsReady: Bool

    enum CodingKeys: String, CodingKey {
        case launchdInstalled = "launchd_installed"
        case launchdActive = "launchd_active"
        case antigravitySidecarsReady = "antigravity_sidecars_ready"
    }
}

struct DetectAgentsPayload: Codable, Equatable {
    let agents: [DetectedAgent]
    let currentProvider: String
    let config: DetectedConfig
    let automations: DetectedAutomations

    enum CodingKeys: String, CodingKey {
        case agents, config, automations
        case currentProvider = "current_provider"
    }
}

enum SheepAction: Equatable {
    case idle
    case draft
    case urgent
    case happy
    case sleep
    case eat
    case walk
    case carry
    case stretch
    case spin
    case dance
    case petted
}

enum PetCardMode: Equatable {
    case today
    case aiCapture
    case weekly
    case projects
    case settings

    var size: NSSize {
        switch self {
        case .today: return NSSize(width: 320, height: 344)
        case .aiCapture: return NSSize(width: 320, height: 322)
        case .weekly: return NSSize(width: 326, height: 344)
        case .projects: return NSSize(width: 300, height: 300)
        case .settings: return NSSize(width: 336, height: 420)
        }
    }
}

enum DockEdge: String, Codable, Equatable {
    case none
    case left
    case right
}

enum OrbitalPlacement: Equatable {
    case topArc
    case bottomArc
    case leftHug
    case rightHug

    var panelSize: NSSize {
        switch self {
        case .topArc, .bottomArc: return NSSize(width: 224, height: 84)
        case .leftHug, .rightHug: return NSSize(width: 132, height: 132)
        }
    }
}

struct FloatingParticle: Identifiable {
    let id = UUID()
    let symbol: String
    let startTime: TimeInterval
    let offsetX: CGFloat
    let driftX: CGFloat
    let rise: CGFloat
    let duration: TimeInterval
}
