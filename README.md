# 大肥鱼 Android v2.1.3

`BigFatFish_Android_v2.0/` 是安卓端的自包含程序目录：Android 源码、构建工具、移动端
设计源文件、图标、APK、许可与说明都在这里。之前放在大肥鱼主仓库里的 `android/` 工程和
Android 构建脚本也已经搬入本目录。以后在本目录执行构建脚本，成功生成的 APK 会自动放到
本目录根下（与当前这份 APK 同一个位置）。

- APK：`BigFatFish_Android_v2.1.3.apk`
- SHA-256：`B19BDE18AE73561C8BEE9ACB9764CA87415E5B923CFCE4E94057B9786DBA10DD`
- 大小：**310,464,198 字节**（约296.08 MiB；**按用户本轮重新选择的「节日、表演、玩耍」3类=22+23+28=73范围动作+14默认动作，共87个动作**，不含吃喝/原地/余额/其他；较上版v2.1.2四范围108动作339,686,616字节减少29,222,418字节/-8.60%，因本轮未选吃喝21动作；功能增加完成通知管理、相册保存与解析文案归一化。仍仅arm64-v8a、英文MeloTTS int8）
- 版本：v2.1.3（versionCode 2010003；2026-12-26 第39轮下载通知、生成表情包保存相册、图片解析文案去复读补丁，保留2.1.0–2.1.2历史）
- 包名：`com.bigfatfish.mobile`
- 最低 Android：10（API 29）；targetSdk 34
- 签名：本地发布密钥 `android/keystore/bigfatfish-release.p12`，v3 APK 签名
- 本轮验证边界（2026-12-26 第39轮，v2.1.3）：①模型下载不再用DownloadManager持久完成通知：传输VISIBILITY_HIDDEN，仅DOWNLOAD_COMPLETE成功且本应用标题前缀由DownloadCompleteReceiver发自有普通可关闭通知（渠道bf_model_downloads，DEFAULT、同模型固定ID、autoCancel/onlyAlertOnce、不常驻、无开机重发）；启动/BootReceiver清理旧已完成持久行，对模型文件短暂改名保护→remove旧记录→恢复，不删权重。最终APK编译/DEX/manifest核验；未在真机重下大模型重启实测，不虚称。②关联PC生成图片（表情包）长按菜单新增保存相册，位于红色删除前，删除/复制/复读及行为不变；JS桥→WebBridge→MainActivity检查相册权限，已授权直接保存，未授权系统请求并在允许后继续同一任务，拒绝/失败有提示；GallerySaver写MediaStore Pictures/BigFatFish PNG/JPEG/WebP/GIF带IS_PENDING、无需WRITE权限。Sony v2.1.3真机实测：原已授权时点击直接Toast已保存到相册且MediaStore新增739160字节PNG；撤销READ_EXTERNAL_STORAGE后重新点击真实弹出系统相册权限窗，点允许后原任务完成并新增第二条同字节记录，随后权限恢复granted。测试共保存两张表情副本到用户相册，未删除。③图片解析重复是视觉模型重复生成、客户端并非重复渲染；normalizeVisionReplyText统一用于在线/关联PC/本地视觉，先清think，再按换行句段/标点句子收起A,B,C,D循环与截断半周期，最后处理无标点整段重复；周期有效文本≥12字，自然短感叹和普通说明不变。实际运行时8种样例（含截图同型4句循环5遍）全过；④验证：新增round39专项28项全过、生产GallerySaver data URL解码JVM10项全过；最终移动端全量回归 **66个脚本、1635项检查、0失败**（新增round39 28项含版本/说明；其余存量全部通过）。首轮test-features的proactive试运行命中用例因运行时刻01:25落在产品正常安静时段01:00–08:00而被跳过；仅将该命中用例的测试上下文Date固定到本地中午，在完成其余产品验证后单独重跑test-features **50项全过**并替换最终日志，原始失败日志保存为`round39-initial-time-dependent-features.log`。不修改产品安静时段/不降低断言。逐脚本见`Cache/bf-tests/round39-final-regression-summary.txt`与`round39-final-regression-logs/`。。最终APK解包签名/对齐/版本2010003/87动作/manifest receiver/DEX新桥与归一化确认。⑤动作由用户本轮重新选择3类；用户在优化完成后已明确选择将最终v2.1.3同步到GitHub `大肥鱼2.0-安卓` 分支及独立Android Release `android-v2.1.3`，上传范围仅移动端；本轮不涉及PC同步。
- 移动端功能介绍：https://www.bilibili.com/video/BV1jjUjzjET4/?spm_id_from=333.788.videopod.episodes&vd_source=9af4cb40b63681c7d67275d45c28eee5&p=2

- 原生库：
  - sherpa-onnx / TTS / 本地语音识别：仅 arm64-v8a（第30轮起，按用户确认）
  - 本地 GGUF 大模型运行库（llama.cpp JNI）：仅 arm64-v8a
  - 本地视觉推理服务（llama.cpp b12602 的 llama-server / libllama / libggml / libmtmd）：arm64-v8a

## 目录

```text
BigFatFish_Android_v2.0/
  android/                 Android 源码、资源、发布密钥（详见 android/README.md）
  tools/                   资源构建、APK 打包、数字签名、版本号脚本
  design/UI/               构建实际使用的 22 个移动端设计页面（其余变体已移出）
  icon[512x512].png        应用图标源文件
  打包工具.bat              动作范围选择 / APK 打包工具入口（图形界面）
  BigFatFish_Android_v2.1.0.apk
  build-info.txt           版本、构建时间、SHA-256、包名与 SDK 信息
  README.md                本文件（功能、本地模型、离线语音验证、构建与限制的完整说明）
  LICENSE                  主程序 MIT 许可
```

`design/UI` 和图标是共享设计源的副本：主 PC 仓库仍保留它们，以便 PC 端继续使用；
Android 自包含目录里保留的是构建 Android 所需的那一份。

开发、测试与构建缓存已统一归档在 `../Cache/BigFatFish_Android_v2.0-cache/`：包含
`android/build`、`device-test-evidence`、`tools/__pycache__`、`tts-validation` 和
打包锁文件（均保留原来的相对路径）。`TEST_REPORT*.md` 的测试
证据路径和 `Cache/bf-tests` 的测试输出路径已同步指向该归档位置。原独立文档
`LOCAL_MODELS.md`、`TTS_VALIDATION.md` 的全部内容已并入本 README，原文件已删除。

## 安装

把 APK 发到 Android 手机，允许「安装未知来源应用」后安装。首次使用时：

- 添加提醒/开启主动搭话时，允许通知权限。Android 13 及以上会弹出系统通知权限请求；
  Android 12 及以下由系统通知开关控制，没有运行时弹窗。
- 需要桌面悬浮宠物时，允许「显示在其他应用上层」权限。
- 首次使用聊天麦克风按钮时允许麦克风权限。
- 首次使用拍照分析或扫码时允许相机权限。
- 首次选择图片时允许照片/媒体权限（Android 13 及以上为照片权限，Android 12 及以下为
  存储/媒体权限）。
- 首次选择文件时，Android 12 及以下会请求存储/文件读取权限；Android 13 及以上由系统
  文件管理器按所选文件授权（系统不提供通用文件读取运行时权限）。
- 需要本地模型时，在聊天页进入「下载模型」；模型下载保存在应用专属外部目录，
  页面会显示实际路径。
- 应用每次启动（无论当前是否开启语音）都会在后台预加载上次选定的 Piper/MeloTTS 引擎；语音设置中显示切换引擎的加载进度。首次解包模型仍可能需要数秒。
- 首次进入聊天页时会在后台解包并加载 Zipformer 流式中文语音模型（约 26 MB），
  可能等待数秒；麦克风使用本机 `OnlineRecognizer` 边说边识别，不依赖系统语音服务，
  录音不上传。
- 关联电脑时，电脑端需要运行带 `POST /api/link/chat` 的当前源码版本；详见下文。

## 选择动作范围打包 APK

双击根目录的 `打包工具.bat` 打开图形打包工具。工具会列出当前完整动作库中的动作范围文件夹，
当前 2026-12-19 第 34 轮最终交付的
`BigFatFish_Android_v2.0.7.apk` 使用「节日、表演、吃喝、玩耍」4个范围构建，共108个动作（含始终保留的14个基础动作）。

- 未勾选的范围不会出现在安卓端「动作范围」选项中，其独有动作文件也不会进入 APK；
  启动、退出、吃、喝、点击回应、拖拽、站立/眨眼等基础动作始终保留。
- 如果一个动作范围也没有勾选，安卓端会隐藏「动作范围」面板，宠物只播放基础动作。
- 工具把筛选后的动作库暂存在临时目录，再通过 `build_android.ps1 -AssetsDir` 构建 APK；
  完整动作库和 `web/pet-actions.js` 不会被改写。构建完成后会自动校验 APK 内的
  `manifest.json`、`pet-actions.js`、动作文件、`build-info.txt` 与 SHA-256。
- 安卓端的动作范围按钮现在由 APK 内的 `manifest.ranges` 动态生成；原生悬浮宠物也从同一份
  包内 manifest 读取范围，因此未打包范围既不可选，也不会被播放。
- 如果 PC 端在 `action/` 下新增或修改了动作范围文件夹，先运行
  `python tools/build_pet_actions.py` 刷新完整动作库，再打开打包工具。
- 命令行用法（输出目录默认是主目录）：

```text
python tools/android_packager.py --list
python tools/android_packager.py --ranges "吃喝,表演"
python tools/android_packager.py --all
python tools/android_packager.py --none
python tools/android_packager.py --all --output-dir "D:\APK输出"
python tools/android_packager.py --self-test
```

- 后续每轮移动端优化、修改和测试完成后，最终打包前都沿用这份清单先确认动作范围，
  不默认打包全部范围。

## 已实现

- Android 原生外壳 + 本地 WebView，页面来自移动端设计稿。
- 本地模式（重点恢复）：聊天页重新显示本地模式卡片，支持选择模型、加载/卸载、
  自动加载、在断网时直接本地对话。支持 GGUF 文案模型通过 llama.cpp Android JNI 推理；
  视觉主模型与 mmproj 通过本地 llama-server 子进程加载，可与文案模型同时加载。
- 下载模型页：恢复 4 个文案模型 + 2 个视觉模型的下载清单；下载由 Android 系统
  DownloadManager 管理，页面显示下载进度、失败状态与已下载列表，可取消/删除。
