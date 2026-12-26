# 大肥鱼 Android v2.1.4

这是大肥鱼安卓端 v2.1.0 的自包含工程：Android 源码、构建工具、移动端设计源文件、
图标、APK 与交付文档都放在本工程的上一级目录
`BigFatFish_Android_v2.0/` 中。应用采用 **Android 原生外壳 + 本地 WebView 页面**，
页面来自移动端设计稿 `design/UI/m-*.html`。

手机端有自己的本地大模型模式：可以在应用内下载 GGUF 模型，并用内置的 llama.cpp
Android JNI 运行库离线对话。文案模型使用 JNI；视觉模型使用随包提供的 llama.cpp
b12602 的 llama-server/libmtmd 运行库在本地推理。它不是 PC 端的 Python 本地部署；
PC 的模型服务、CosyVoice2、FunASR 等内容仍然只属于 PC 端。

## 当前状态

- 版本：`2.1.4`（versionName 2.1.4，versionCode 2010004）。完整历史见 `VERSION.json`；PC 端版本独立维护。本轮修复 v2.1.3 的下载页文案重复与 DownloadManager visibility 回归，详见主目录 README、TEST_REPORT 与发布说明。
- **每次打包的强制检查**：`tools/build_android_assets.py` 生成页面后运行 `audit_android_copy.py`，任何可见文案/属性/JS用户文案重复会失败；`android_packager.py` 再审计最终APK字节，不能以旧产物或跳过步骤发布。模型下载仍须用最终APK在真机实际触发成功（至少验证系统日志 `Finished with status SUCCESS`、文件字节数、UI已下载；通知渠道应看到应用自有「下载完成。」）。v2.1.4实测：DownloadManager仅可用 `VISIBILITY_VISIBLE` 运行进度模式，禁用 `VISIBILITY_HIDDEN`(2)及持久完成模式；完成广播需系统发送权限且不能以 non-exported 接收。
- 包名：`com.bigfatfish.mobile`。
- 最低 Android：10（API 29）；targetSdk 34。
- 页面：宠物、聊天（在线/离线/本地/关联）、设置、提醒、语音、人设、主动搭话、记忆、
  关于/许可、关联扫码、下载模型，以及 6 个小游戏页。
- 语音：Piper（`zh_CN-huayan-medium`）与 MeloTTS（`vits-melo-tts-zh_en` int8）
  ONNX 模型随 APK 内置，由 sherpa-onnx 的 `OfflineTts` 在手机本地执行。移动端只提供
  这两个语音引擎；旧状态中的系统 TTS 引擎会自动迁移为 Piper。
- 语音输入：聊天室的麦克风按钮使用随 APK 内置的流式 Zipformer small CTC 中文模型
  （`streaming-zipformer-small-ctc-zh`，int8，约 26 MB），由 sherpa-onnx 的
  `OnlineRecognizer` 在本机边说边识别，不依赖系统 `SpeechRecognizer` 或第三方语音服务。
  首次进入聊天页会把模型解包到应用私有目录并预热。
- 本地大模型：聊天页恢复「本地模式」卡片；模型下载页支持目录内 4 个文案模型与
  2 个视觉模型。文案模型与视觉主模型/mmproj 可分别选择，点「加载模型」会同时加载两者；
  本地聊天使用文案模型，拍照、图片和带图片的文件分析使用视觉模型。
- 模型选择规则与 PC 对齐：文案模型、视觉主模型和 mmproj 各自只列对应类别的已下载模型；打开本地页不会自动选中视觉模型，选择文案模型不会影响视觉区；视觉主模型与 mmproj 在选择时成对同步；升级时清理一次旧版保存的视觉选择。
- 手机可在聊天页扫码关联 PC，聊天请求转发到 PC 的 `/api/link/chat`。关联失败或
  关闭时可回落到本地模式/离线陪伴。
- 提醒使用 AlarmManager；Android 12+ 声明 `SCHEDULE_EXACT_ALARM` 并在添加/启用提醒
  且未授权时打开「闹钟与提醒」系统设置，授权后按精确闹钟触发，未授权时按系统允许的
  非精确方式回退。到期会发送系统通知、显示宠物气泡并语音报读。提醒支持循环间隔和
  单次日期，列表提供显式删除。桌面悬浮宠物使用系统悬浮窗和前台服务。
