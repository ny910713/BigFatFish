# CosyVoice2 本地语音安装

本目录的安装脚本用于给大肥鱼补齐 **CosyVoice2 本地语音合成** 运行环境。

CosyVoice2 不随大肥鱼主程序打包，需要单独安装：

- 官方 CosyVoice 源码
- Matcha-TTS
- CosyVoice2-0.5B 模型权重
- 独立 Python 环境与 PyTorch

安装完成后，大肥鱼通过本地 HTTP 服务使用 CosyVoice2，主程序本身不导入 torch。

## 环境要求

```text
Windows 10 / 11
Python 3.11（发布包自带 runtime\python311，安装脚本自动使用，无需系统预装）
约 10 GB 可用磁盘空间
可访问 github.com、pypi.org、download.pytorch.org、modelscope.cn
```

CPU 可以运行，但速度较慢。NVIDIA 显卡可以选择 CUDA 12.1 版本。

## 安装位置

安装脚本位于大肥鱼主目录：

```text
BigFatFish_v2.0\install_cosyvoice2.bat
```

安装目标默认是：

```text
<BigFatFish_v2.0 的上级目录>\PetProgram\CosyVoice2TTS
```

例如：

```text
E:\Program\PetProgram\BigFatFish_v2.0\install_cosyvoice2.bat
→ E:\Program\PetProgram\CosyVoice2TTS
```

也可以直接在大肥鱼里 设置 →「模型服务」→「本地服务」→「语音合成」行点 **部署**，
由程序调用同一个安装脚本，两种方式完全等价。

安装后目录结构：

```text
CosyVoice2TTS\
  .venv\
  CosyVoice\
  pretrained_models\CosyVoice2-0.5B\
  cache\
  start_cosyvoice2.bat
  README.md
```

## 安装

1. 确认程序目录带有 `runtime\python311\python.exe`（发布包自带，不要单独删除）。
2. 在大肥鱼 设置 →「模型服务」→「本地服务」点「部署」，或双击：

```text
BigFatFish_v2.0\install_cosyvoice2.bat
```

3. 选择 CPU 或 NVIDIA GPU。
4. 等待依赖、源码和模型下载完成。

安装脚本会：

- 创建独立 `.venv`
- 安装 PyTorch、CosyVoice 依赖
- 下载 CosyVoice 与 Matcha-TTS
- 下载 CosyVoice2-0.5B
- 生成启动脚本

首次模型下载约 3.8 GB，完整目录约 10 GB。

## 启动服务

安装完成后双击：

```text
CosyVoice2TTS\start_cosyvoice2.bat
```

或在大肥鱼 设置 →「模型服务」→「本地服务」→「语音合成」行点 **启动**
（服务会跟随上方「GPU 选择」里的显卡；切换显卡会自动停止并重载）。

服务监听：

```text
http://127.0.0.1:50121
```

服务启动后会自动最小化窗口。

## 在大肥鱼中使用

1. 启动 CosyVoice2 服务（本地服务面板或 `start_cosyvoice2.bat`）。
2. 打开大肥鱼设置。
3. 进入「样式设置」→「宠物语音」。
4. 打开宠物语音。
5. 引擎选择「CosyVoice2」。
6. 选择 CPU 或 GPU 设备（GPU 跟随「模型服务」里的 GPU 选择）。
7. 点击「试听语音」。

CosyVoice2 服务未启动时，设置页会自动隐藏该引擎并回退到 Piper。

## 缓存

CosyVoice2 语音缓存位于：

```text
E:\Program\PetProgram\CosyVoice2TTS\cache\tts
```

缓存上限 500 MB，超过后按最近使用时间清理到约 350 MB。

## 关闭与卸载

- 关闭 `start_cosyvoice2.bat` 窗口即停止 CosyVoice2。
- 退出大肥鱼时，如果 CosyVoice2 由大肥鱼启动，会一并关闭。
- 卸载时关闭服务，删除整个 `CosyVoice2TTS` 文件夹即可。
- 删除后大肥鱼仍可使用 Piper / SAPI，不影响主程序启动。

## 常见问题

### 下载失败

确认网络可以访问：

```text
github.com
pypi.org
download.pytorch.org
modelscope.cn
```

重新运行安装脚本，已下载的模型会跳过。

### GitHub 无法访问

如果安装脚本在 `Downloading CosyVoice source` 处失败，可以手动下载源码：

1. 下载 `https://github.com/FunAudioLLM/CosyVoice/archive/refs/heads/main.zip`
2. 解压后把 `CosyVoice-main` 改名为 `CosyVoice`
3. 放到 `CosyVoice2TTS\CosyVoice`
4. 下载 `https://github.com/shivammehta25/Matcha-TTS/archive/refs/heads/main.zip`
5. 解压后把 `Matcha-TTS-main` 改名为 `Matcha-TTS`
6. 放到 `CosyVoice2TTS\CosyVoice\third_party\Matcha-TTS`
7. 重新运行安装脚本，已存在的源码会被跳过

### Python 版本不支持

安装脚本固定使用随发布包提供的 Python 3.11（`runtime\python311`），不再使用系统中的 Python。

### 显存不足

改选 CPU，或在设置页把 CosyVoice2 设备切换为 CPU。

### 没有声音

检查：

- CosyVoice2 服务窗口是否仍在运行
- 大肥鱼设置是否选择了 CosyVoice2
- Windows 音量合成器是否静音
- 端口 50121 是否被占用
