# 大肥鱼 · 本地生图 ComfyUI

大肥鱼现在可以通过本地 ComfyUI 生成新的表情包和任意图片。

v2.0 起，ComfyUI 会作为「本地服务」里的「生图」行出现在
设置 →「模型服务」→「本地服务」中；检测到已部署后可以行内启动/停止。
ComfyUI 仍按设计稿作为半独立服务：切换显卡时不会自动重启，
需要你手动重启 ComfyUI 才会改用新卡。退出大肥鱼时会同步关闭运行中的 ComfyUI。

## 首次部署（快速开始）

在大肥鱼程序主目录双击 `ComfyUI.bat`。如果尚未部署，它会自动完成：

1. 下载并校验官方 **ComfyUI v0.47.0 Windows NVIDIA 便携包**；
2. 解压到程序旁的 `ComfyUI-LoRA` 目录（不会删除已有的模型和角色 LoRA）；
3. 下载并校验 **Animagine XL 4.0** 底模；
4. 下载并校验 **dafeiyu_v24** LoRA；
5. 启动 ComfyUI，地址 `http://127.0.0.1:8188`。

首次部署需要 Windows 10/11 x64、NVIDIA 显卡（建议显存 7 GB 以上）、联网，以及约 15 GB 可用磁盘空间。脚本会校验每个下载文件的 SHA-256；下载中断后再次运行会继续。

下载源：

- ComfyUI v0.47.0：https://github.com/Comfy-Org/ComfyUI/releases/tag/v0.47.0
- Animagine XL 4.0：https://hf-mirror.com/cagliostrolab/animagine-xl-4.0（官方 Hugging Face 为备用源）
- `dafeiyu_v24.safetensors`：https://github.com/Y8962314/dsh-draw-meme/releases/tag/v1.1.0

其他说明：

- 已部署完整 `ComfyUI-LoRA` 时，`ComfyUI.bat` 不会重复下载，只负责启动；若端口 8188 已被占用，不会启动第二个实例。
- 只部署、不启动：`ComfyUI.bat -NoStart`。自动跳过确认提示：加 `-Yes`。
- 默认部署位置与设置页一致。可用环境变量 `BLUEFISH_COMFYUI_HOME` 或 `ComfyUI.bat -Target "<目录>"` 改到其他位置。
- `ComfyUI.bat` 依赖主目录的 `tools\comfyui\`（含 `install_comfyui.ps1` 和 7-Zip 的 `7zr.exe`），请保持程序目录完整。
- 设置 →「模型服务」→「本地服务」→「生图」未部署时仍显示手动安装说明，不会自动安装；部署完成后可在该行启动/停止服务，「一键部署」仍不会包含 ComfyUI。
- 底模、LoRA 权重和 7-Zip 各自遵循对应项目页面的许可；主程序发布包本身不打包这些模型权重。

## 启动

已经部署过时，双击主目录的 `ComfyUI.bat` 即可启动。也可以：

- 在大肥鱼 设置 →「模型服务」→「本地服务」→「生图」行点 **启动**；
- 或双击已有部署目录里的 `E:\Program\PetProgram\ComfyUI-LoRA\启动ComfyUI.bat`（如果该文件存在）；
- 或在部署目录执行：

```powershell
python_embeded\python.exe -s ComfyUI\main.py --listen 127.0.0.1 --port 8188
```

从设置页启动时会跟随上方「GPU 选择」；用主目录 `ComfyUI.bat` 直接启动时使用默认显卡。

服务地址：

```text
http://127.0.0.1:8188
```

启动后大肥鱼通过以下接口调用：

```text
GET  /system_stats   检查服务
POST /prompt         提交工作流
GET  /history/<id>   查询结果
GET  /view           下载图片
```

## 聊天里怎么用

### 生成新的表情包

```text
画一个生气的表情包
生成一个害羞表情
来一张开心贴图
帮我画一个难过表情包
```

情绪会从话里识别：

```text
开心、难过、生气、害羞、惊讶、困倦、好奇、其他
```

没有指定情绪时，使用当前聊天情绪；没有当前情绪时放进 `其他`。

生成后保存到：

```text
SysAtlas\表情图\<情绪>\
```

文件名格式：

```text
2026-12-11-生气-01.png
2026-12-11-生气-02.png
```

以后聊天进入对应情绪时，会在该情绪文件夹里随机选择表情包，新生成的表情也有机会被发出来。

### 生成任意图片

```text
画一张赛博朋克城市图片
生成一张猫娘插画
画一个海边日落的场景
```

任意图片保存在：

```text
E:\Program\PetProgram\Cache\comfyui\
```

并直接显示在当前聊天里。

### 显式命令

```text
/生图 一只在雨里散步的猫
/表情包 生气
```

## 生成参数

表情包使用已验证的工作流：

```text
底模：animagine-xl-4.0.safetensors
LoRA：dafeiyu_v24.safetensors，强度 0.85
尺寸：832×832
采样：20 步 / cfg 5.5 / euler_ancestral / normal
```

单张表情包通常需要十几秒，第一张会包含模型加载时间。

## 未启动时

如果 ComfyUI 没有运行，大肥鱼会直接提示：

```text
大肥鱼未启动ComfyUI服务，暂时无法完成你的请求。
```

不会卡住，也不会伪造生成成功。

## 注意

- 只访问本机 `127.0.0.1:8188`，不对外网开放。
- 不把底模和 LoRA 权重打进大肥鱼发布包。
- 生图服务跟随「GPU 选择」启动（通过 `CUDA_VISIBLE_DEVICES` 指定显卡）；切换显卡后需手动重启。
- 生成失败时，聊天里会显示真实错误。
- 表情图保存到 `SysAtlas` 后会刷新表情缓存，不需要重启大肥鱼。