- 宠物动作：WebView 宠物页使用 `bf-runtime.js` 的动作时间线，系统悬浮窗使用
  `PetActionEngine.java`；两者共用 `assets/pet_actions/` 下的动态 WebP 和
  `manifest.json`。动作资源由根目录 `tools/build_pet_actions.py` 从 PC
  `SysAtlas/默认动作` 与 `action/` 转换生成，动作范围、间隔、自动动作、
  眨眼优先和点击/拖拽后的 idle 恢复规则与 PC 对齐。`manifest.json` 同时记录每帧的
  可见 alpha 上边距，供气泡按当前帧头顶定位。
- 动作范围分包：根目录 `打包工具.bat` / `tools/android_packager.py` 可选择打进 APK 的
  动作范围文件夹；构建器通过 `-SkipAssets -AssetsDir <暂存目录>` 使用筛选后的资源，
  未选范围不会出现在 WebView 和原生悬浮窗中，完整动作库保持在
  `android/app/src/main/assets/pet_actions` 不变。
- 聊天附件：输入区有「+」和「麦克风」按钮及快捷分析面板。文件由原生层提取文字
  （TXT/DOCX/XLSX/PPTX/文本型 PDF，PDF 使用 PDFBox-Android + Bouncy Castle），
  可交给在线、关联或本地文字模型；图片与拍照走在线或本地视觉模型，图片元数据经
  原生层压缩后由 `VisionAnalysisClient` 直接发送，不经过 JS 桥的大段 base64。
  拍照完成后先显示确认页（重拍/返回聊天/确认）；预览使用分析尺寸原图并铺满照片区，
  确认后才开始分析。
- 聊天表情包：设置页有「聊天表情包」开关（默认开启）。开启后普通聊天回复会按规则自动补发
  PC `SysAtlas/表情图/其他` 的表情图，不会连续发图片或连续重复同一张；关闭后停止。
  构建会把该目录（含后续新增图片）转换为 Android 表情资源，只打包「其他」分类。
- 人设：默认人设使用与 PC `SysAtlas/默认人设.txt` 相同的正文，首次启动时迁移旧手机默认人设；列表按新设计稿统一：不显示详情和标签，日期在标题下方 14px 显示（默认人设初始 2026-12-01，保存后改为保存日期）；自定义人设共用默认大肥鱼头像；默认人设「预览」、自定义人设「编辑/删除」位于开关下方居中；添加/编辑页移除标签区，详情区固定 460px、隐藏滚动条、无长度限制。
- 设备权限：添加提醒时接入通知权限；聊天语音使用麦克风；拍照/扫码使用相机；
  图片使用照片/存储权限；文件使用系统文件管理器的选择授权（Android 12 及以下同时
  请求存储读取权限）；Android 12+ 声明精确闹钟权限并在需要时请求「闹钟与提醒」。
  聊天回复文本可点击报读，播放中再次点击暂停，再点恢复，文本下方显示「播放中」。
- 桌面悬浮窗开启时先播放 PC 动作库的「启动」动作，退出时播放「退出」动作并在
  动作结束后移除悬浮窗。
- 悬浮宠物拆成两个系统悬浮窗：宠物窗与只显示气泡的非触摸气泡窗。气泡的显示、隐藏、
  换帧和缩放不会改变宠物窗口位置；气泡按当前帧可见头顶和 PC 间隙定位，并带底部尖角。
  气泡文字大小、驻留时间、显示开关、说话间隔、免打扰等设置会同步到前台服务。
