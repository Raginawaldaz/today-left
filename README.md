# today-left

每日工作清单。打开后先看今天还差哪些事没做。可以手动写任务，也可以选择接入 LLM，把一段文字或截图整理成项目名称、内容和待办。

## 环境

- Windows
- Python 3.11
- 虚拟环境目录固定为 `venv`

```powershell
cd D:\today-left
python -m venv venv
.\venv\Scripts\python.exe -m pip install -r requirements-dev.txt
```

直接调用 `venv` 里的 Python，不必先激活。

## 启动

双击 `run.bat`，或：

```powershell
.\venv\Scripts\python.exe run.py
```

只启动本机服务、不打开窗口：

```powershell
.\venv\Scripts\python.exe run.py --no-window --port 8000
```

然后访问 `http://127.0.0.1:8000`。

源码运行和打包后的 exe 都把数据库、配置和日志写在项目里的 `data/`。路径按代码所在目录计算，不绑定某一台电脑的盘符。

## 使用

- 今日页按已逾期、今天到期、进行中、以后、今天已完成分组
- 没做完的事会留到第二天
- 左侧可以管理项目；删除项目后，任务会保留为无项目
- 设置页可填写 LLM 接口。不配置也能手动使用

智能录入会先给出草稿，确认后才写入清单。支持粘贴文字；若模型支持图片，还可以 Ctrl+V 粘贴截图，或拖拽、选择 PNG / JPG / WebP 图片。

## LLM

在设置页填写：

- 接口地址
- API Key
- 模型名
- 是否支持图片输入

可用 OpenAI 兼容接口，例如：

- OpenAI：`https://api.openai.com/v1`
- 通义千问：`https://dashscope.aliyuncs.com/compatible-mode/v1`
- 本地 Ollama：`http://localhost:11434/v1`

使用智能录入时，输入的文字、截图和已有项目名会发给所配置的服务商。敏感内容请手动录入，或改用本地模型。

API Key 存在本机配置文件中，不会显示在页面上。修改接口地址后需要重新填写 Key。

## 打包

```powershell
.\build.bat
```

脚本会安装开发依赖、运行测试，然后用 PyInstaller 生成单个文件：

`dist\today-left.exe`

可以把这个 exe 复制到桌面后双击运行。程序会记住项目里的 `data/`，即使 exe 不在项目目录中，也会继续读写同一份数据。

第一次使用时，先在项目内运行一次源码或 `dist\today-left.exe`，再把 exe 放到桌面。重新打包或升级不会清掉 `data/` 里的文件。

## 测试

```powershell
.\venv\Scripts\python.exe -m pytest -q
```

## 许可

本项目使用 [MIT License](LICENSE)，版权归 Reynolds 所有。
