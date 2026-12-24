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

---

## 维护规则

后续在本扩展模块上迭代或提交 PR 时，请统一遵循以下规范：

1. **与上游主项目严格隔离**：所有 macOS 桌面宠物、免密 CLI 与 Skill 改动均收敛在 `macos-pet/` 内，禁止修改 `app/`、`tests/`、`run.py` 的加密保险库与 Windows 打包逻辑；开发始终在独立功能分支进行，保持 `master` 与上游同步。
2. **保持单向分层边界**：
   - Python 层：`models.py`（纯逻辑、无 I/O）← `store.py` / `config.py` ← `ai_providers.py` ← `reminder.py` ← `cli/today_left_cli.py`（薄入口，禁止堆业务逻辑）；严禁引入第三方 pip 依赖（仅使用 Python 3 标准库）。
   - Swift 层：`Domain/` ← `Services/`（依赖 `CLIClientProtocol`）← `State/`（`AppState` 与独立 `PetBehaviorEngine`）← `UI/` ← `App/`；严禁引入外部 Swift 包依赖。
3. **禁止提交个人路径、密钥与构建产物**：源码和模板中不得出现硬编码 `/Users/<用户名>`、API Key、`tasks.db`、`config.json` 或 `dist/*.app`；所有用户路径必须通过 `Path.home()` / `FileManager.default.homeDirectoryForCurrentUser` / `Bundle.main` 动态解析。
4. **桌面交互与低能耗约束**：
   - 保持 `PetWindow` 紧贴宠物本体尺寸，状态气泡单独放在 `ignoresMouseEvents = true` 穿透窗中，避免遮挡其他窗口或阻挡拖动到屏幕四角。
   - 动画需遵循按状态自适应降频（静置/打盹 12fps、互动动作 30fps、隐藏到菜单栏时暂停帧循环）。
5. **改动后同步与验证门禁**：
   - 修改 `core/` 或 `cli/` 后必须运行 `bash macos-pet/skill/install.sh` 同步更新 `~/.agents/skills/today-left/scripts/` 与 `TodayLeftPet.app`。
   - 提交前必须通过三项检查：
     - `python3 -m unittest discover -s macos-pet/tests -v`
     - `bash macos-pet/macos/build_app.sh`（零错误编译）
     - `grep -rn "/Users/" macos-pet/ --exclude-dir=dist --exclude-dir=__pycache__`（无硬编码个人路径）