- 已恢复版本号依次顺排：v2.0.0 → v2.0.1 → v2.0.2 → v2.0.3 → v2.0.4 → v2.0.5 → v2.0.6 → v2.0.7 → v2.0.8；本轮明确升次版本至v2.1.0，后续补丁递增第三位。
- 第28轮宠物缩放：网页与原生悬浮窗共用 PC 238×245 画布；所有动作按可见内容高度 203px×缩放百分比归一，宽动作居中裁到 223.72px×缩放百分比，不按宽度缩小。缩放范围 30–150%（5 步进），当前动作在滑动时即时按新尺寸 Matrix/图片框重绘。细节与验证见根目录 README.md、TEST_REPORT.md。
- 第29轮记忆多选样式：m-memory「会记什么」的5个 chip 与 m-pet 动作范围共用4列等宽网格、44px高、无左右内边距、左列固定勾选位（10×10/visibility）及相同边框/选中态；只改样式，筛选与持久化逻辑不变。
- 第30轮容量与开关修复：英文MeloTTS模型动态int8量化（53.5MB，原FP32 170.6MB），仅arm64-v8a，设计/发布页24→22，开关自修复改读最新持久化值并覆盖动态提醒/人设、恢复首帧禁过渡。最终v2.0.3只交付未安装。
- 第31轮游戏排版与导航记忆：掷骰子顶部比分改24px与猜拳一致，两游戏3局2胜提示统一13px；移除骰面与手势上方重复玩家标签，骰子/猜拳结果区分别在提示到结果间垂直居中；扫雷格flex居中并补偿旗子2 SVG单位偏左。新增`bf-ui-memory.js`注入全部22页，按页记录滚动位置、range(滑块)值和开关状态；滚动由快照恢复，滑块/开关显示由业务持久化真值驱动，快照不覆盖迁移或重置。详见根README与TEST_REPORT。
- 第36轮报读队列：`TtsManager`新增 Queued session（每id单一AudioTrack/FIFO、200ms预播、合成与播放并行、180s上限），WebBridge新增 `ttsQueueBegin/Text/Pcm/Finish`、`httpStreamCancel`并把流读取上限提至36MiB；`bf-bridge.js`新增 `BFNative.ttsOpen(options,onEvent)`返回 `{append,appendPcm,finish,promise}`、`httpStream(...).cancel()`。`bf-runtime.js`移植 `createSpeechChunkAccumulator`，`createStreamingSpeech`本地单session预取；PC消费 `/api/link/tts/stream` NDJSON，capabilities保留引擎`streaming`与`services.tts.streaming`，取消POST `/api/link/tts/cancel`。测试：JVM真实TtsManager桩14项、round36浏览器10项。
- 第35轮关联优化：`RemoteVoiceCapture`/`LocalVoiceInput`取消时也清理busy，stop立即释放逻辑busy，run仅清理自己token且新session用新token/AudioRecord。`bf-runtime.js`精简关联视觉system并normalize去重；requestLinkChat返回`{text,images,generatedKind}`，新增`kind:generated-image`全图气泡（168px等比contain）；requestLinkImageGeneration返回`{dataUrl,kind,reply}`；附件网格动态`has-pc-comfy`双行布局。PC v2.0.10 `/api/link/chat`及`/image`实际ComfyUI自然语言画图/表情包并回传PNG。
- 第34轮关联PC服务：`bf-runtime.js` 增加 capabilities 模型/刷新、PC TTS `pc_cosyvoice`/`pc_melotts`、`N.ttsPlayPcm(pcm,rate,volume)`、FunASR优先 `N.linkVoiceInput`、`N.readAnalysisImage`、ComfyUI入口、视觉在线>关联>本地路由、配对成功自动关闭；`bf-bridge.js` 扩展同名桥。Java：TtsManager.speakPcmBase64→AudioTrack；RemoteVoiceCapture录单句PCM16由MainActivity.startLinkVoiceInput交付；WebBridge新增ttsPlayPcm/startLinkVoiceInput/readAnalysisImage(仅analysis_images缓存)。PC端提供 `/api/link/{tts,asr,vision,image}` 与 protocol2 capabilities，配套v2.0.9。
- 第33轮新游戏设计迁移：`design/UI/m-game-{dice,rps,mines,ttt,sudoku,number}.html`更新为 NewUI/mobile-latest 六张新稿的生产版本；移除只属于设计画布的 sandbox storage shim，设计稿已内嵌的平台CSS/三个运行时脚本不再重复写入，由`build_android_assets.py`继续统一注入当前`bf-platform.css`、`bf-bridge.js`、`bf-ui-memory.js`、`bf-game-bridge.js`。新设计统一标题24/700、副标题14/400、顶部状态20/32/600深青、主提示20/32/600、说明14/21/400+4px间距；六页的新布局/文案/字号均在Android生产源中，业务玩法保持。TTT常规局#round留空且CSS隐藏，结算标题仍保留；TTT规则三行14/20及pointer-events修复、Mines状态斜杠/逗号文案、Sudoku初始主提示var(--text)均随新稿。旧版游戏源备份`Cache/round32-pre-newui-game-sources`，规范快照`Cache/round33-newui-game-source-snapshot`。
- 第32轮体验与常驻优化：滚动改sessionStorage（同会话TAB仍恢复、主动重开三TAB回顶），滑块/开关业务状态跨重启保留；宠物舞台按设计稿240px，240下气泡显示时临时向下让位避让，隐藏恢复240；关于页新简介直接采用设计稿；置顶悬浮宠物加stopWithTask=false、START_STICKY/NOT按wanted权限、onTaskRemoved看门狗、BootReceiver开机恢复、每次startForegroundService先promoteToForeground且同进程看门狗幂等跳过；缩放下限恢复50%；关联模式新安装默认关，旧未配对默认迁移关闭。详见根README、TEST_REPORT*.md。