- 关联模式：电脑二维码配对、设备心跳、把聊天转发给 PC；失败或断开时可回落到本地
  模型或离线陪伴。
- 在线模式：OpenAI 兼容接口，可用 DeepSeek 等。
- 宠物互动、提醒、人设、主动搭话（页面存活计时，后台受系统调度）、结构化轻量记忆。提醒支持循环间隔和单次日期，
  列表提供显式删除；到期同时发送系统通知、显示宠物气泡并语音报读。Android 12+
  声明并在需要时请求「闹钟与提醒」精确闹钟权限，未授权时按系统允许的非精确方式触发。
- Piper 与 MeloTTS 两个离线语音引擎（sherpa-onnx ONNX）；Android 端已移除系统 TTS 引擎。
- TTS 延迟优化：页面启动即在后台预加载上次选定的当前引擎（语音关闭时也加载）；语音页切换引擎时立即保存选择并显示加载进度，加载期间禁用引擎下拉与试听。播报改用 `OfflineTts.generateWithCallback` 按句回调，回调中复制采样加入队列，独立播放线程用 `AudioTrack.MODE_STREAM` 在首批采样到达时开始播放；停止或新播报通过回调返回 `0` 结束当前句之后的旧合成。
- 聊天语音输入：内置 sherpa-onnx 流式 Zipformer small CTC 中文模型（int8，约 26 MB），
  使用 `OnlineRecognizer` 在手机本机边说边识别，中间文字实时显示在输入框，最终结果到达后
  替换；不依赖系统语音服务，录音不上传。首次进入聊天页会把模型解包到应用私有目录并在后台
  预热。
