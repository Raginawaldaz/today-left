<div align="center">
  <img src="app/static/brand.png" width="128" alt="today-left" />
  <h1>today-left</h1>
  <p>今天还剩什么</p>
  <p><a href="README.md">English</a></p>
</div>

每日工作清单。打开后先登录或注册账户，再看今天还差哪些事没做。可以手动写任务，也可以选择接入 LLM，把一段文字或截图整理成项目名称、内容和待办。

## 快速开始

- Windows
- Python 3.11
- 虚拟环境目录固定为 `venv`

```powershell
cd D:\today-left
python -m venv venv
.\venv\Scripts\python.exe -m pip install -r requirements-dev.txt
```

直接调用 `venv` 里的 Python，不必先激活。

双击 `run.bat`，或：

```powershell
.\venv\Scripts\python.exe run.py
```

打开桌面窗口后，右下角会出现小羊。未登录时它只提示先登录；登录后可以点小羊查看今日清单、勾选完成或快速记一笔。主窗口关到托盘后，小羊仍留在桌面上。设置页可以关闭桌宠，关闭后小羊不会出现，也可以调节大小、换图片和名字。

只启动本机服务、不打开窗口：

```powershell
.\venv\Scripts\python.exe run.py --no-window --port 8000
```

然后访问 `http://127.0.0.1:8000`。

## 日常使用

- 今日页按已逾期、今天到期、进行中、以后、今天已完成分组
- 没做完的事会留到第二天
- 左侧可以管理项目；删除项目后，任务会保留为无项目
- 设置页可选择是否打开桌宠，也可调节大小、换图片和名字。不配置也能手动使用
- 周报导出 `.txt` 时，桌面窗口会先让你选择保存目录，确认后写入该目录
- 可以为项目关联本地 Git 仓库。生成周报时按所选日期只读汇总提交元数据，不会复制仓库，也不会读取源码 diff

智能录入会先给出草稿，确认后才写入清单。支持粘贴文字；若模型支持图片，还可以 Ctrl+V 粘贴截图，或拖拽、选择 PNG / JPG / WebP 图片。

## 账户与本机数据

第一次使用先注册。之后每次打开程序都需要登录，不会记住登录状态。登录页可以勾选“记住我”，下次会自动填入上次的用户名和密码，仍需自己点登录。

- 用户名和密码只存在本机
- 账户表里的密码只保存不可逆哈希
- 勾选记住我后，用户名和密码会用当前 Windows 用户的本机保护加密保存，供下次自动填充
- 每个账户的项目、任务和 LLM 配置单独加密保存
- 忘记密码后无法恢复该账户的数据
- 以前未加密的 `today-left.db` 和 `config.json` 不会自动导入，新账户从空清单开始

本机文件：

- 源码运行把账户、加密清单和日志写在项目里的 `data/`
- 账户表在 `data/accounts.json`
- 各账户的加密数据在 `data/vaults/`
- 记住的登录凭据在 `data/remember_login.bin`
- 自定义桌宠的名字和图片在 `data/pet_custom/`

## 智能录入与 LLM

在设置页填写：

- 接口地址
- API Key
- 模型名
- 是否支持图片输入

可用 OpenAI 兼容接口，例如：

- OpenAI：`https://api.openai.com/v1`
- 通义千问：`https://dashscope.aliyuncs.com/compatible-mode/v1`
- 本地 Ollama：`http://localhost:11434/v1`

API Key 按当前登录账户加密保存在本机，不会显示在页面上。修改接口地址后需要重新填写 Key。不同账户的 LLM 配置互不影响。

使用智能录入时，输入的文字、截图和已有项目名会发给所配置的服务商。敏感内容请手动录入，或改用本地模型。本机加密只保护落盘文件，不改变这一发送行为。

## 打包

```powershell
.\build.bat
```

脚本会安装开发依赖、运行测试，然后用 PyInstaller 生成单个文件：

`dist\today-left.exe`

可以把这个 exe 复制到桌面后直接双击运行。打包后的数据目录按下面规则查找或创建：