本地模型、下载实现和真机验证步骤见工程根目录
[README.md](../README.md) 的「本地模式与模型下载」一节。

## 页面与运行时

- 移动端设计稿是视觉来源。`tools/build_android_assets.py` 会把页面复制到
  `android/app/src/main/assets/www`，剥离演示脚本，替换为统一的 `bf-runtime.js`。
- 所有受管理页面都注入 `bf-bridge.js`，桥接接口名为 `window.Android`。
- 导航记忆：所有22页（包括不加载 `bf-runtime.js` 的游戏页）注入 `bf-ui-memory.js`；`localStorage` 的 `bf:ui_navigation_v1` 以「文件名+查询串」分页保存 `scrolls`（window/main.screen/#petScroll，含 `[top,left,maxTop]` 底部锚点）、`ranges`、`switches`、`toggles`。运行时在自身初始化后调用 `BFUiMemory.init()`；独立页在 DOMContentLoaded 自动初始化。滚动位置在0/40/120/280/520ms（及rAF）复测，用户手势/按键立即取消；滑块/开关只作可见值镜像，不能拿旧快照覆盖持久化状态。
- 游戏页面保留设计稿自带的游戏脚本，不接入应用状态。
- 为了适配真实 Android 系统栏，构建时会隐藏设计稿里的模拟状态栏，并调整底部
  导航栏的 iPhone 安全区留白。应用实际显示的是系统状态栏/导航栏。
- 与设计稿的刻意差异：
  - 聊天页「本地模式」卡片与「下载模型」页已恢复；本地对话只使用文案模型。
    视觉模型用于本地图片/拍照/图文分析，可与文案模型同时加载。
- 第27轮起 MeloTTS 同时提供中文女声 `ZH_FEMALE`（vits-melo-tts-zh_en int8）与英文女声 `EN_FEMALE`（vits-melo-tts-en，官方发布包 speaker 0 EN-US，5 个英文女声）；按音色切换权重。第30轮起随包英文模型为动态 int8 量化版（53.5 MB，原 FP32 170.6 MB），初次使用英文音色需要解包约80 MB模型资源。
  - CosyVoice2 选项移除（它是 PC 专属部署）。
  - 移动端语音引擎只保留 Piper 与 MeloTTS，系统 TTS 选项及 `TextToSpeech` 实现已移除。
  - 聊天页的拍照、图片、文件入口使用系统相机 / 文件选择器，而不是设计稿里的
    模拟取景页与假相册/文件列表；分析结果按设计作为聊天消息返回，图片结果带缩略图。
  - 提醒页文案改为手机语义，并说明提醒通过系统通知触发。
  - 本地模型保存在应用专属外部目录；页面显示实际路径，没有申请公共存储写权限。

## 目录结构