- 6 个小游戏、桌面悬浮宠物（系统悬浮窗 + 前台服务）。
- 互动游戏与 PC 对齐：猜拳、掷骰子、井字棋均改为三局两胜并接入 PC 同款“大肥鱼作弊”钩子（1:0 时触发同手势放大、9 点骰子、盘外三连）；井字棋还有子效寿命、盘外 16 点与 5×5 棋盘。扫雷改为 7×7 / 7 雷 / 无生命 / 长按插旗；数独改为随机唯一解、简单普通困难（38/46/52 洞）、错误计时与数字清除；猜数字改为最多 5 次。六款游戏的「再来一局」和操作按钮禁用态按 PC 规则处理。
- 移动端游戏界面优化（第 23 轮）：数独去掉数字备选区「清除」键，改为 9 个数字键铺满；中间状态行固定 30px 高，随选择/对错自动切换（新局、已选中、填对啦、错误、完成），错误数字仍在 3 秒后自动清除。井字棋不再显示盘外 16 个空位的虚线方框（保留触摸热区，盘外棋子仍显示虚线圈/闪烁/连线）；底部提示改为两行居中并放在游戏区域底边框线上方 20px：第一行「新的1局，用户先下 (X)」、第二行「每颗棋子只能活3步，注意闪烁提示。」，落子后的状态提示只替换第一行。扫雷按 PC 统一样式：未点开格为蓝色实心、3px 圆角、2px 间距，点开后浅底细边且按 PC 色板为数字着色；旗和雷使用 PC 的 SVG 矢量图标（含错误旗、爆炸格的浅红底红边状态）。猜拳「石头/剪刀/布」三键移到「我还没出手～」文案下方，距上文案 16px、距游戏区底边 31px，与掷骰子按钮上下间距一致。
- 移动端界面优化（第 24 轮）：① 开关显示：除保留 BFCache/back_forward 重建外，新增独立于导航类型的 DOM 自修复——pageshow 后 0/120ms 与 500ms 周期把 checkbox/aria-pressed 按已加载 state 重新对齐（聊天 4 个模式、宠物置顶/显示气泡/自动动作、设置 3 开关、语音、记忆、主动搭话），只修 DOM 不写存储；`renderLocalCard` 的自动选模型/模式修正及动作范围选择改为同步 `saveState(true)`。② 聊天输入：快捷分析浮层打开时在 pointerdown 先聚焦输入框再收起浮层，避免 290px→0 的收起位移使 pointerup 落到消息列表、丢掉第一次点击；现在一次触摸即可聚焦并弹出输入法。③ 模型加载：修复设计稿里被悬空 `.mf` 选择器带失效的 `.mf-bar` 样式，恢复 4px 圆角进度条；加载文案/视觉模型时对应条进入移动进度动画（progressbar/aria-busy），加载结束后按设计稿显示 10% / 100% 的占用宽度（文案 10%、mmproj 100%）。
- 移动端模型下载修复（第 25 轮）：新连接的 HUAWEI Mate 80 RS（SGU-AL10，HarmonyOS 7.0.0.130 / API 26，经卓易通 `com.droi.tong` 运行 Android 版）上实测：原 `local_models.json` 的 hf-mirror 地址会 302 到 Hugging Face Xet CDN，下载 Qwen3-0.6B 时 DownloadManager 从 0% 变为失败（HTTP 429；Xet resolver 配额限流），另有等待重试一直 0% 的阶段。已将 8 个文件 URL 全部换成 ModelScope 魔搭官方直链（文案 4 个：`unsloth/Qwen3-0.6B-GGUF`、`Qwen/Qwen2.5-1.5B-Instruct-GGUF`、`Qwen/Qwen2.5-Coder-1.5B-Instruct-GGUF`；视觉 2 个：`Qwen/Qwen3-VL-2B-Instruct-GGUF`、`unsloth/Qwen3-VL-4B-Instruct-GGUF`），本地文件名与预期字节数不变；8 个 URL 的 Range 请求均为 206、返回长度与配置逐项一致且首 4 字节为 `GGUF`。真机实测 Qwen3-0.6B 约 6–10 秒完整下载（396,705,472 字节，DownloadManager STATUS_SUCCESSFUL，UI「已下载」）。同步把失败原因显示为可读的「下载源繁忙，请稍后重试（HTTP 429）」并为未勾选模型就点开始下载增加 toast 提示（原有按钮提醒保留）。
- 移动端长文案换行（第 26 轮）：`m-model-download.html` 的 `.dl-sub` 增加 `overflow-wrap:anywhere; word-break:break-word`，`.dl-path-label { white-space:nowrap; }`；运行时把「模型保存在：」放进标签 span，对模型目录做 HTML 转义并仅在每个 `/` 之后插入 `<wbr>`，便于浏览器在路径分隔处断行。修复前 390px 宽度下该段落 `scrollWidth=591px`（`clientWidth=350px`，被 `.screen` 的 `overflow-x:hidden` 裁切）；修复后 320/360/390/412/430/440/480/509px 宽度 `scrollWidth` 均等于 `clientWidth`、右缘留在 16px 安全边距内、中文标签保持一行；自定义超长无空格目录名仍可由 `anywhere` 兜底。原完整路径文本与下载状态不受影响。
- PC 2.0 规则补齐（第 27 轮）：① 养成：新增亲密度 12（PC 后台字段，UI 与 PC 同口径不单列）；运行计时每满 1 小时饥饿 −5，并按扣后饥饿扣心情（<50 为 −10、≤0 为 −20）；喂食 +35 饥饿/+0.5 亲密度、喝水 +5/+0.1、摸摸 +5 心情/+1 亲密度，聊天回应 +0.35 亲密度；原生悬浮窗单击也按点击宠物 +5 心情/+1 亲密度；饥饿≤0 不可开局；六款小游戏整场按 PC 规则结算（胜 +15 心情/+0.6 亲密度，负 +0/+0.3，均 −5 饥饿），返回宠物页显示 PC 结果台词和 happy/game_lose 动作。② 回复流式：原生 HTTP SSE 逐行回传，在线流式请求 stream=true/temperature0.85/top_p=0.92/max_tokens1024/180s，需 API Key，根地址自动补 /v1/chat/completions；本地模型用 nativeGenerateStream token 回调并隐藏 think；关联/离线按 PC 的 2 字渐进节奏显示。首句收齐即入 TTS 队列，后续逐句续播。③ 记忆：新增「学习聊天」「关时回忆」独立开关；规则式抽取补结构化事实（姓名/生日/所在地/宠物/手机号/工作/自定义事实）、factKey/value/importance/emotion、新事实 supersededBy 覆盖旧值，最多2候选/轮，当天上限、空值/问句跳过等按 PC；未做手动新增/记忆列表/单条删除的管理界面（按用户确认只补开关和抽取规则）。④ MeloTTS 英文女声：加入官方 sherpa-onnx vits-melo-tts-en 的 EN_FEMALE（5 speaker 中第0个 EN-US，对应 PC EN_FEMALE）；引擎加载/预加载/试听按音色选权重，中文 ZH_FEMALE 保留。⑤ 输入/API：主输入框改自动增高 textarea，Enter 发送、Shift/Ctrl+Enter 换行、IME 组合态不误发，2000字截断；API 规则见②。⑥ 文件分析：一次只收1个附件；图片入口300MB、文件/文档100MB；提取总量16000字、PDF前8页、DOCX1200段、XLSX前2表×前80行、PPTX前15页；旧版 .doc/.xls/.ppt 提供本地 OLE 文本回收（无需 Office，但复杂版式不等同 PC Office COM 的保真度）。⑦ 主动搭话：新增判定间隔10–180（10分钟步进）、冷却0–180（1分钟）、基础命中率5–95、没中加成0–30、加成上限0–80；quiet默认01:00–08:00并迁移旧23:30；取消JS页面隐藏守卫，实际后台仍受Android WebView/省电调度。本轮回归 49 个脚本、1134 项检查通过。
- 宠物大小统一与缩放修复（第28轮）：① 宠物页静帧、全部动作帧与原生悬浮窗统一使用 PC 的 238×245 CSS 画布（100% 对应 PC 默认 0.70 比例）；为避免画布宽高比不同导致大小跳变，每个动作都以可见内容高度归一：`H = (350−60)×0.70×缩放% = 203px×缩放%`；宽动作按 PC `340×0.94×0.70=223.72px×缩放%` 上限居中裁切，不再按宽度 FitCenter 缩小。② 缩放滑杆最小值 50%→30%，范围 30–150%、step5，默认仍100%；旧存档低于30规范到30。③ 网页动作切换与拖动滑杆即时重算当前图片宽高/clip-path，同一动作不重启；原生服务把 VIEW 基线改为238×245dp、PetActionEngine按同一可见高度/底部留白/水平裁切公式生成 Matrix，并在View真实尺寸变化时再次refit，当前动作及之后动作都采用用户选择的尺寸；原生启动前占位图也生成为238×245归一画布（可见203px）。
- 记忆多选按钮样式统一（第29轮）：将 m-memory「会记什么」下方的5个多选按钮（喜好/日程/习惯/情绪/健康）改用与 m-pet「动作范围」按钮逐项相同的样式：容器4列等宽网格、gap6px；按钮 `grid-template-columns:1fr auto 1fr`、min-height44、padding0、min-width0、nowrap、overflow:hidden；未选与已选文字位置不跳动，勾选 `tick` 固定占左列、10×10、用visibility隐藏/显示。选中态同为浅蓝底/主色边与文字/500字重。仅改视觉与布局，5类别顺序、默认选中、点击状态持久化与原筛选逻辑不变。回归 52 个脚本、1176 项检查通过。
- 移动端报读无缝队列（第36轮，v2.1.0，按查询会话方案）：① **不再逐句重建TTS任务**：旧 `createStreamingSpeech` 每遇标点等上一句Promise结束再speakText下一句，而speakText先stop/重建AudioTrack；关联PC更每句一次 `/api/link/tts`整包下载。现一次回复的所有片文本/PC PCM绑定一个 `SpeechQueue`会话，由原生 `beginSpeechQueue/appendSpeechQueueText/appendSpeechQueuePcm/finishSpeechQueue` 管理；后台单合成线程与独立播放线程通过同一FIFO/同一AudioTrack重叠，不因句界stop，只在真正播完或用户打断释放。② **首短后续并句+预取**：移植PC `StreamSpeechChunker`同阈值（首句自然句界即开声；无句界≥16字遇逗号可切、首段≤28；后续攒≥24字优先最后句界、≤80；尾段flush；去除代码块），后句合成在本地引擎生成前段音频后立即开始，与前段播放重叠。原生播放线程先尝试预写至约200ms PCM，缓冲满也可启动以防欠载；真实Sony实测未play时AudioTrack.write返回0，原生自适应首次0立即同一轨play继续写，不再把0误报播放失败/不重建轨，已play后的短暂0也重试。缓冲仍约0.5秒，PCM上限180秒/会话总文本上限3600字。③ **关联PC连续音频流**：capabilities.tts.streaming受信白名单校验，手机一次NDJSON `/api/link/tts/stream`，校验streamId/sampleRate/pcm_s16le/audio序号，start后立即创建原生PCM会话，每个audio片base64解码append同一轨；整段流只一次请求。取消/新回复会中止HTTP（原生httpStreamCancel/浏览器AbortController）并POST `/api/link/tts/cancel`，旧worker/序号迟到不污染新回复；未提供streaming的旧PC继续WAV整包兼容。④ **交互保持**：聊天自动报读用新队列，手动点击重读/试听/主动搭话/提醒仍走既有speakText单次完整朗读；暂停/恢复/播放中/已暂停指示共用activeSpeech，新回复打断旧队列，取消无错误提示。⑤ 完整全量回归与真机验证见报告。
- 关联语音稳定切换、视觉去重与PC自然语言画图/表情包（第35轮，配套PC v2.0.10）：① **麦克风忙碌修复**：`RemoteVoiceCapture.run`取消也执行状态清理，`stop()`立即释放逻辑busy且新start使用新token/新AudioRecord；旧worker迟到退出只处理自己的token，不能清掉新会话busy也不能提交旧结果；`LocalVoiceInput`同样token保护。PC FunASR (PC端) ↔ 本机语音识别来回切换、快速取消再开不再出现额外“语音输入正忙”或不可用，CosyVoice2播放链路不受影响。② **关联视觉文案去重**：不再把整段手机宠物人设嵌套发送给PC；改为精简专门图片分析system+只输出一次要求，PC和手机双重安全折叠整篇重复或相同相邻段，不同多段分析不截断。③ **关联对话原生画图/表情包**：PC `/api/link/chat`识别“帮我画一张…”“帮我生成一张…”等开头（含礼貌/称呼前缀、表情包/贴图关键词），真实调用ComfyUI贴纸或插画生成并回传PNG；过去式聊天不误触，普通聊天仍由LLM。PC `/api/link/image`显式入口复用同一意图，手机输入“帮我生成一张开心的表情包”生成真正表情包。④ **生成图片显示修复**：新增`generated-image`消息和专用全图气泡，168px宽、等比高度自适应、object-fit:contain，保留完整透明贴纸/插画和一次画好了文案，不再当168×84缩略图裁切，不额外追加随机贴纸。⑤ **解析浮窗两行布局**：PC ComfyUI可用时第四入口独占固定290px面板第二行并横跨整行，首行三个原按钮等高减半且图标/文案水平和垂直居中；关闭服务恢复单行原布局，图标尺寸不变。⑥ 旧功能/108动作/配对/语音/游戏/内存全部回归通过；PC绿色版与GitHub v2.0.10详细见PC发布说明。
- 关联模式共享PC本地服务与三项修复（第34轮，配套PC v2.0.9）：① **实时能力发现**：PC `/api/link/device/ping`、`/api/link/info` 返回 protocol2 capabilities；FunASR/CosyVoice2/MeloTTS/ComfyUI 只有真实运行就绪才 available，视觉同时识别独立视觉服务GGUF+mmproj、主服务mmproj、在线视觉。手机完成关联且关联模式/网络开启才显示PC选项，服务关闭定时刷新后自动隐藏。② **PC语音引擎**：语音页下拉在本地 Piper/MeloTTS 后动态追加「CosyVoice2 (PC端)」「MeloTTS (PC端)」；手动选择持久保存，试听和自动回复/逐句朗读通过 `/api/link/tts`，PC严格按所选服务合成WAV→手机以原生AudioTrack播放单声道PCM16，不回退本地内置引擎；保留音量/语速、Melo中英女声、停止/完成/错误回调。③ **PC FunASR语音输入**：语音页新增仅PC ASR可用时显示的语音输入方式：自动选择（默认，优先PC FunASR）/本机语音识别/FunASR (PC端)；聊天麦克风在关联可用时录PCM16→`/api/link/asr`→PC FunASR `/transcribe`，不再调用手机本地识别模型；PC未开启时回退本机。新增RemoteVoiceCapture原生录音、PC端FunASR服务/客户端转写helper。④ **ComfyUI (PC端)**：PC ComfyUI在线时聊天附件网格动态出现入口；输入提示词点击由 `/api/link/image` 调PC生成，结果PNG/JPEG在手机显示为宠物图片消息；不可用不显示且PC再次校验在线。⑤ **配对自动关闭**：PC弹窗最终「允许关联」后手机轮询approved保存凭据并清除pending，成功浮层标记关闭约1.2秒后自动回首页聊天，无需手点去聊天；拒绝/过期/取消保留。⑥ **视觉误报修复**：根因是手机图片分析未走关联模式；新增在线>关联>本地图片路由，经 `/api/link/vision` 把手机原生预备的真实原图发送到PC，由PC实际加载的视觉模型分析；新增原生图片缓存读取但限制只允许app私有analysis_images。双模型/主mmproj/在线来源准确上报，失败给真实原因，不再以手机无模型误判PC。⑦ **安全兼容**：新接口沿配对令牌鉴权、限大小；旧PC无capabilities手机按不可用；重新建立本地/PC TTS或视觉回退。新增移动版发布说明、完整回归与真机复核详见TEST_REPORT*.md及配套PC发布说明。
- 六款移动端游戏按新设计统一优化（第33轮）：完整采用 `NewUI/mobile-latest/` 最终六张游戏设计稿，旧版小样留存Cache。设计画布专用存储shim与内嵌的运行时副本被剥离，生产构建继续由 `build_android_assets.py` 注入统一 `bf-platform.css` + `bf-bridge.js` + `bf-ui-memory.js` + `bf-game-bridge.js`。① **共同显示**：二级标题24px/700、副标题14px/400灰蓝、顶部状态20px/32px/600深青、主结果20px/32px/600深色、说明14px/21px/400灰蓝且距主结果4px；卡片/按钮/棋盘/底栏的圆角、留白、强调色与字体层级全取新稿。390×844与360×740六页均无横向溢出、页面恰填视口、主屏底与底栏衔接。② **掷骰子/猜拳**：恢复顶部双色「用户 0 : 0 大肥鱼」20px等宽/600/32行高，三局两胜提示统一14px/400/20px；骰面/手势居中、随机、三局规则与结算保持。③ **扫雷**：新战况`雷 7 / 旗 0，已开 0 / 42`同步HTML与JS，顶部20px深青；格阵、长按470ms插旗、首翻安全、计旗、胜败、重置全保留。④ **井字棋**：规则区三行（3局2胜/每颗正常子只能活3步…/X是用户，O是大肥鱼。）各14px/20px/400灰蓝、高62px；主提示`.ttt-msg`20px/32px/600、副提示14px/21px/400且4px间距；普通局#round置空且`:empty{display:none!important}`不占位，**比赛结束的用户/大肥鱼获胜标题仍显示**；提示区域pointer-events:auto恢复可操作。三子寿命、闪烁、盘外作弊、三局两胜与149项回归全过。⑤ **数独**：顶部错误/用时20px/32px/600深青，主提示20px/32px/600初始用深色，副提示14px/21px/400+4px；键盘/难度/计时/错误/3秒清除/结算重置保持。⑥ **猜数字**：新边界与次数大字层级、顶部20/32/600、prompt14/20/400；结果/说明初始隐藏，真实猜满5次或猜中后显示（结果20/600、说明15/22.5/400、间距4px）。390完成态一屏；360按新稿在`.screen`纵向滚动可把「再来一局」完整滚到可见。⑦ **验证**：新增 `test-round33-new-game-design.mjs`163项（canonical标记/无shim/脚本数量/外部模块单次加载、六页两档计算样式与布局、TTT三行规则隐藏round与pointer-events、Number真实输入终局与滚动可达）；旧游戏套件仅更新与新稿冲突的预期（24/13→20/14、Mines新标点、TTT常规局隐藏局数而结算保留、Sudoku高30→32）后全部通过。
- 体验优化与常驻增强（第32轮）：① **记忆二次优化**：保留第31轮同会话TAB/下级页往返的滚动与控件恢复；滚动改存WebView sessionStorage `bf:ui_navigation_scroll_v1`（仍按页记录 window/main.screen/#petScroll的[top,left,maxTop]并有底部锚点），滑块/开关可见值镜像仍存localStorage `bf:ui_navigation_v1`。主动关闭/强停/进程回收后新WebView会话滚动表为空，宠物/聊天/设置3个TAB均从顶部开始（首次升级自动删掉旧localStorage里的scrolls）；缩放、音量、自动动作、聊天/网络模式、免打扰等滑块/开关仍由持久化业务状态驱动，重开后保留。② **宠物区域240px**：设计与内嵌 m-pet 的 `.stage{min-height:240px}`（原300）；无气泡/气泡隐藏时默认宠物区域实测240px，高倍率仍由内容自然撑高。240下显示气泡若头顶空间不足，只在气泡可见期间临时把舞台向下让位，气泡体+尾尖始终在舞台内、标题下、可见宠物头顶上方且保留正间隙；隐藏立即移除内联高度回240。390×844与360×740、宠物50–150%及气泡100/150/200%长文本换行均通过82项量测。③ **关于页**：构建不再把设计稿新简介覆盖成旧长句，直接采用「一只住在手机里的陪聊宠物。本地模型驱动，离线也能说话，数据留在本机。」；4段作者自述/标题/14px正文25.9行高/首行缩进/结尾居中样式保持并与设计稿重建比对一致，Sony v2.0.5截图确认。④ **置顶常驻**：PetOverlayService保持specialUse前台+常驻通知，manifest加 `android:stopWithTask="false"`；START_STICKY只在 wanted&&canDraw 时返回，关闭后退START_NOT_STICKY并停止；onTaskRemoved挂约1.5s的AlarmManager看门狗，BootReceiver开机/看门狗时在wanted、权限、!isRunning（真正新进程）都满足才尝试startForegroundService；同进程仍存活则幂等跳过。Android12+每次startForegroundService调用都由onStartCommand先`promoteToForeground()`（含已在运行的看门狗调用），修复了首版实机复现的约5秒后`ForegroundServiceDidNotStartInTimeException`；MY_PACKAGE_REPLACED下Sony拒绝后台提升，故不在此广播重启服务，Activity回前台再恢复。实测最终包在Sony开启置顶→Home→最近任务滑掉App卡片后>11秒仍显示且进程存活、无异常日志；关闭置顶后正常退出移除。⑤ **缩放下限恢复50%**：网页4处snap/输入、原生snapPercent、设计滑块min=50同步；旧<50保存值重载归一到50%，原生/网页一致，150%上限与5步进不变。⑥ **关联模式默认关**：新状态chat.modes.link=false且模板swLink去checked，local仍true；旧版未配对默认true做一次迁移关闭（已有效配对保留），用户手动再开启可持久保存。
- 游戏排版与页面导航记忆（第31轮）：① 掷骰子顶部「用户 0 : 0 大肥鱼」比分行由17px提到24px/600、行高38.4px，与猜拳顶部比分文字的字号/字重/行高一致；两游戏「3局2胜」提示统一为13px/400、行高20.15px（猜拳由18px下调，骰子保持13px），保留两行预留高度。② 骰面点数上方重复的「用户」「大肥鱼」两组24px标签、猜拳手势上方重复标签全部从设计源移除，顶部比分仍保留身份；骰子flex列在提示下缘→结果上缘之间居中（去掉旧的20px偏置和坏掉的选择器），猜拳`.g-hands` flex占位并把上下margin统一为结果区同一14px；实测390×844与360×740：骰子整体中心=间距中点371.796875/319.796875px，猜拳出拳后两枚SVG中心=372.796875/320.796875px，上下留白相等。③ 扫雷格改flex水平+垂直居中、padding0；红旗/错误旗/踩中雷/未插旗雷都居中。旗子图形原本向左偏2 SVG单位，整体`translate(2 0)`补偿；DPR2截图实际墨迹中心对格中心：旗/红雷/黑雷均在≤1个设备像素内（多数0~0.5px）。④ 新增通用`bf-ui-memory.js`并注入22/22页（含6款游戏；游戏不加载bf-runtime也记录）；localStorage `bf:ui_navigation_v1`按页面路径独立记录滚动区(scrollTop/scrollLeft/旧maxTop)、全部range值、button.switch aria-pressed及input.sw-ctl checked，最多80页。切底部TAB或进入下一级再返回时恢复之前滚动位置，回到顶部会覆盖旧位置；处在底部时记录底部锚点，聊天历史增长后保持最新消息而不误用旧scrollTop=0。滑块与开关业务状态仍由原持久化驱动，UI快照不覆盖规范化/重置后的真值；滚动恢复在加载后多时点复测，用户触摸/滚轮/按键立即取消后续恢复。浏览器实测设置85px↔宠物#petScroll300px↔聊天260px、语音35px、记忆220px及宠物4滑块/语音2滑块/记忆3滑块与相关开关；Sony真机宠物滚动后切TAB再返回画面位置保持。详见TEST_REPORT*.md。
- 容量瘦身与TAB开关显示修复（第30轮）：① 英文MeloTTS EN_FEMALE 权重由官方FP32 170,604,201字节动态量化为int8 53,545,524字节，仍为5个speaker/44100Hz/EN-US sid0；打包deflate后APK内约33.8MB（原162.7MB），同时保留官方原包于Cache供回滚。② 按用户确认只保留arm64-v8a原生库，移出并停止打包armeabi-v7a（仅语音库5.73MB）和x86_64（语音+本地模型9.17MB）；不再支持32位/x86模拟器。③ 删除未引用的2个旧游戏结果演示页（m-game-dice-result、m-game-rps-result2）及构建产物，设计/发布页24→22；删除无引用JS变量streamed与函数syncOverlaySwitch、Java未用holdWidth字段，移出重复playstore-icon。④ TAB/恢复开关：修复函数改为每轮直读SharedPreferences最新快照而非只信页面内存旧state，设置页三开关/聊天四模式/宠物三开关/语音/记忆/主动搭话及原未覆盖的动态提醒行、人设启用均按存储值立即刷新；pageshow/可见时立即同步并在0/120ms及500ms兜底，恢复首帧临时禁用轨道/滑块过渡，避免返回时旧值闪动或错轨迹（只改DOM，不写存储；正常点击动画保留）。
- 宠物动作：接入 PC 版动作库（150 个动画片段）。未置顶时喂食 / 喝水 / 摸摸在显示区播放动作；置顶后默认原地动作，点击宠物触发摸摸（元气挥手 ↔ 害羞惊讶轮流，60 秒内连续点 3 次起触发傲娇生气），拖拽时播放拖拽动作、松手回原地；勾选动作范围后按动作间隔随机轮播所选分类动作，空档中每 7 秒播一次眨眼，规则与 PC 版一致。
- 动作调度与 PC 对齐：新增「自动动作」开关（默认开）；关闭后当前动作和眨眼仍可播放，但空档不再切下一段动作；眨眼优先于下一段动作，必须播完；点击 / 喂食 / 喝水 / 拖拽等强制动作结束后恢复原有 idle 计时，不清空等待时间。
- 动作范围分包：APK 只显示包内实际包含的动作范围选项；未打包范围不显示、不播放。完整动作库不随筛选被改写，打包工具在构建时生成临时筛选资源并自动校验 APK 完整性。
- 桌面悬浮宠物：开启置顶后先播放「启动-蓝鲸现世」，取消置顶后先播放「退出-女仆屈膝礼仪」，动作播完才完全移除悬浮窗。
- 气泡定位与外观：未置顶和置顶气泡都按当前动作帧的可见 alpha 头顶（不是裁剪后的透明上沿）定位，与 PC 的头顶间隙规则一致（默认约 2px，随缩放变化）；置顶气泡补上底部尖角，并使用独立的系统悬浮窗，气泡出现/消失/换行不会移动宠物窗口；页面换帧时气泡同步跟随。
- 控件规则与 PC 对齐：缩放 50–150%（第32轮恢复原下限50%，5步进）、气泡文字大小 30–200%、气泡驻留 10–120 秒（默认 60）、动作间隔 20–200 秒均按 5 步进，语音音量 0–100%（5 步进）、语速 -10–10（1 步进）；宠物页新增「显示气泡文案」和「自动动作」开关（默认开）、PC 测试气泡按钮；语音页「说话间隔」含 3–5 / 5–10 / 10–20 / 20–35 / 35–60 分钟五档并实际驱动待机问候。
- 滑杆触区与滚动：用手指在滑块热区纵向滑动时只滚动页面，不再把滚动误判为点击滑块而跳值；确认是滑块横向拖动或轻点后才调整数值。真机 m-voice 验证点击/横拖仍生效，m-memory 可滚动页面验证触区纵划只滚动不改值。
- 置顶控制：宠物缩放、气泡文字大小、气泡驻留、显示气泡、动作间隔/自动动作/动作范围、说话间隔、免打扰/主动搭话等控制继续作用于悬浮宠物；页面的测试显示、喂食、喝水、摸摸会直接驱动悬浮宠物，而不是页内预览。悬浮宠物的启动/待机问候和点击/喂食/喝水/测试文案使用 PC 文案池。
- 记忆规则与 PC 对齐：手机记忆页改为「记忆半衰期」7–90 天（默认 30）、「每天最多学习」1–20 条（默认 8）、「一次最多回忆」1–10 条（默认 6）；每天学习上限实际生效，回忆排序按当前对话相关度和半衰期衰减计算；旧记忆条目全部保留，旧「保留时长」字段留在状态中但不再作为硬裁剪条件。
- 聊天麦克风：第一次点击进入蓝色监听状态并持续听写，再次点击关闭并恢复默认图标；识别由本机流式模型完成，说话时中间结果实时显示在输入框，最终结果到达后替换临时文字；失败时保持监听状态，避免点到一半自动变灰。
- 未置顶宠物页：标题和宠物舞台整体固定，只有舞台下方 5px 处开始的内容区滚动；在宠物区域或 5px 间隙内滑动不会带动下方内容。
- 聊天输入区：恢复「+」和「麦克风」按钮；「+」面板提供拍照分析、图片分析、文件分析三个入口。文件分析从手机文本文档、DOCX / XLSX / PPTX 和文本型 PDF 提取文字并交给当前对话引擎（离线时直接展示提取内容）；图片分析 / 拍照分析通过在线或本地视觉模型处理，聊天回复中保留图片缩略图。第 19 轮起三个解析入口按新设计先添加附件卡（缩略图/文件名、类型、大小、移除按钮），输入区变为两行文本框；用户补充处理要求或直接发送默认要求后才发起分析。消息按 PC 规则显示 `【图片解析】` / `【PDF解析】` / `【文档学习】` 等标题，无文字时使用 PC 默认分析要求；文档读取失败时阻止发送并提示移除。
- 扫码关联：扫码页扫描区改为原生相机实时预览（TextureView 位于 WebView 透明扫描区下层，离开页面自动释放相机），保留原设计扫描框/扫描线和提示；扫码帧用 ZXing 识别。手动输入配对码不再调用系统提示框，改用设计样式的底部弹窗，并在其中提供「电脑地址」输入框、六位配对码格和数字键盘；地址可省略端口（默认 51500）。
- 本地模型卸载：点击「卸载模型」后，三个模型选择区恢复「请选择...」/「未选择」默认文案与默认状态栏；再次打开下拉菜单仍列出已下载模型，手动选中后重新显示模型名。
- 聊天文案长按菜单：长按或右键单条聊天文案显示与 PC 右键一致的菜单（复制文字、复读这条回复、删除这条消息）；删除写回聊天历史。向上查看历史时删除消息保持当前可见内容位置；有新消息发送时自动滚到底部，并处理表情图等图片晚加载造成的高度变化。
- 主动搭话与 PC 对齐：采用基础命中率 35%、每次未中 +10% 至封顶 40% 加成、20 分钟冷却、间隔、安静时段、免打扰与聊天忙阻塞；「搭话测试」走 PC try_now 语义：先判阻塞，再按命中率抽取；试运行命中显示 PC 预览气泡（手动测试并报读），未命中不显示；真实命中用当前聊天模型生成主动搭话并写入历史、显示并报读。
- 语音输入送 chat：识别中间及最终文本进入文本输入区；发送后原文出现在聊天区域并清空输入，自动滚动到最新消息。
- 输入法与解析浮层互斥：输入法打开时点「+」先收起输入法（原生 hideKeyboard）再展开解析浮层；浮层打开时点文本输入区先关闭浮层并聚焦输入框，二者不同时显示。
- 工程瘦身与代码清理（第 21 轮）：移出 56 个 Android 资源构建未使用的设计变体/元数据（7.79 MB）、2 个未参与编译的 AAR 源包（31.70 MB）及未打包的 x86 JNI（22.80 MB），共 60 个条目、65.33 MB；移出到 `Cache/BigFatFish_Android_v2.0-cache/round21-pruned-source`，清单见 `round21-prune-manifest.json`。删除旧的 MediaStore 拍 QR 截图 + EXIF 旋转 + RGB 解码链路、未用的桥接项（vibrate/openUrl）、无引用函数、`.bf-days` 样式、无用 drawable、3 个无实际调用的权限和 2 个无用的系统语音查询声明。构建工具仍用 3 个 ABI 与 24 个设计页面，清理后已验证可完整构建。
- APK 减重（第 21 轮）：最终 APK 301,297,278 → **290,311,734 字节**（-10,985,544 字节，约 -3.65%，条目 550→549）。8 张静态聊天表情 PNG（832×832、总计约 7.79 MB）由新的构建工具重新编码为同尺寸质量为 90 的 WebP；整个表情包 7,791,105 → 1,732,440 字节。Piper TTS 的 `zh_CN-huayan-medium.onnx` 在 zipalign 后用 deflate level 9 重压，在 APK 中 63,201,423 → 58,417,259 字节（解压后仍是 63,201,423 字节），真机已重新抽取并成功加载 Piper。`build_chat_stickers.py` 负责 WebP 转换，`android_package.py --recompress-only` 与 `build_android.ps1` 负责重压和二次对齐。
- 运行响应与省电（第 21 轮）：状态保存只在序列化内容变化时写入（同状态连续跳页不再重写 15 KB 的 SharedPreferences）；本地下拉卡片每秒轮询时若快照不变直接跳过 DOM 更新，页面隐藏时停止轮询；`localState` 原始 JSON 相同则复用解析结果；模型下载刷新与主动搭话定时器在隐藏时不做无效工作。聊天图片/表情图增加异步解码；页面设置 `touch-action: manipulation` 去掉双击缩放等待。宠物文案的整块气泡（含行间空白、内边距）现在都触发报读，不用再精确点中字缝；配对结果页被弹窗盖住的「手动输入配对码」幽灵按钮已隐藏。
- 第 21 轮交互审计：自动枚举 24 个页面的全部可见自定义控件，检查直接/委托事件监听、中心点遮挡命中和本地链接目标；52 个本地链接目标全部存在、所有控件有处理器、无控件中心被盖住，未发现点击/跳转死路。新增 `test-round21-performance.mjs` 10 项、`test-round21-interaction-audit.mjs` 5 项、`test-round21-asset-pack.mjs` 5 项并通过；完整回归 **35 个脚本、990 项检查全部通过**。真机复测扫码、输入法互斥、长按菜单共 11 项，另加 Piper 重压资源加载 3 项、单次触摸五段跳转 2 项，全部通过。
- 开关状态一致性（第 22 轮）：统一修复「开关操作后又显示旧值」。所有开关操作改为点击当次同步 `saveState(true)` 写入（连接网络、免打扰、聊天表情包；聊天页 4 个模式；宠物显示气泡、自动动作、置顶；语音、长期记忆、主动搭话、试运行、提醒行、人设启用），不再依赖 100 ms 延迟保存。新增全局恢复守卫 `installResumeGuard`：页面从 BFCache 恢复时若本地存储状态已变化就隐藏旧帧并 `location.reload()` 从头水合；WebView 以历史回退（NavigationType `back_forward`）重新加载页面时，浏览器会在启动脚本之后恢复表单旧勾选，故统一重建一次，切回后 checked/aria-pressed 与 SharedPreferences 一致。设置页原来单页的 `pageshow(state=loadState)` 局部补丁已移除，归并到统一守卫。
- 全 APP 开关审计：14 个持久化布尔开关覆盖设置 3、聊天 4、宠物 3、语音 1、记忆 1、主动搭话 2；另验证动态提醒开关、人设启用开关。测试逐项验证三点：进入页面时显示 = 存储；点击同一事件后存储/显示都翻转；经宠物 TAB 离开再回来两者保持。2 个新增回归 `test-round22-switch-consistency.mjs` 7 项、`test-round22-switch-restore.mjs` 7 项；完整回归 **37 个脚本、1004 项检查全部通过**。`m-model-download` 的 6 个下载勾选框为临时多选列表不是持久开关，每次进入由下载状态重建，不计入持久化开关。
- 本地视觉分析：拍照、图片分析，以及带图片的文件分析会优先使用在线视觉模型；在线不可用且本地模式已选择视觉主模型/mmproj 时，自动加载并调用本机视觉服务。普通聊天和纯文本文档继续使用文案模型。
- 拍照确认页：系统相机拍完后先显示铺满照片区的预览（使用分析尺寸原图），提供「重拍」「返回聊天」「确认照片」，确认后把刚拍的照片加入聊天输入区附件卡，补充处理要求或直接发送后才开始分析。
- 聊天回复语音：点击宠物回复文本可重新报读，文本下方显示「播放中」；播放中再次点击会暂停，再点恢复。同一时间只标记正在播放的那条回复。
- 聊天表情包：设置页新增「聊天表情包」开关（默认开启）；开启后，普通聊天回复会按规则自动补发一张
  PC `SysAtlas/表情图/其他` 目录中的表情图（不会连续发两张图片、相邻表情不重复），关闭后
  不再自动发送。移动端只打包「其他」目录，其他表情分类不会进入 APK。
