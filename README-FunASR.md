# FunASR 本地语音识别安装

本目录的安装脚本用于给大肥鱼补齐 **FunASR 流式中文语音识别**。

FunASR 是独立运行的服务，不写入大肥鱼主程序。主程序只通过本地 HTTP 调用它，不导入 FunASR、torch 或 ModelScope。

## 环境要求

```text
Windows 10 / 11
Python 3.11（发布包自带 runtime\python311，安装脚本自动使用，无需系统预装）
约 2 GB 可用磁盘空间
可访问 pypi.org、modelscope.cn
可用麦克风
```

默认使用 CPU 实时推理，不需要 NVIDIA 显卡。

## 安装位置

安装脚本位于大肥鱼主目录：

```text
BigFatFish_v2.0\install_funasr.bat
```

安装目标默认是：

```text
<BigFatFish_v2.0 的上级目录>\PetProgram\FunASRsound
```

例如：

```text
E:\Program\PetProgram\BigFatFish_v2.0\install_funasr.bat
→ E:\Program\PetProgram\FunASRsound
```

也可以直接在大肥鱼里 设置 →「模型服务」→「本地服务」→「语音识别」行点 **部署**，
由程序调用同一个安装脚本，两种方式完全等价。

安装后目录结构：

```text
FunASRsound\
  .venv\
  cache\
  models\
  tools\funasr_server.py
  start_funasr.bat
  README.md
```

## 安装

1. 确认程序目录带有 `runtime\python311\python.exe`（发布包自带，不要单独删除）。
2. 在大肥鱼 设置 →「模型服务」→「本地服务」点「部署」，或双击：

```text
BigFatFish_v2.0\install_funasr.bat
```

3. 等待依赖和模型下载完成。

安装脚本会：

- 创建独立 `.venv`
- 安装 FunASR、ModelScope、sounddevice 和 PyTorch CPU
- 下载 `paraformer-zh-streaming` 模型
- 安装本地 HTTP 服务脚本
- 生成启动脚本

## 启动服务

安装完成后双击：

```text
FunASRsound\start_funasr.bat
```

或在大肥鱼 设置 →「模型服务」→「本地服务」→「语音识别」行点 **启动**。

服务监听：

```text
http://127.0.0.1:50122
```

模型加载完成后窗口会自动最小化；关闭窗口即停止服务。

## 在大肥鱼中使用

1. 启动 FunASR 服务（本地服务面板或 `start_funasr.bat`）。
2. 打开大肥鱼聊天窗口。
3. 服务在线时才会显示语音按钮。
4. 点击语音按钮开始说话。
5. 再次点击语音按钮结束。

服务未启动时：

- 不显示语音按钮
- 大肥鱼不会自动启动 FunASR

## 运行规则

- FunASR 由用户启动（面板或脚本），开机不自动启动
- 语音按钮由用户手动开启和关闭
- 开启期间不会因静音或时长自动关闭
- 发送消息时临时关闭语音输入
- 宠物语音播报结束后 1 秒自动恢复语音输入
- 退出大肥鱼时会同步关闭 FunASR 服务

## 麦克风

FunASR 启动时自动读取 Windows 当前默认录音设备。

如果没有识别到声音：

- 在 Windows 设置中确认默认麦克风
- 检查麦克风权限
- 确认麦克风没有被其他程序独占

## 关闭与卸载

- 关闭 `start_funasr.bat` 窗口即停止服务。
- 退出大肥鱼时，服务会随之关闭。
- 卸载时关闭服务，删除整个 `FunASRsound` 文件夹即可。
- 删除后大肥鱼仍可正常启动，只是不再显示语音输入按钮。

## 常见问题

### 安装时 pip 很慢或超时

FunASR 和 PyTorch 体积较大，建议保持稳定网络。重新运行安装脚本会复用已经下载的包和模型。

如果出现 `Read timed out`，确认网络后再次运行即可；安装脚本已经设置较长的下载超时和自动重试。

### 服务启动后没有语音按钮

确认：

- `start_funasr.bat` 窗口仍在运行
- 服务地址为 `http://127.0.0.1:50122`
- 端口没有被其他程序占用
- 大肥鱼聊天窗口重新打开一次

### 识别速度慢

FunASR 默认 CPU 推理。关闭占用 CPU 的程序，或使用性能更好的 CPU。

### 模型下载失败

确认可以访问：

```text
pypi.org
modelscope.cn
```

然后重新运行安装脚本。