```text
BigFatFish_Android_v2.0/
  android/
    VERSION.json                    # 版本与记录（唯一版本入口）
    app/
      AndroidManifest.xml           # 含版本占位符，由构建脚本填充
      src/main/java/com/bigfatfish/mobile/
        MainActivity.java           # WebView、权限、相机扫码、文件导出、JS 弹窗
        WebBridge.java              # JS ↔ 原生桥接（包括本地模型接口）
        LocalModelManager.java      # GGUF 目录、下载、加载、生成
        TtsManager.java             # Piper / MeloTTS 离线语音（系统 TTS 已移除）
        LocalVoiceInput.java        # 本地流式中文语音输入（AudioRecord + VAD + OnlineRecognizer）
        ReminderScheduler.java      # AlarmManager 调度
        ReminderReceiver.java       # 提醒通知
        BootReceiver.java           # 开机/对时/精确闹钟授权后恢复调度
        Notifications.java          # 通知渠道与通知构建
        PetOverlayService.java      # 桌面悬浮宠物（前台服务）
        PetActionEngine.java        # 悬浮宠物的启动/退出/待机动作时间线
        SpeechBubbleDrawable.java   # 悬浮气泡的白底、蓝边、圆角与底部尖角
        AnalysisImageReader.java    # 拍照/相册图片压缩、缩略图与方向处理
        DocumentTextExtractor.java  # TXT/DOCX/XLSX/PPTX/PDF 文字提取
        VisionAnalysisClient.java   # 在线/本地视觉分析请求（图片 base64 在原生层填充）
        OverlayActionReceiver.java  # 悬浮通知「收起」
      src/main/web/                 # bf-bridge.js / bf-ui-memory.js / bf-runtime.js / bf-game-bridge.js / bf-platform.css / chat-stickers.js
      src/main/assets/www/          # 由构建脚本生成
      src/main/assets/chat_stickers/ # 由 PC 表情图/其他生成的表情资源
      src/main/assets/tts/          # Piper 与 MeloTTS 模型/字典/eSpeak 数据（第30轮英文int8后约191.7 MiB）
      src/main/assets/asr/          # 流式 Zipformer CTC 中文识别模型（约 26 MB）
      src/main/assets/pet_actions/  # PC 动作库转换后的动态 WebP、hold.webp、manifest.json
      src/main/assets/com/          # PDFBox-Android 的字体/CMap 资源
      src/main/assets/local_models.json
      src/main/assets/licenses/     # llama.cpp、llama-kotlin-android、PDFBox、Bouncy Castle、ASR 模型许可文本
      src/main/assets/THIRD_PARTY_NOTICES.txt
      src/main/res/                 # 图标、主题、悬浮气泡背景、通知小图标
    libs/
      sherpa-onnx-classes.jar
      llama-kotlin-android-classes.jar
      kotlin-stdlib-2.0.21.jar
      zxing-core-3.5.3.jar
      pdfbox-android-2.0.27.0-classes.jar
      bcprov-jdk15to18-1.72.jar
      bcpkix-jdk15to18-1.72.jar
      bcutil-jdk15to18-1.72.jar
      jni/                          # 仅打包 arm64-v8a 的 .so（第30轮起；旧 ABI 已移出）
    keystore/                       # 本地发布签名密钥
  tools/
    build_android_assets.py         # 设计稿 → WebView 资源
    build_chat_stickers.py          # PC 表情图/其他 → Android 表情资源与清单
    add_pet_action_tops.py          # 动作逐帧可见 alpha 上边距 → manifest
    build_android.ps1               # aapt2/javac/d8/zip/sign 全流程（默认输出到工程根）
    android_package.py              # 把 dex 和 native lib 加入 APK
    android_version.py              # 版本策略工具
  design/UI/                        # 构建实际使用的 22 个移动端设计页面（其余变体已移出）
  icon[512x512].png                 # 图标源文件副本
  README.md
  BigFatFish_Android_v2.1.0.apk     # 最近一次构建产物
  build-info.txt
```

第 21 轮瘦身：未参与 Android 编译的两个上游 AAR 源包（sherpa-onnx-static-link…、llama-kotlin-android…）、
未打包的 `jni/x86` 以及 56 个非构建设计页面/元数据已移出主目录，归档在
`../Cache/BigFatFish_Android_v2.0-cache/round21-pruned-source`（清单见 `round21-prune-manifest.json`）。
第30轮按用户确认只保留 `*-classes.jar`、`jni/arm64-v8a`；`jni/armeabi-v7a`、`jni/x86_64`、未引用的2个旧游戏结果演示页与重复 playstore-icon 一起移出到 `../Cache/BigFatFish_Android_v2.0-cache/round30-pruned-source`（清单 `manifest.json`）。设计页24→22。

## 构建

环境要求：JDK 17、Android SDK Platform 34 与 Build-Tools 34.0.0、Python 3（含 Pillow）。
本机默认工具路径在 `tools/build_android.ps1` 中设置，也可以用环境变量覆盖：
`ANDROID_JDK`、`ANDROID_SDK_ROOT`、`BF_PYTHON`。

在工程根目录（`BigFatFish_Android_v2.0`）执行：

```powershell
powershell -NoProfile -ExecutionPolicy Bypass -File tools\build_android.ps1
```

