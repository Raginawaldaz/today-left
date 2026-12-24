# today-left macOS 桌面宠物 & 跨 Agent Skill

[English](README.md)

基于 `today-left` 核心工作流（待确认草稿、今日五分组看板、项目管理、AI 智能拆解、周报生成）蒸馏扩展的 **macOS 原生桌面宠物 + 跨 Agent Skill + 本机免密 CLI**。

> **默认连接主系统**：先启动并登录主程序，桌宠通过 `~/.today-left/bridge.json` 读取当前账户清单。菜单可切回独立模式，继续使用 `~/.today-left/tasks.db`。跨 Agent Skill 仍只读写独立库。`macos-pet/` 仅依赖 Python 标准库与 macOS 原生 Swift/SwiftUI/AppKit（macOS 14+），零外部 pip 依赖。

---

## 核心特性

- **跨 Agent 通用 Skill（`skill/SKILL.md`）**：一次安装同时适配 Antigravity、Codex、Claude Code、Cursor 等所有支持 `SKILL.md` 的 Agent，共用同一份本地 SQLite 数据库（`~/.today-left/tasks.db`）。桌宠连接主系统时，Skill 写入的独立库不会自动出现在主程序清单里。
- **macOS 原生桌面悬浮宠物（`TodayLeftPet.app`）**：
  - 紧贴角色轮廓的可缩放透明悬浮窗（`56px–132px` 自由调节），支持拖到屏幕四角（含右上角），外部区域零点击遮挡。
  - **单击小羊**：围绕小羊绽放 **三选一弧形气泡**（`今日` / `AI 整理` / `周报`），靠顶边时自动向下翻转展开。
  - **右键小羊**：弹出暖奶油风自定义互动与设置卡（摸头、三段逐口吃蛋糕、跳舞、打盹、小/中/大尺寸、自主散步开关、AI 设置）。
  - **物理与交互**：鼠标轻蹭头顶触发摸头爱心、拖拽惯性摆荡与落地回弹、拖拽文字/文件给小羊自动生成草稿。
  - **全局快捷键**：`⌘⇧L` 呼出/收起看板，`⌘⇧P` 召唤/隐藏桌面小羊。
- **自动扫描本机 Agent 与可视化定时设置**：
  - 在应用内直接自动扫描本机已安装的 `Antigravity (agy)`、`Codex CLI`、`Claude Code` 以及 `自定义 OpenAI 兼容接口`（OpenAI / DeepSeek / 通义千问 / Ollama），可视化点选切换内置 AI 引擎与每日提醒时间（默认 `11:30`、`17:30`）。

---

## 分层架构

- **Python 核心层（`core/`）**：`models.py`（领域模型与格式化）→ `store.py`（`TaskStore` SQLite 仓储）→ `config.py`（配置与本机 Agent 扫描）→ `ai_providers.py`（`AIProvider` 策略抽象 + `AIService`）→ `reminder.py`（弹窗/横幅与 `launchd` 调度）→ `cli/today_left_cli.py`（薄 CLI 适配层）。
- **Swift 原生应用层（`macos/Sources/`）**：`Domain/`（DTO）→ `Services/`（`CLIClientProtocol`）→ `State/`（`AppState` 与独立 `PetBehaviorEngine`）→ `UI/`（`CreamTheme`、`PetCanvasView`、`OverlayViews`、`BoardCardView`）→ `App/`（`AppDelegate` 多窗口与热键编排）。
- **Skill 与自动化模板层（`skill/`）**：`SKILL.md`、`install.sh` 一键安装脚本、`templates/` 定时任务模板。

---

## 一键安装（macOS 14+）

```bash
bash macos-pet/skill/install.sh
```

## 运行测试

```bash
python3 -m unittest discover -s macos-pet/tests -v
```
