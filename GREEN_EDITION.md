# 大肥鱼 2.0 绿色版

当前绿色版对应程序版本：

```text
v2.0.1
```

程序位置：

```text
E:\Program\PetProgram\BigFatFish_v2.0
```

## 使用

1. 进入 `BigFatFish_v2.0` 文件夹
2. 双击 `启动大肥鱼.bat`（或 `BigFatFish.exe`）
3. 首次启动直接以普通用户权限运行，不需要管理员权限
4. 整个文件夹可直接拷贝到新电脑使用，不需要安装 Python

## 包含

- `BigFatFish.exe`
- `_internal`
- `runtime`
- `SysAtlas`
- `action`
- `models`
- `tools`（运行所需的语音服务脚本、OCR/媒体控制脚本与 WebView 宿主）
- 本地服务安装脚本和说明文档
- `README.md`、`README-CosyVoice2.md`、`README-MeloTTS.md`、`README-FunASR.md`、`README-ComfyUI.md`
- `UI_STYLE.md`（UI 设计规范）

## 不包含

- 个人配置、聊天记录、白名单（首次运行时在程序目录 `data\` 内生成）
- 运行时日志（`logs\`）
- CosyVoice2 / MeloTTS / FunASR / ComfyUI 的大型运行环境（在设置 →「模型服务」→「本地服务」里部署）

绿色版不写入注册表；配置、聊天记录、模型和日志保存在解压后的程序目录内。
程序缓存统一保存在 `E:\Program\PetProgram\Cache`（可用 `BLUEFISH_CACHE_DIR` 覆盖）。
版本记录（`PC发布说明-v…`、`An发布说明-v…`）存放在 `E:\Program\大肥鱼 BigFatFish\版本记录`。
除上述缓存和版本记录固定路径外，2.0 不读取旧版程序目录。