- 构建前会运行 `android_version.py record-minor`；**构建本身不会自动递增版本号**，每个确认发布的版本先调用 `bump-patch --confirm` 一次，再构建同一版本。
- 默认 `OutputDir` 就是工程根目录；每次构建成功都会把
  `BigFatFish_Android_v2.1.0.apk` 和 `build-info.txt` 自动更新到根目录。
- 资源中的版本号、构建清单和 APK 版本都来自 `android/VERSION.json`。
- `build_android_assets.py` 每次都会调用 `tools/build_chat_stickers.py`，从 PC
  `SysAtlas/表情图/其他` 自动同步聊天表情资源；该目录新增图片后重新打包即可。
- `build_chat_stickers.py` 将静态 PNG/JPEG 表情以原分辨率转成质量 90 的 WebP（动图 WebP 原样保留）；
  `android_package.py --recompress-only` 在首次 zipalign 之后把 aapt2 未压缩的 Piper ONNX 以 deflate 重压，
  再二次对齐、签名。不要移除这两步，否则 APK 会多约 11 MB。
- `build_android.ps1` 支持 `-SkipAssets -AssetsDir <目录>`，供 `android_packager.py`
  对临时筛选资源进行构建；`AssetsDir` 不能单独使用而不跳过资源生成。
- 签名只使用 v3 方案；minSdk 29 的设备全部支持 v3。
- 首次使用某个语音引擎时，`TtsManager` 会把对应模型解包到应用私有目录。
- 首次进入聊天页时，`LocalVoiceInput` 会在后台把流式 Zipformer 模型解包到应用私有目录；
  之后每次识别都在本机完成。
- 首次使用某个本地 GGUF 模型时，`LocalModelManager` 直接从下载目录加载，
  不会把 GGUF 复制进 APK。

## 语音引擎

| 引擎 | 模型 | 状态 |
|---|---|---|
| Piper | `zh_CN-huayan-medium.onnx` + `tokens.txt` + `espeak-ng-data` | 随 APK 内置 |
| MeloTTS | `model.int8.onnx` + `lexicon.txt`/`tokens.txt`/`dict` + 4 个 FST | 随 APK 内置 |

- 模型来自 sherpa-onnx 的模型仓库；MeloTTS 许可证随包附带。
- Piper 的 MODEL_CARD 标注数据集许可为 Unknown；本项目沿用 PC 端已经使用的 Piper 音色。
- 音频合成在后台线程执行，使用 AudioTrack 播放；切换引擎时会释放上一个模型。
- 模型本身已在 Windows 上用 sherpa-onnx 1.12.26 的 Python 包验证：同一段中文
  「你好，我是大肥鱼。很高兴陪在你身边。」，MeloTTS 生成约 13.7 万个采样（44,100 Hz，
  RMS ≈ 0.026），Piper 生成约 7.6 万个采样（22,050 Hz，RMS ≈ 0.096），两者都能完整
  推理且输出不是静音。Android 打包使用的 AAR 是 1.12.20。
- Piper 与 MeloTTS 均已在 Android 真机播放成功；2026-12-17 的流式中文语音识别验证见
  [TEST_REPORT_DEVICE.md](../TEST_REPORT_DEVICE.md)。历史验证记录与资源压缩复验已并入
  [README.md](../README.md) 的「离线语音引擎与 MeloTTS / Piper 验证」一节。

### 真机快速验证（语音）

1. 安装 APK，按使用需要在提醒、语音、拍照、图片和文件功能首次使用时允许对应权限。
2. 打开「设置 → 宠物语音」。首次进入 Piper 时，等待模型解包。
3. 切到 MeloTTS 再试听；切换回来试听 Piper。首次切换会有数秒加载时间。
4. 用 `adb logcat -s BigFatFishTTS` 可以看到加载、生成、播放记录。
5. 用 `adb logcat -s BigFatFishJS` 可以看 WebView 脚本日志；JS 错误会以 console 形式输出。

## 语音识别

| 引擎 | 模型 | 状态 |
|---|---|---|
| Zipformer small CTC | `model.int8.onnx` + `tokens.txt`（sherpa-onnx 导出，byte-BPE，仅中文） | 随 APK 内置 |