- 设备权限：提醒接系统通知权限，聊天语音接麦克风权限，拍照/扫码接相机权限，图片接
  照片/存储权限，文件选择接系统文件管理器（Android 12 及以下同时请求存储读取权限）；
  Android 12+ 额外声明精确闹钟权限，在添加或启用提醒且未授权时打开「闹钟与提醒」系统设置。
- 宠物页状态按钮：喂食、喝水、摸摸统一使用蓝色主按钮样式。
- 本地模型选择：文案模型下拉只列已下载的文案类模型，视觉主模型和 mmproj 只列已下载的视觉类模型并成对选择；选文案模型不会自动填入或改变视觉区；旧版保存的视觉选择会在升级时清空一次（`modelRulesV2`）。
- 人设：默认人设正文与 PC `SysAtlas/默认人设.txt` 保持一致，旧手机默认人设首次启动时迁移为 PC 版本；列表按新设计稿统一显示：不显示详情和标签，日期显示在标题下方（14px，不带「创建于」）；默认人设初始日期为 2026-12-01，编辑保存后改为保存日期；自定义人设使用与默认人设相同的大肥鱼头像；操作区中默认人设的「预览」与自定义人设的「编辑」「删除」均位于开关下方居中；默认人设点「预览」直接进入编辑页（名称固定，详情可改并保存）；添加/编辑页移除标签区，详情区固定 460px、可滚动且隐藏滚动条，输入没有字数限制。
- 人设提示词与单选：发送给模型的系统提示词按 PC 版使用当前人设名称与正文（`你现在使用以下人设：…` + 通用规则），聊天、解析文案和自动报读都跟随当前人设；同一时间最多开启一个人设，关闭当前自定义人设会回到默认人设，默认人设不能关闭。
- 已恢复版本号按补丁位依次顺排：2.0.0 → 2.0.1 → 当前 2.0.2（versionCode 2000002）。每次确认发布递增一次，同一版本重复构建不重复加号；第28轮为2.0.1，第29轮为2.0.2。

