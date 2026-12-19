# MeloTTS / Piper 安卓语音验证记录

## 结论

**可以把 MeloTTS 合并进安卓安装包，并与 Piper 在同一个应用内切换。**

实现方式不是把 PC 端的 Python/PyTorch MeloTTS 服务塞进 APK，而是：

1. 使用 sherpa-onnx Android AAR（`sherpa-onnx-static-link-onnxruntime-1.12.20.aar`）
   提供 `OfflineTts` 的 VITS 推理 Java API；
2. 将 MeloTTS 的 `model.int8.onnx`、`lexicon.txt`、`tokens.txt`、`dict/`、FST 规则文件
   以及 Piper 的 `zh_CN-huayan-medium.onnx`、`tokens.txt`、`espeak-ng-data/` 作为
   APK asset 打包；
3. 首次使用某个引擎时把对应资源解包到应用私有目录，再调用
   `OfflineTts(null, config)` 走文件模式推理（file 模式可避开 AssetManager 路径差异）；
4. Android 设置页的语音引擎下拉框只在 `Piper 语音` 与 `MeloTTS` 间切换；切换时释放
   上一个模型。系统 TTS 实现与选项已移除。

## 模型与大小

| 引擎 | 模型/资源 | 解压后体积（约） |
|---|---|---:|
| MeloTTS | `model.int8.onnx` 53.5 MB；`lexicon.txt` 6.8 MB；jieba 字典与 FST 规则约 10 MB | 70.9 MB |
| Piper | `zh_CN-huayan-medium.onnx` 63.2 MB；`tokens.txt`、`espeak-ng-data` 等 | 65.2 MB |
| MeloTTS EN_FEMALE | `melo_en/model.onnx` 动态 int8 53.5 MB、lexicon 4.8 MB、tokens 等 | 约55.7 MB |

Android assets 中的 TTS 资源第30轮后总计约 **191.7 MiB**（Piper 65.2 MB、中文 MeloTTS 70.9 MB、英文 int8 MeloTTS 约55.7 MB）。APK 最终体积还取决于资源压缩和所包含的 ABI；
第30轮按用户确认只打包 arm64-v8a 一组 sherpa-onnx 原生库（旧 arm64/armeabi/x86_64 描述仅适用于此前版本）。

## 桌面侧验证（模型/配置）

因为当前机器无法启动可用的 Android 模拟器且没有连接真机，使用 Windows 上的
`sherpa-onnx` Python 包（**1.12.26**，与 AAR 1.12.20 最接近的可用版本）对同一套模型
配置做推理验证。MeloTTS 和 Piper 均实际载入并生成了非静音音频：

| 引擎 | 输出采样数 | 采样率 | RMS | 输出 |
|---|---:|---:|---:|---|
| MeloTTS | 约 13.7 万 | 44,100 Hz | ≈ 0.026 | 非静音 |
| Piper | 约 7.6 万 | 22,050 Hz | ≈ 0.096 | 非静音 |

测试文本：

> 你好，我是大肥鱼。很高兴陪在你身边。

双引擎切换逻辑和 Android 端 WebView 页面流程已经在浏览器环境中测试；APK 也已编译
并签名。**Android 设备上的实际发声、首次模型解包耗时和厂商 ROM 兼容性仍应在真机上
做最终验收**；验证时可使用 `adb logcat -s BigFatFishTTS` 查看引擎加载、生成采样数和
播放记录。

## 需要注意

- Android AAR 的 JNI 原生库来自 `sherpa-onnx-static-link-onnxruntime-1.12.20.aar`，
  与 Python 1.12.26 推理包不是同一构建产物；模型格式与配置一致，但最终仍以真机结果
  为准。
- 手机首次使用 Piper/MeloTTS 会复制约 70 MB 模型到应用私有目录，因此第一次试听可能
  需要数秒。APK 本身也包含模型，卸载应用会一并清理解包目录。
- 第27轮已补 `EN_FEMALE` 英文女声：官方 vits-melo-tts-en.tar.bz2 的 model.onnx 为 FP32（170,604,201 字节），lexicon/tokens 同包；Python sherpa-onnx 1.12.26 实测可加载，num_speakers=5、44100Hz，sid=0 与 PC 的 EN-US 音色对应，两句英文生成非静音音频。中文 `ZH_FEMALE` 仍使用原 int8 权重。
- 第30轮容量优化：英文模型由官方 FP32 动态量化为 int8（sha256 `2e7f693049720641f3588c6c9da960f1dad84ee0881e88f84009f6ce8195d948`，53,545,524 字节，原170,604,201）；Python sherpa-onnx 1.12.26 再次实测可加载：num_speakers5/sampleRate44100，两句采样137216与71168、RMS0.06366与0.07015、非静音（对比FP32的137728/70656、RMS0.06265/0.056）。打包deflate后APK内33,832,277字节。原FP32 tar与解压包仍保留Cache供回滚；Android真机听感未在本轮验证。
- Piper 音色的 `MODEL_CARD` 标注数据集许可 Unknown；这一音色与 PC 端已有分发保持
  一致，许可信息见 `assets/tts/piper/MODEL_CARD` 和 `THIRD_PARTY_NOTICES.txt`。