- 音频由 `AudioRecord` 以 16 kHz 单声道 PCM 采集，能量 VAD 负责分段并确定句尾；
  录音过程中音频分片持续送入 sherpa-onnx `OnlineRecognizer`，通过 `onPartial` 把中间
  文本传给 WebView，最终结果在 900ms 静音后提交。不创建系统 `SpeechRecognizer`，也不上传录音。
- 模型来自 `sherpa-onnx-streaming-zipformer-small-ctc-zh-int8-2025-04-01`（Apache-2.0，
  byte-BPE，仅中文）；许可文本随包放在
  `assets/licenses/streaming-zipformer-small-ctc-zh-LICENSE.txt`。原模型 checkpoint 来自
  `icefall-streaming-zipformer-small-ctc-zh-2025-04-01`。
- 聊天麦克风保持“首次点击进入持续监听、再次点击关闭”的两态；中间文字只是输入区的临时文本，
  最终结果到达后替换，不会直接写入聊天记录。每次识别完成后 JS 会自动继续下一段监听，
  识别失败时保持按钮状态。进入聊天页会预热模型；首次解包/加载可能等待数秒。
- 识别结果只在本机使用；调试可用 `adb logcat -s BigFatFishAsr` 查看模型加载状态。
- 模型针对通用中文训练，英文、方言和嘈杂环境下的准确度有限；中间结果可能被后续结果修正，
  识别质量低于 PC 端更大的 FunASR 模型。

## 版本策略

版本规则在 `android/VERSION.json` 和 `tools/android_version.py` 中落实：

- 版本号按补丁位依次顺排：`v2.0.0 → v2.0.1 → v2.0.2 → v2.0.3`。版本号由 `android/VERSION.json` 和 `tools/android_version.py` 落实。
- 每个确认发布的修订递增一次补丁位；同一版本重复构建不重复加号。
- 用户确认后运行：
  ```powershell
  python tools\android_version.py bump-patch --confirm
  ```
  只会增加第三位（`2.0.0 → 2.0.1`，`2.0.1 → 2.0.2`，不会进位到第二位）。
- 如果用户手动修改了第二位（例如把 `versionName` 改为 `2.1.0`，或只把数字字段
  `minor` 从 0 改成 1），`record-minor` 会记录新的 major/minor；之后确认的 patch
  递增继续从这一组第二位开始。`versionName` 是优先显示值。
- 构建脚本不会递增版本号，PC 版本也不由 Android 构建脚本修改。
- 版本号更新后会在 `E:\Program\PetProgram\版本记录` 确保生成
  `An发布说明-v<versionName>.txt`；成功构建也会检查并补齐该文件，不覆盖已有说明内容。
- 工程目录名当前为 `BigFatFish_Android_v2.0`（major.minor）；手动改第二位时请按
  需要同步调整目录名，APK 文件名始终带完整版本号。

## 权限说明

- 网络：在线模型 API、关联电脑的局域网 HTTP、模型下载。
- 通知：本地提醒、主动搭话提示、桌面悬浮宠物的前台通知；下载通知由系统
  DownloadManager 管理。添加提醒时会请求 `POST_NOTIFICATIONS`（Android 13 及以上
  会出现运行时弹窗）；Android 12 及以下由系统应用通知开关控制，没有运行时弹窗。
- 精确闹钟：`SCHEDULE_EXACT_ALARM`。Android 12 及更高版本上，应用在添加或启用提醒时
  若尚未获得「闹钟与提醒」特殊权限，会打开对应的系统设置页；授权后重新调度已保存的
  提醒。未授权时仍会提醒，但可能被系统延迟。
- 开机启动：开机后恢复已启用的提醒；若用户仍开启置顶、悬浮权限有效且服务进程不在，BootReceiver也会尝试恢复常驻悬浮宠物（Sony Android12实测应用更新广播下系统拒绝后台startForeground，因此不在更新广播强制重启）。
- 悬浮窗：桌面宠物；由用户在系统设置中授权。
- 震动：提醒/交互反馈。
- 麦克风：聊天输入区的语音按钮；首次使用时请求 `RECORD_AUDIO`。录音由应用内置的
  流式 Zipformer CTC 模型在本机边说边识别。
- 相机：聊天拍照分析和关联扫码；首次使用时请求 `CAMERA`。取景仍由系统相机 App
  完成。