动作资源来自 PC `BigFatFish_v2.0/SysAtlas/默认动作` 与 `action/`，由
`tools/build_pet_actions.py` 裁剪透明边、转换为动态 WebP，并生成
`android/app/src/main/web/pet-actions.js` 和
`android/app/src/main/assets/pet_actions/manifest.json`。`tools/add_pet_action_tops.py`
为每个动作帧记录可见 alpha 上边距，让 WebView 和原生悬浮窗都能把气泡贴在当前帧的
可见头顶上方。PC 动作库更新后可重新运行该脚本再构建 APK。

文案模型使用 llama-kotlin-android 0.1.7 的 `llama.cpp` JNI 运行库，视觉模型使用
llama.cpp b12602 的 llama-server 与 libmtmd 运行库；详细实现、文件位置、模型表、
限制和日志排查见下文「本地模式与模型下载」一节。

## 本地模式与模型下载

本地模式按原需求恢复：聊天设置页重新显示「本地模式」卡片，并恢复「下载模型」
页面。应用不内置大模型权重，而是在手机上下载 GGUF 模型后，用内置的 llama.cpp
Android JNI 运行库完成本地对话；视觉模型则由随包提供的 llama.cpp b12602
llama-server 在独立进程中加载主模型与 mmproj，完成本地图片、拍照和图文分析。

