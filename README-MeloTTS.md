# MeloTTS 本地语音引擎（大肥鱼 v2.0.0 补充）

MeloTTS 是 [myshell-ai/MeloTTS](https://github.com/myshell-ai/MeloTTS)（MIT）的
本地语音合成引擎。大肥鱼把它作为**独立本地服务**运行（默认端口 `50123`），
主程序只通过 HTTP 调用，不导入 torch / melo，因此没装 MeloTTS 时其他语音
后端（默认语音 / Piper / CosyVoice2）完全不受影响。

- 中文·女声（`ZH_FEMALE`）：使用 MeloTTS 中文模型，支持中英混读
- 英文·女声（`EN_FEMALE`）：使用 MeloTTS 英文模型（`EN-US` 音色）
- 语音由本机合成，**加载完成后不联网也能出声**
- 首次使用会自动下载模型文件（中文 + 英文约 200 MB）

## 安装位置

安装脚本 `install_melotts.bat` 默认部署到：

```
<程序所在盘>\Program\PetProgram\MeloTTS\        （默认）
  .venv\                    独立 Python 环境（torch/torchaudio CPU + 依赖）
  MeloTTS\                  MeloTTS 官方源码（含 melo/ 包）
  tools\melotts_server.py   服务脚本副本
  start_melotts.bat         手动启动脚本
  cache\huggingface\        模型缓存（首次加载时自动下载）
  cache\melotts_server.log  服务日志
  README.md                 本说明
```

可用环境变量 `BLUEFISH_MELOTTS_HOME`（或 `BLUEFISH_MELOTTS_DIR`）覆盖位置；
程序会按以下顺序寻找：`BLUEFISH_MELOTTS_HOME/DIR` → `PetProgram\MeloTTS` →
程序同级 `MeloTTS` → 冻结版 exe 同级 `PetProgram` → `runtime\melotts`。

### 运行安装脚本

双击主目录的 `install_melotts.bat`（或在「设置 → 模型服务 → 本地服务」
点击 MeloTTS 行的「部署」）。脚本会：

1. 使用随发布包提供的 Python 3.11（`runtime\python311`），创建独立 `.venv`
2. 从 PyTorch CPU 源安装 `torch==2.3.1` / `torchaudio==2.3.1`
3. 优先从 GitHub codeload 下载 MeloTTS main 源码并解压到 `MeloTTS\`；
   下载失败时回退 `pip install melotts`
4. 安装依赖（`requirements.txt`），注册 MeloTTS 包，并执行
   `python -m unidic download`
5. 复制 `tools\melotts_server.py` 并生成 `start_melotts.bat`

要求：程序目录带有随包的 **Python 3.11**（`runtime\python311`，MeloTTS 依赖
`transformers==4.27.4` / `tokenizers 0.13.x`）、可访问 GitHub / PyPI /
`download.pytorch.org` / `hf-mirror.com`、约 4 GB 磁盘空间。

## 首次自动下载模型

服务启动时后台加载中文模型，MeloTTS 会通过 HuggingFace Hub 自动下载模型：

- 中文模型：`myshell-ai/MeloTTS-Chinese`（`config.json` + `checkpoint.pth`）
- 英文模型：`myshell-ai/MeloTTS-English`（首次使用英文音色时按需下载）

服务端默认设置：

- `HF_ENDPOINT=https://hf-mirror.com`（国内镜像；如需官方源可自行覆盖该环境变量）
- `HF_HOME=<部署目录>\cache\huggingface`

模型总大小约 200 MB，下载完成后缓存在 `cache\huggingface\`，之后离线可用。
加载完成前 `GET /health` 返回 `ready=false, loading=true`；加载完成后
`ready=true`。首次启动等待时间取决于网速，本地服务启动超时设为 900 秒。

中文模型加载完成后，服务会先用一句短文本预热推理链路，再标记 `ready=true`，
避免第一次用户回复承担分词/BERT/算子冷启动。启动会因此多等几秒（本机约 5 秒），
但就绪后的首次 `/tts` 从约 8.6 秒降到约 0.45 秒（本机 CPU 实测）。英文模型仍按需
加载；服务就绪后首次选用英文音色时仍可能需要一次冷启动。

主程序在选择 MeloTTS 后，聊天回复还在由 LLM 生成时就会按完整句子分片送入服务：
首句一收齐立即合成开读，后续片段边生成边合成，并在前一段播放时预合成下一段。

## 启动 / 停止

### 通过本地服务面板（推荐）

「设置 → 模型服务 → 本地服务」中新增一行 **语音合成（MeloTTS）**：

- 未部署 → 点「部署」运行 `install_melotts.bat`
- 未启动 → 点「启动」，等待加载完成（首次会下载模型）
- 已就绪 → 点「停止」

在「设置 → 样式设置 → 宠物语音 → 语音引擎」选择 **MeloTTS**，再选择
「MeloTTS 音色」：

- 中文·女声（ZH_FEMALE）
- 英文·女声（EN_FEMALE）

### 手动启动

```
<部署目录>\start_melotts.bat
```

脚本会依次查找 `..\BigFatFish_v2.0\tools\melotts_server.py`、
`..\BigFatFish\tools\melotts_server.py`、`..\..\DSH\BigFatFish\tools\melotts_server.py`
作为服务脚本，并以 CPU 模式监听 `http://127.0.0.1:50123`。

也可以直接运行：

```
<部署目录>\.venv\Scripts\python.exe <程序目录>\tools\melotts_server.py --device cpu --port 50123
```

服务参数：`--device cpu|cuda`（默认 cpu）、`--host`、`--port`（默认 50123）、
`--log <日志文件>`、`--mock`（自检模式：不加载真实模型，返回提示音 WAV）、
`--home <部署目录>`。

### 自检（不下载模型）

```
<程序目录>\tools\melotts_server.py --mock
# 或
<部署目录>\.venv\Scripts\python.exe <程序目录>\tools\melotts_server.py --mock --port 50123
```

`--mock` 会返回一段短提示音 WAV，可用于验证大肥鱼 → HTTP → 播放链路；
此时 `/health` 中 `mock=true`。

## 接口

- `GET /health` → JSON：
  `{"ok": true, "engine": "MeloTTS", "device": "cpu", "ready": true, "loading": false, "error": "", "voices": [...]}`
  （另含 `loaded`、`loading_language`、`last_error`、`mock` 辅助字段）
- `POST /tts`，请求体 `{"text": "...", "voice": "ZH_FEMALE"|"EN_FEMALE", "speed": 1.0}`，
  返回 `audio/wav`；模型未就绪返回 503 JSON，合成异常返回 500 JSON
- `POST /stop` → 优雅退出服务（返回 `{"ok": true, "stopping": true}`）

客户端见 `app/melotts.py`（`MeloTTSClient` / `MeloTTSLauncher`），语音后端
集成见 `app/tts.py` 的 `_speak_melotts`。

## 配置

`data\config.json` 的 `voice` 节点新增：

```json
{
  "voice": {
    "backend": "melotts",
    "melotts_voice": "ZH_FEMALE",
    "melotts_url": "http://127.0.0.1:50123"
  }
}
```

- `voice.melotts_voice`：`ZH_FEMALE`（默认）或 `EN_FEMALE`
- `voice.melotts_url`：MeloTTS 服务地址，默认 `http://127.0.0.1:50123`
- 音色与后端切换通过 `app.set_melotts_voice()` / `app.set_voice_backend("melotts")`
  持久化；语速沿用 `voice.rate`（-10..10）映射到 MeloTTS speed 0.6–1.6

### 回退策略

与 CosyVoice2 相同：当 `voice.backend == "melotts"` 但服务未就绪/未连接时，
自动回退到 Piper（可用时），否则回退 SAPI。实际合成失败时也会改用 Piper 代读，
并在界面显示提示（如「MeloTTS 服务不可用，已用 Piper 代读」）。

## 常见问题

**Q：启动后一直显示「加载中」，界面没有声音？**
首次启动需要下载约 200 MB 模型（中文模型先加载，英文模型首次选英文音色时加载）。
查看 `cache\melotts_server.log` 或本地服务日志；加载期间语音会自动回退 Piper/SAPI。
若网络无法访问 `hf-mirror.com`，可设置环境变量 `HF_ENDPOINT=https://huggingface.co`
后重启服务。

**Q：提示找不到 melo 包 / 「无法导入 MeloTTS」？**
说明部署不完整：请运行 `install_melotts.bat`，并确认本地服务是用部署目录的
`.venv\Scripts\python.exe` 启动的。主程序本身不会导入 melo / torch。

**Q：`pip install` 构建 tokenizers / transformers 失败？**
安装脚本固定使用随包 Python 3.11；请先确认 `runtime\python311\python.exe` 存在，
再重新运行 `install_melotts.bat`。若仍失败，通常是网络或 Rust 构建工具链问题。

**Q：GitHub 下载源码失败？**
脚本会回退 `pip install melotts`（PyPI 版本较旧，可能同时降级 torch）。若仍失败，请检查网络或手动克隆
`https://github.com/myshell-ai/MeloTTS` 到 `<部署目录>\MeloTTS` 后重跑安装脚本。

**Q：中文里夹英文能读吗？**
可以。`ZH_FEMALE` 使用中文模型（`ZH_MIX_EN` 模式），支持中英混读。

**Q：如何确认服务正常？**
浏览器或 PowerShell 访问 `http://127.0.0.1:50123/health`，看到
`"ready": true` 即可；`error` 字段会给出模型加载失败原因。

**Q：退出大肥鱼会停掉 MeloTTS 吗？**
会。与 CosyVoice2 / FunASR / ComfyUI 一致，退出程序时会停止本程序启动或
通过 pid 文件/端口识别到的 MeloTTS 服务；下次使用需重新启动。