- 图片：首次选择图片时请求相册/媒体权限；Android 13 及以上请求
  `READ_MEDIA_IMAGES`（Android 14 同时声明 `READ_MEDIA_VISUAL_USER_SELECTED` 以支持
  部分授权），Android 12 及以下请求 `READ_EXTERNAL_STORAGE`。
- 文件：Android 12 及以下在文件分析前请求 `READ_EXTERNAL_STORAGE`；Android 13 及以上
  由系统文件管理器（`ACTION_OPEN_DOCUMENT`）按所选文件临时授权，系统不提供通用的
  文件读取运行时权限。
- 不读取通讯录、不申请存储写权限；照片临时文件写入应用创建的 MediaStore Uri，模型
  和缓存写入应用专属目录。

## 已知限制

- 图片分析 / 拍照分析可使用在线视觉模型或本地视觉模型；关联模式和离线模式只支持
  文字型文件分析。在线视觉请求会将压缩后的图片发送到用户配置的在线接口；本地视觉
  在本机推理，不上传图片。
- 文件分析只提取文字：扫描版 PDF、旧版 .doc/.xls/.ppt 不能直接分析；通过文件选择器
  选中的图片文件会作为图片走视觉模型，DOCX / PDF 内嵌图片不单独提取；每次最多
  4 张图片或 4 个文件，单文件上限 25 MB，PDF 最多读取前 50 页。
- 聊天语音识别使用内置的流式 Zipformer small CTC 中文轻量模型（int8，约 26 MB），
  只针对中文优化，准确度有限；首次进入聊天页需要解包并加载约 26 MB 模型。录音不上传。
- Android 13 及以上系统没有通用文件读取运行时权限；文件分析通过系统文件管理器的
  文件选择器逐文件授权。
- 第30轮起整包只提供 arm64-v8a 原生库，需要已下载的视觉主模型与对应 mmproj；x86_64/x86 模拟器和32位设备不能安装或运行本版。同时加载文案与视觉模型需要较多内存，图片分析耗时

  取决于 CPU，可能达到数十秒到数分钟。
- 关联模式依赖 PC 端提供 `/api/link/chat`。PC 源码已经加入该接口；已安装的旧
  PC 可执行文件如果未重新构建，则关联聊天会失败并回退到本机模型/离线陪伴。当前 PC 为 v2.0.1。
- 关联模式由电脑生成回复；手机发送的人设/记忆提示词会作为系统提示词传给电脑模型，
  由电脑当前选择的引擎（在线/离线）产生最终回复。
- Android 的主动搭话按 PC 规则判定并取消 JS 层页面隐藏守卫；后台 WebView/进程仍可能被系统冻结或回收，长期后台计时不能保证等同 PC 常驻进程。
- 记忆提取目前是手机端的轻量规则（“我喜欢/我每天/我不舒服”等模式），不是模型抽取；
  记忆页的半衰期、每天学习上限和一次最多回忆按 PC 规则参与检索与自动学习。
- 提醒在 Android 12+ 需要用户允许精确闹钟才能在目标时间触发；未授权或系统限制定时
  闹钟时使用非精确回退，不同厂商的省电策略仍可能让提醒延迟。
- 二维码扫描使用系统相机拍照 + ZXing 解码，不是页面内实时相机预览；扫描页需点一下
  扫描框。手动配对码流程会先询问电脑地址（IP:端口），默认端口 51500。
- 首次使用语音引擎需解包对应音色模型：中文 Piper/MeloTTS 合计约136 MB，英文 int8 MeloTTS 约53.5 MB（第30轮由170.6 MB量化）；APK也随包内置这些资源。
- 第30轮起只提供 arm64-v8a 原生库（用户确认）；不再支持 x86_64/x86 模拟器或 armeabi-v7a 设备。

- 本地 GGUF 加载与对话已在 Sony XQ-AT72 真机验证；下载行为和不同机型的兼容性见
  [README.md](../README.md)「本地模式与模型下载」的验证状态与真机步骤。

## 本地发布签名

`android/keystore/` 中包含为此项目生成的本地发布密钥。**后续更新必须继续使用同一个
密钥**，否则手机会拒绝覆盖安装。

- keystore：`android/keystore/bigfatfish-release.p12`
- alias：`bigfatfish`
- 密码：`BFAndroid-2026-Release`（同时保存在 `keystore.properties` 中）

该文件只适用于本机侧载/自用分发；如果要上架应用商店，请换成受控的正式发布密钥，并
妥善保管。