### 使用入口

1. 打开聊天页（`m-chat.html`）。
2. 「本地模式」默认开启。卡片中可以看到文案模型下拉框与「下载模型」入口。
3. 在「下载模型」页勾选需要的模型，点「开始下载」。下载由 Android 系统的
   `DownloadManager` 管理，离开应用后仍可继续，下载完成后系统会发通知。
4. 回到聊天页，在「文案模型」「视觉主模型」「mmproj 模型」下拉框选择已下载模型，
   点「加载模型」。文案模型和视觉模型可以同时加载；只选其中一个时只加载那一项。
   直接发消息时也会自动加载所选文案模型。
5. 本地模式需要离线断网也可用；会按「在线 > 关联 > 本地 > 离线陪伴」的顺序尝试。
   图片、拍照和带图片的文件在在线视觉不可用时会回落到本地视觉。

本地模式、在线模式和关联模式可以同时开启（宠物模式仍独占）。关联/在线不可用
时会自动回落到本地模式或离线陪伴。

### 当前可下载的模型

目录来自 PC 的 `models/model_catalog.json`，选取设计稿中的 4 个文案模型和
2 个视觉模型（完整地址与字节数见
`android/app/src/main/assets/local_models.json`）。

| 类型 | 模型 | 约大小 | 本地用途 |
|---|---|---:|---|
| 文案 | Qwen3-0.6B Q4_K_M | 0.40 GB | 支持 |
| 文案 | Qwen2.5-1.5B-Instruct Q4_K_M | 1.12 GB | 支持 |
| 文案 | Qwen2.5-1.5B-Instruct Q6_K | 1.46 GB | 支持 |
| 文案 | Qwen2.5-Coder-1.5B Q8_0 | 1.89 GB | 支持 |
| 视觉 | Qwen3-VL-2B-Instruct Q4_K_M（含 mmproj） | 1.93 GB | 图片/拍照/图文 |
| 视觉 | Qwen3-VL-4B-Instruct Q5_K_M（含 mmproj） | 3.73 GB | 图片/拍照/图文 |

视觉模型包内含视觉主模型和对应 mmproj。视觉主模型与 mmproj 成对选择；本地图片、
拍照和带图片的文件分析使用这两个文件。普通聊天和纯文本文档仍使用「文案模型」。

#### 模型选择规则

- 「文案模型」下拉只列已下载的文案类模型；「视觉主模型」和「mmproj 模型」只列已下载的视觉类模型。
- 打开页面时不会自动选中第一个视觉模型；选择文案模型只会改变文案区，不会把文案模型或任何模型自动填入视觉主模型区。
- 用户选择视觉主模型时，mmproj 会同步为同一个视觉模型包；选择 mmproj 时，视觉主模型也会同步，保持成对选择。
- 升级时会用 `modelRulesV2` 标记清理一次旧版保存在状态中的视觉主模型/mmproj 选择；之后用户显式选择的视觉模型会按原样保留。文案模型和聊天数据不受影响。

模型下载地址自第 25 轮起使用 ModelScope 魔搭官方直链（`local_models.json`，2026-12-17 实测）。清单中的 8 个文件均可解析到与配置字节数一致的 GGUF；之前使用的 hf-mirror 地址会跳转 Hugging Face Xet CDN，在限流网络返回 HTTP 429，导致下载 0% 后失败或停在等待重试。若 ModelScope 偶发不可用，可以在下载页重新勾选失败项并再次开始下载。

### 文件位置

- 下载目录：应用的专属外部目录
  `Android/data/com.bigfatfish.mobile/files/Download/models/`
  （页面会显示实际绝对路径）。
- 下载记录对应到应用内的 SharedPreferences `bf_local_models`。
- 没有申请公共存储写权限；卸载应用或清除应用数据会删除模型文件。
- 当前版本没有从系统文件选择器导入任意 GGUF 的入口；从下载页下载的模型会直接
  出现在本地下拉框中。

### 推理实现

- `LocalModelManager.java` 负责目录、下载状态、模型加载、生成和状态 JSON。
- 运行库来自 `org.codeshipping:llama-kotlin-android:0.1.7`（MIT），使用其中的
  `LlamaNative` + `LlamaNative.NativeConfig` 低层 JNI 接口，不依赖该库的
  Kotlin 协程高层 API。
- 模型由 `llama.cpp` 的 Android JNI 库加载和生成（`libllama-android.so` +
  `libc++_shared.so`，仅 arm64-v8a）。
- 提示词优先使用模型自带的 chat template（`nativeApplyChatTemplate`），失败时
  回退到 ChatML；Qwen3 系列会在最后一条用户消息后附加 `/no_think`，并清理
  `<think>...</think>` 输出。
- 管理器用一个后台推理线程串行执行加载、卸载和生成；模型加载和生成都有
  Android 日志：
  - `adb logcat -s BigFatFishLocal`
  - `adb logcat -s BigFatFishJS`
- 视觉推理由 `LocalModelManager` 启动随包的 `llama-server` 子进程
  （`libllama_server.so`，依赖 `libllama-server-impl.so`、`libllama-common.so`、
  `libllama.so`、`libmtmd.so`、`libggml.so`、`libggml-base.so` 以及对应的
  `libggml-cpu-android_*`）。管理器选择本机回环端口，传入主模型、mmproj、上下文和
  单并发参数，轮询 `/health` 后通过 `VisionAnalysisClient` 调用
  `/v1/chat/completions`。状态 JSON 额外提供 `visionSupported`、
  `visionLoadedId/visionLoadedName`、`visionLoadingId`、`visionError` 和
  `visionPort`。子进程的 `LD_LIBRARY_PATH` 指向 `nativeLibraryDir`，工作目录和临时
  目录使用应用私有目录，监听 `127.0.0.1` 并使用受限线程数；应用退出时卸载视觉服务进程。
- 默认模式：关联模式与本地模式开启，在线模式关闭；可在聊天页切换。加载过的
  模型在应用退出（Activity 结束）时卸载，但下载不会因退出而停止。

### 设备要求与限制

- 本案只包含 **arm64-v8a** 原生库（第30轮用户确认，以减容并放弃32位/x86模拟器）；视觉推理服务同时只提供 arm64-v8a 运行库。旧32位设备或x86模拟器不能安装/使用本版。
- 推荐先用最小的 Qwen3-0.6B Q4_K_M 试机；较大的模型需要更多可用内存与存储。
  下载前会检查剩余存储空间并预留约 64 MB 余量。同时加载文案 + 视觉两个模型
  需要较多内存；视觉子进程会占用主模型、mmproj 和 KV cache 的内存。
- 音频 TTS 与本地大模型是两套独立引擎：Piper/MeloTTS 的模型随 APK 内置；
  GGUF 模型在手机上下载。
- 聊天里的文件分析把提取出的文字交给本地文案模型；图片、拍照和带图片的文件分析
  交给本地视觉模型。普通 DOCX/PDF 内嵌图片不单独提取。语音输入由应用内置的流式
  Zipformer small CTC 中文模型在本机识别，不依赖系统语音识别服务。

### 验证状态

已完成的验证：

- `LocalModelManager.java`、`LlamaNative` 相关类已通过 javac、d8 编译并打包进 APK。
- APK 中已确认包含 `classes.dex` 里的 `LocalModelManager` /
  `LlamaNative`、arm64-v8a 的 `libllama-android.so`、`libc++_shared.so`，
  arm64-v8a 的 llama.cpp b12602 `llama-server` / `libllama` / `libggml` /
  `libmtmd` 运行库，以及 `local_models.json`。视觉服务使用 `libc++` 和系统库；
  最初在 adb shell 下用剥离后的官方 arm64 运行库完成了健康检查和图片问答验证。
- 下载页、下载进度、已下载/失败状态、本地选择、加载、自动加载与回退逻辑在
  Chromium 中用模拟桥接做了自动化测试并通过。
- 模型清单 URL 做了 HTTP 解析与文件大小核对。
- 真机上同时加载 Qwen3-0.6B Q4_K_M 与 Qwen3-VL-2B-Instruct + mmproj，验证了：
  同时加载/卸载、本地聊天回复、相册图片分析、真实相机拍照后的确认页与图片分析、
  以及图片分析结果使用「本地视觉」标签。测试图片识别出了颜色、形状和
  “BIGFISH 2026” 文字。

后续真机验证：

- 2026-12-16 在 Sony XQ-AT72（Android 12）上确认，手动放入校验正确的
  Qwen3-0.6B Q4_K_M 后可以加载并正常回复，说明 Android 上的 GGUF 加载、
  `LlamaNative` 推理与聊天模板链路可用。
- DownloadManager 能发起并完成下载，但此前真机测试发现“下载完成判定”会在预分配
  文件时提前判为已下载，该问题已修复；**修复后的完整下载流程（包括 1.12 GB 以上
  模型、失败恢复、弱网/后台下载）仍建议按下面步骤复测**。
- 仍需补充验收：不同内存设备上的生成速度与内存占用、下载中断后的清理与恢复、
  多个模型同时切换时的加载稳定性。
- 复测步骤：
  1. 安装 APK，打开聊天页，确认本地模式卡片和「下载模型」入口。
  2. 下载 Qwen3-0.6B Q4_K_M（0.4 GB），确认下载通知和应用内状态变为「已下载」。
  3. 回到聊天页，点「加载模型」，在聊天框发一句问候；观察状态变为「已加载」。
  4. 断网后再发一条，确认走本地模式；再用 `adb logcat -s BigFatFishLocal` 查看
     `start download`、`model loaded`、`generate start/done` 日志。
  5. 如果模型加载失败，记录日志中的 `BigFatFishLocal` 错误并反馈；这类问题通
     常与 ABI、内存或模型文件完整性有关。