- 在本机固定磁盘的根目录查找名为 `today-left` 的文件夹，优先使用非 C 盘；有 D 盘时先看 D
- 找到后使用其中的 `data/`
- 各个盘都没有时，在首选非 C 盘创建 `today-left\data`；只有 C 盘时创建 `C:\today-left\data`
- 查找时只确认根目录下是否已有这个文件夹，不会扫描盘里的其他文件
- 若 `D:\today-left`（或其他非 C 盘根目录下的 `today-left`）已经存在，exe 会继续使用其中的 `data/`
- 重新打包或升级不会清掉已有 `data/` 里的文件

## 测试

```powershell
.\venv\Scripts\python.exe -m pytest -q
```

## 桌面小羊

Windows 桌面端自带小羊：登录后读取当前账户的加密清单，不另存明文任务。小羊会呼吸、按任务状态跳动，空闲时也可能散步、吃蛋糕或打盹。右键可以摸头、喂食、跳舞、打盹，并开关自主散步。把小羊拖到屏幕最左或最右后，它会侧过身只探出脑袋；鼠标悬停或点击后再站回全身，拖离边缘则恢复普通显示。位置、显隐、是否打开、大小、是否自主散步和贴边探头记在 `data/pet.json`。

登录后，今日卡片可以记下事情，或把一条任务交给本机 Agent。底部输入框支持多行：回车记下，Shift+回车换行，Ctrl+回车交给当前选中的 Agent。记下时第一行可以加标记：`!高` `!中` `!低` 设优先级，`#今天` `#明天` `#无` 或 `#2026-12-31` 设截止日期，`@项目名` 归入项目（没有就自动新建）。不写日期仍默认今天。

把文字、截图或 `.txt` / `.md` 文件拖到小羊身上，会打开主窗口的智能录入并预填内容，确认后再点“开始整理”。未登录时小羊只提示先登录。

每天 11:30 和 17:30，如果还有逾期、今天到期或进行中的事项，小羊会用气泡汇总一次；小羊隐藏时改为右下角卡片。卡片会扫描本机的 Claude Code、Cursor Agent、Antigravity（`agy`）、CodeBuddy、Pi、DeepSeek Harness（`dsh`）、Kimi Code、MiniMax Code、Codex CLI、Grok Build、Muse Code、ZCode、GitHub Copilot CLI、Gemini CLI、Qoder、Qoder CN 和 TRAE CLI，下拉里只出现当前能调用的项。today-left 只直接启动这些官方 CLI，不读取、不保存它们的登录凭据，请先在终端完成各自登录。CodeBuddy 会优先调用官方独立 CLI；未安装独立 CLI 时，会自动使用 WorkBuddy 桌面端自带的 `codebuddy` 无头内核（该 CLI 首次使用仍需登录一次）。任务所属项目若已关联本地文件夹会用该目录，否则会请你选一个文件夹。启动前会确认目录；Agent 会以当前 Windows 用户权限在该目录工作，并可能改文件。程序不会加上跳过权限检查的参数，所以需要跑命令的步骤可能被拒绝，结果里会显示出来。敏感目录不要随手交出去。同一时间只执行一件事。把某条任务交给 Agent 后，运行状态和结果会出现在该任务下面；每张结果卡右上角可以用 `-` 收起、`+` 再展开。底部输入框直接交给 Agent 时，状态卡仍在输入区上方。可在对应状态卡里取消正在执行的任务。上次选中的 Agent 记在 `data/pet.json`。

设置页可以调节 Windows 桌宠大小、把桌宠移回屏幕中间、改名字，并上传透明背景的 PNG 或 WebP。待机图必传；开心、着急、有草稿可以不传，没传时用待机图。图片会裁掉透明边，再缩放到 360x360。自定义图片和名字按本机保存在 `data/pet_custom/`，登录前也要显示，所以不按账户分开。恢复默认小羊后，外观和台词回到原来的样子。

## 许可

本项目使用 [MIT License](LICENSE)，版权归 Reynolds 所有。