### 许可

- llama.cpp：MIT，`android/app/src/main/assets/licenses/llama.cpp.LICENSE.txt`
- llama.cpp b12602 的 llama-server / libllama / libggml / libmtmd Android 运行库：MIT，
  许可文件同上；来源 `https://github.com/ggml-org/llama.cpp/releases/tag/b12602`
- llama-kotlin-android：MIT，`android/app/src/main/assets/licenses/llama-kotlin-android.LICENSE.txt`
- 下载的模型来自 Hugging Face 上各自的仓库；模型权重不随应用分发，许可条件以
  模型卡为准。
- 参见 `android/app/src/main/assets/THIRD_PARTY_NOTICES.txt`。

## 离线语音引擎与 MeloTTS / Piper 验证

### 结论

**可以把 MeloTTS 合并进安卓安装包，并与 Piper 在同一个应用内切换。**

实现方式不是把 PC 端的 Python/PyTorch MeloTTS 服务塞进 APK，而是：

1. 使用 sherpa-onnx Android AAR（`sherpa-onnx-static-link-onnxruntime-1.12.20.aar`）
   提供 `OfflineTts` 的 VITS 推理 Java API（构建实际使用 `android/libs/sherpa-onnx-classes.jar`
   与 `android/libs/jni/`；未参与编译的 AAR 源包已归档到 Cache）；
2. 将 MeloTTS 的 `model.int8.onnx`、`lexicon.txt`、`tokens.txt`、`dict/`、FST 规则文件
   以及 Piper 的 `zh_CN-huayan-medium.onnx`、`tokens.txt`、`espeak-ng-data/` 作为
   APK asset 打包；
3. 首次使用某个引擎时把对应资源解包到应用私有目录，再调用
   `OfflineTts(null, config)` 走文件模式推理（file 模式可避开 AssetManager 路径差异）；
4. Android 设置页的语音引擎下拉框只在 `Piper 语音` 与 `MeloTTS` 间切换；切换时释放
   上一个模型。系统 TTS 实现与选项已移除。

### 模型与大小

| 引擎 | 模型/资源 | 解压后体积（约） |
|---|---|---:|
| MeloTTS | `model.int8.onnx` 53.5 MB；`lexicon.txt` 6.8 MB；jieba 字典与 FST 规则约 10 MB | 70.9 MB |
| Piper | `zh_CN-huayan-medium.onnx` 63.2 MB；`tokens.txt`、`espeak-ng-data` 等 | 65.2 MB |

Android assets 中的 TTS 资源总计约 **191.7 MiB**（第30轮英文模型 quantize 后；Piper、中文MeloTTS、英文int8 MeloTTS）。APK 最终体积还取决于资源压缩和所包含的 ABI；第30轮起本案只包含 arm64-v8a 一组 sherpa-onnx 原生库。

### 桌面侧验证（模型/配置）

最初做模型/配置验证时没有可用的 Android 模拟器，于是使用 Windows 上的
`sherpa-onnx` Python 包（**1.12.26**，与 AAR 1.12.20 最接近的可用版本）对同一套模型
配置做推理验证。MeloTTS 和 Piper 均实际载入并生成了非静音音频：

| 引擎 | 输出采样数 | 采样率 | RMS | 输出 |
|---|---:|---:|---:|---|
| MeloTTS | 约 13.7 万 | 44,100 Hz | ≈ 0.026 | 非静音 |
| Piper | 约 7.6 万 | 22,050 Hz | ≈ 0.096 | 非静音 |

测试文本：

> 你好，我是大肥鱼。很高兴陪在你身边。

双引擎切换逻辑和 Android 端 WebView 页面流程已经在浏览器环境中测试；APK 也已编译
并签名。后续已经补齐 Android 真机上的实际发声、预加载和解包验证（见下文及
`TEST_REPORT_DEVICE.md`）；验证时可使用 `adb logcat -s BigFatFishTTS` 查看引擎加载、
生成采样数和播放记录。

### 需要注意

- Android AAR 的 JNI 原生库来自 `sherpa-onnx-static-link-onnxruntime-1.12.20.aar`，
  与 Python 1.12.26 推理包不是同一构建产物；模型格式与配置一致，但最终仍以真机结果
  为准。
- 手机首次使用 Piper/MeloTTS 会复制约 70 MB 模型到应用私有目录，因此第一次试听可能
  需要数秒。APK 本身也包含模型，卸载应用会一并清理解包目录。
- MeloTTS 提供 `ZH_FEMALE` 中文女声和 `EN_FEMALE` 英文女声；第30轮起英文女声随包权重为官方 vits-melo-tts-en 的动态 int8 量化版（53.5MB，原FP32 170.6MB），与中文权重分开按需加载。量化模型经 sherpa-onnx Python 1.12.26 实际合成验证；v2.0.5已安装到Sony，但本轮只做界面/导航/常驻复核，未对英文量化音色做专项听感验收。
- Piper 音色的 `MODEL_CARD` 标注数据集许可 Unknown；这一音色与 PC 端已有分发保持
  一致，许可信息见 `android/app/src/main/assets/tts/piper/MODEL_CARD` 和 `android/app/src/main/assets/THIRD_PARTY_NOTICES.txt`。

### 预加载与按句流式播放（2026-12-17，第 18 轮）

实现位置：`android/app/src/main/java/com/bigfatfish/mobile/TtsManager.java`、
`WebBridge.java`、`android/app/src/main/web/bf-bridge.js`、`bf-runtime.js`。

- **预加载**：新增 `TtsManager.prepare(engine, callback)` 与 WebView 桥接
  `ttsPrepare` / `BFNative.prepareTts`。第 18 轮曾在开启语音的页面启动、进入聊天页或
  语音页、打开语音开关以及切换引擎时调用；第 19 轮起改为每次页面/应用启动都预加载
  上次选定的引擎（即使语音开关关闭也加载，见下一节）。原生只在当前选中的引擎上保留
  一个 `OfflineTts`，加载新引擎前释放旧引擎。加载事件为 `loading` / `ready` / `error`。
- **按句流式合成**：`TtsManager` 从整段 `generate(text, 0, speed)` 改为
  `generateWithCallback(text, 0, speed, callback)`。回调收到第一批 float 采样后立即
  复制并转为 16-bit 短整型，放入队列；独立播放线程使用 `AudioTrack.MODE_STREAM`
  在第一批采样到达时启动播放，`playing` 事件随第一次真正开始播放发出。`done` 在
  播放头达到已写入帧数后发出（暂停期间不会提前完成）。
- **停止与切换**：每次播报持有一个取消标记和独立的音频队列；新的播报或 `stop()`
  会把旧请求标记为取消并释放其 `AudioTrack`，回调随后返回 `0` 停止旧文本的后续
  句子合成。暂停/恢复对首批音频到达前及播放中的请求都生效。
- **语音页新设计**：运行时适配了设计源的 `#previewEngine`、`#previewVoice`、
  `#previewButton`（「试听」）、`#engineProgress` 与 `.is-loading` 状态；切换引擎
  显示加载进度并禁用引擎下拉与试听，原生真正就绪后才恢复。
- **验证**：第 18 轮源码随最终 APK 编译成功；浏览器新增专项覆盖预加载触发、加载期间
  禁用试听、真实就绪后才解除禁用、切换同一引擎不重载等。第 18 轮用户选择不连接真机
  安装，因此新增原生流式音频路径未在当轮手机上复测；此前第 17 轮的真机 Piper/MeloTTS
  播放记录对应旧版整段合成实现。

### 跨重启保留所选引擎与启动预加载（2026-12-17，第 19 轮）

- **选择持久化**：语音页 `engine` 选择改变时立即 `saveState(true)`，选中的 `state.voice.engine`
  随 `bf_state_v1` 写入；无需先点试听或重新打开语音开关。重新打开应用时 `loadState`
  还原上次选择，并填入语音页的引擎与音色预览。
- **启动即预加载**：`preloadTtsOnBoot()` 不再检查 `state.voice.enabled` 或页面白名单；
  每次冷启动加载任意页面都会调用 `BFNative.prepareTts(state.voice.engine)`。语音开启时
  回复可立即报读；语音关闭时也先加载，满足“重新打开程序同时加载语音模型”的要求。
- **真机证据（Sony XQ-AT72 / Android 12）**：设备保存的 `voice.engine` 为 `melotts`；
  debug 和最终 release 强制停止后冷启动，未打开语音页、未点试听，logcat 均出现
  `prepare melotts` → `load engine melotts from …/files/tts/melotts` → `engine ready melotts`；
  见 `../Cache/BigFatFish_Android_v2.0-cache/device-test-evidence/round19-tts-cold-start-logcat.txt`。设备语音页实拍显示
  `MeloTTS`、`中文·女声（ZH_FEMALE）`、`试听` 和新版加载进度元素。
- **自动化**：`test-round18-tts.mjs` 更新为 **14/14**，新增冷启动（语音关闭）仍预加载上次
  引擎、重新打开语音页仍显示先前 MeloTTS 选择两项检查；`test-round19-slider.mjs`
  **7/7**，其中真机 `r19-device-voice.mjs` **6/6**（语音页新版设计、语音页点击/横向拖动仍生效、
  m-memory 滑杆触区纵向滑动只滚动不改值）。
- **验证边界**：第 19 轮确认了原生预加载日志、就绪事件和界面状态，但没有重新做扬声器
  试听音质、首句合成延迟或流式回调听感测试；这些沿用第 18 轮的浏览器与原生编译验证。

### 第 21 轮压缩资源复验（2026-12-17）

- `android_package.py --recompress-only` 在首次 zipalign 后对 APK 内的 Piper `zh_CN-huayan-medium.onnx` 以 deflate level 9 重压：63,201,423 → 58,417,259 字节（解压后仍为 63,201,423 字节）。
- Sony XQ-AT72 真机删除 `files/tts/piper` 缓存后重新解包并加载成功：logcat `prepare piper` → `assets ready: piper` → `load engine piper` → `prepare ready piper`，模型文件大小校验一致。MeloTTS/Piper 双引擎及其资源未移除。
- 真机记录见 `TEST_REPORT_DEVICE.md` 第 21 轮与 `../Cache/BigFatFish_Android_v2.0-cache/device-test-evidence/round21-device-piper-tts.log`。

## 导航记忆（第31轮新增，第32轮二次优化）

手机端切换底部TAB或进入下级页面时WebView会重新创建文档。`android/app/src/main/web/bf-ui-memory.js` 由 `build_android_assets.py` 注入全部22个发布页（16个运行时管理页 + 6款独立游戏），它记录滚动位置、滑块和开关的可见值，但与业务状态 `bf_state_v1` 分离。

- **两种生命周期**：滚动存WebView `sessionStorage['bf:ui_navigation_scroll_v1']`，只属于当前应用/WebView会话；用户主动从最近任务关闭、系统停止或进程回收后重新打开，新会话滚动表为空，宠物/聊天/设置3个TAB都从顶部开始。滑块/开关的可见值镜像存 `localStorage['bf:ui_navigation_v1']`，跨重启保留；它们不是权威值，页面显示由业务持久化状态直接水合，旧DOM快照不会覆盖规范化/迁移/重置。首次加载会从旧localStorage记录移除遗留`scrolls`字段。
- **记录结构**：localStorage按页面文件名+查询串保存 `{ranges,switches,toggles,ts}`——range按aria-label记value，button.switch按aria-label记aria-pressed，input.sw-ctl按id记checked；sessionStorage同样按页保存 `{scrolls,ts}`，`scrolls`含`window`/`main.screen`/`#petScroll`的`[scrollTop,scrollLeft,maxTop]`。各最多保留80页。页面初始化、input/change/click与`pagehide/beforeunload`更新当前页记录。
- **滚动范围/恢复**：TAB页中宠物用内部`#petScroll`，聊天/设置等用`main.screen`；进入语音/记忆等子页并返回后，父页与子页分别恢复各自上次位置；滚回顶部时记录0覆盖旧值。记录时位于底部且内容随后变高（聊天记录增加）则贴合当前底部，保持最新消息可见；中间位置按原像素恢复并限幅。运行时在页面初始化后、发布`data-bf-ready`前调用`BFUiMemory.init()`，独立游戏在`DOMContentLoaded`自动初始化；同步应用后在rAF两帧及40/120/280/520ms复测，用户wheel/touchstart/pointerdown/keydown会立即取消剩余恢复，不抢操作；`pageshow(persisted)`亦复测滚动。
- **重开验证**：`test-round32-lifecycle-memory.mjs`在同会话将设置滚到80、宠物#petScroll滚到300、聊天滚到260并切换多个滑块/开关，TAB往返均恢复；关闭旧WebView页面后在同一浏览器存储上下文开新页面（保留localStorage业务数据、新sessionStorage）模拟重开：三TAB均回顶，而宠物缩放120%、自动动作关、聊天online/link开关、设置免打扰/表情包状态全部保留；新会话内再滚动宠物仍可TAB往返。真实Sony升级后同会话滚动恢复、`am force-stop`冷启动后三TAB回顶且95%缩放等保留已截图验证。旧`round16/20/28`预水合、长聊天、低值迁移回归保持通过。


## 当前限制与未完成项

- 本地模式可同时加载文案模型与视觉主模型/mmproj；聊天使用文案模型，拍照、图片和带图片的文件分析使用视觉模型。第30轮起整包只提供 arm64-v8a 原生库，需要用户已下载视觉主模型和对应 mmproj；x86_64/x86模拟器和32位设备不能安装或运行本版。
- PC 关联模式和离线模式仍只支持文字型文件分析，不能理解图片。在线视觉请求会把压缩后的
  图片发送到用户配置的在线接口；本地视觉在手机本机推理，不上传图片。
- 文件分析规则与 PC 对齐：一次只选1个附件；图片入口上限 300MB、一般文档/PDF 100MB；提取总量 16000 字；PDF 前8页、DOCX 1200 段、XLSX 前2张表×前80行、PPTX 前15张；支持 txt / md / csv / json / 代码等文本、DOCX、XLSX、PPTX、文本型 PDF，以及旧版 .doc / .xls / .ppt（Android 无 Office COM，用本地 OLE 二进制文本回收作尽力提取，复杂表格/版式不等同 PC 的 Office 保真）。扫描版 PDF 仍未提供 OCR；文档内嵌图片不单独提取。通过文件选择器选中的图片交视觉模型。
- 聊天语音识别使用内置的流式 Zipformer small CTC 中文轻量模型（int8，约 26 MB），只针对中文优化，英文、方言和嘈杂环境下的准确度有限；中间结果可能随说话修正，识别准确度低于 PC 端更大的 FunASR 模型。首次进入聊天页需要解包并加载约 26 MB 模型。录音不上传。
- 没有从系统文件选择器导入任意 GGUF 的入口；当前从应用内下载页获取模型。
- MeloTTS 英文女声已使用 int8 动态量化模型以缩减 APK（音质/音色听感未在新真机试听，旧FP32包仍留Cache可回滚）；CosyVoice2 仍只属于 PC，未纳入范围。
- 主动搭话按 PC 规则判定（DND、安静时段、聊天忙等阻塞），并取消页面隐藏守卫；但 Android 后台 WebView/进程仍可能被系统冻结或回收，长期后台计时不能保证等同 PC 常驻进程。
- 记忆提取仍是本地规则式，不是模型抽取；第27轮已补 PC 的结构化事实/value/importance/emotion/新值覆盖旧值和“学习聊天”“关时回忆”两个独立开关（未做手动记忆列表管理界面）。
- 提醒使用 AlarmManager；Android 12+ 声明并在需要时请求精确闹钟权限，未授权或系统不允许时自动回退为非精确触发，不同厂商省电策略仍可能延迟提醒。
- 二维码扫描首选页面内的原生相机实时预览 + ZXing 解码；如果原生实时预览能力不可用，浏览器预览环境才会回退到系统 `prompt` 输入/扫码。第 20 轮未将实物二维码放在镜头前做「识别成功」的实物测试（详见第 20 轮测试报告）。
- 视觉模型主要下载文件约 1.9 GB / 3.7 GB；同时加载文案和视觉模型需要较多内存，低配设备建议使用 Qwen3-0.6B Q4_K_M + Qwen3-VL-2B。本地视觉推理速度取决于手机 CPU，首次加载和每张图片分析可能需要数十秒到数分钟。

### Android 本地推理与下载的验证边界

- 本地模式、模型下载、模式优先级、自动加载和回退逻辑已经在桌面 Chromium 中做过
  模拟桥接自动化测试；本地 GGUF 加载与对话、桌面悬浮宠物和聊天附件流程也已经在
  Sony XQ-AT72（Android 12）真机上验证。图片分析在真机上既验证了在线 mock 流程，
  也使用 Qwen3-VL-2B + mmproj 完成了本地真实图片、相册图片和拍照图片分析。
- APK 中已确认包含 `LocalModelManager`、`LlamaNative`、arm64-v8a 的
  `libllama-android.so`、`libc++_shared.so`、arm64-v8a 的 llama.cpp b12602
  llama-server / libllama / libggml / libmtmd 运行库，以及 `local_models.json`、
  PDFBox-Android、Bouncy Castle、`LocalVoiceInput` 和
  `asr/streaming-zipformer-small-ctc-zh/model.int8.onnx`。模型清单 URL 做过 HTTP 解析与文件大小核对。
- Piper 与 MeloTTS 的旧版整段合成曾在 Android 真机播放成功；Zipformer 流式中文语音输入也已在真机上
  用麦克风音频回灌复测（中间结果和最终结果均进入输入框）。第 18 轮新增的
  `generateWithCallback` 流式播放已完成 Java 编译、APK 内置检查与浏览器回归；第 19 轮
  真机 logcat 已确认选中的 MeloTTS 引擎在冷启动时预加载并就绪，但第 19 轮没有重复做扬声器
  听感与首句延迟复测。详见 [TEST_REPORT_DEVICE.md](TEST_REPORT_DEVICE.md)。

### 关联模式需要当前 PC 源码

仓库中的 PC 源码已经补齐 `POST /api/link/chat` 转发接口，并做过配对、鉴权、聊天测试；
但 `E:\Program\PetProgram\BigFatFish_v2.0` 里的旧 PC 可执行文件没有重建。要让关联模式
实际由电脑模型回复，请用当前 PC 源码重建 PC 端（当前 v2.0.1），或等后续 PC 构建更新。
旧 PC 可执行文件仍可配对和心跳；聊天请求失败时 Android 会回落到本地模式或离线陪伴。

## 更新与构建

源码全部在 `E:\Program\PetProgram\BigFatFish_Android_v2.0`；构建说明见
[android/README.md](android/README.md)。

```powershell
cd "E:\Program\PetProgram\BigFatFish_Android_v2.0"
powershell -NoProfile -ExecutionPolicy Bypass -File tools\build_android.ps1
```

- 脚本默认 `OutputDir` 就是本目录根；成功后自动更新
  `BigFatFish_Android_v2.0.4.apk` 和 `build-info.txt`。
- 每次完整打包会调用 `tools/build_chat_stickers.py`，重新扫描
  `..\BigFatFish_v2.0\SysAtlas\表情图\其他` 并生成 Android 表情包资源；该目录新增表情图后
  不需要手工维护清单。只处理「其他」目录，其他分类不会进入 APK。
- 构建需要 JDK 17、Android SDK Platform 34/Build-Tools 34.0.0、Python 3（含 Pillow）；
  这些工具链不复制在本目录内，可用 `ANDROID_JDK`、`ANDROID_SDK_ROOT`、`BF_PYTHON`
  指定。
- 修复问题不要自动递增版本号；用户确认后再运行
  `tools/android_version.py bump-patch --confirm`。
- 版本更新后会在 `E:\Program\PetProgram\版本记录` 确保生成
  `An发布说明-v<versionName>.txt`；成功打包时也会检查并补齐该文件，已有说明内容不会覆盖。
  PC 端说明位于同一目录，文件名为 `PC发布说明-v<PC版本号>.txt`。
- 后续 Android 更新必须继续使用 `android/keystore/` 中的同一发布密钥，否则手机会
  拒绝覆盖安装；密码保存在 `android/keystore/keystore.properties`，请妥善保管。
- 主程序许可为 MIT（见 `LICENSE`）；第三方组件与模型的许可汇总见
  `android/app/src/main/assets/THIRD_PARTY_NOTICES.txt`。
