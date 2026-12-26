# BigFatFish Android v2.1.4 真机测试报告

## 2026-12-26 第40轮：Sony XQ-AT72 真机 v2.1.4 模型真实下载、完成通知与文案唯一性实测

- **最终包**：v2.1.4/2010004，339,690,712字节，SHA-256 `D4CD4C83A1F5BED80476135B803A217726616B75E590AC6F28AB8C0BBE41B746`，builtAt2026-12-26T20:24:01.9999411+08:00；选吃喝21/节日22/表演23/玩耍28=94范围+14默认=108动作。冷装前设备已有3个模型（Qwen2.5-1.5B Q4、Qwen3-VL-2B主+mmproj），无Qwen3-0.6B；WiFi已连接、storage可用184G、Android12/XQ-AT72。`adb install -r`最终保留用户数据。首个只改visibility候选hash044…的下载成功但通知未post，被淘汰归档；最终D4CD…重装复测通过。
- **文案实拍**：adb允许页面白名单不含m-model-download，真实从m-chat UI滚到本地模式点“下载模型”，最终截图`round40-sony-model-download-fixed.png`顶部段落在真机只显示一次。也实拍m-chat说明段正常；未修改用户任何历史消息。 
- **最终包真实下载**：实际触摸勾选Qwen3-0.6B Q4_K_M并点“开始下载”。截图`round40-sony-final-download-running.png`真实进度0%（无失败）；系统logcat`DownloadManager(6355): [65] Starting 20:25:11.654`，`[65] Finished with status SUCCESS 20:25:36.803`（约25.15s）。实际`ls -l /sdcard/Android/data/com.bigfatfish.mobile/files/Download/models/Qwen3-0.6B-Q4_K_M.gguf` → **396,705,472字节**，catalog一致。最终UI实拍`round40-sony-final-download-success.png`绿色勾/「已下载」。全logcat无Invalid value for visibility、无FATAL/AndroidRuntime。先前候选包也出现DownloadManager SUCCESS和文件完整；其接收器失败促成最终exported/权限修复，不是最终包失败。
- **完成通知及重启**：`BigFatFishDownload(13195): posted completion notice for download 65`20:25:36.841，随后真实通知栏截图`round40-sony-completion-notification-shade.png`显示「大肥鱼 · Qwen3-0.6B Q4_K_M」「下载完成。」彩色下载图标；dumpsys最终title/body各1、appInfo com.bigfatfish.mobile、channel bf_model_downloads、非ongoing。真实重启后dump标题/正文均0，因重启未启动app进程、无boot重发，确认无旧式完成通知复活。未把尝试滑动后的dump拿来谎称手动清除成功；该通知是普通DEFAULT不是ongoing service。
- **数据披露**：设备最终保留本轮通过真实下载验收的Qwen3-0.6B Q4_K_M 396,705,472字节文件（起始无此文件），未恢复成未下载；这是验收新增用户设备数据，如实告知。先前候选测试生成的同文件由应用UI删除后最终重新下载，最终只有一份。未自动增删其他模型、未清用户聊天/相册。测试结束清理sdcard临时截图/XML，回Home熄屏，停止ADB/Chrome/测试服务。此前r39两张相册副本属于既有真机验证记录，本轮未再写相册。

## 2026-12-26 第39轮：Sony XQ-AT72 真机 v2.1.3 保存相册双路径实测

- **最终被测包**：Android v2.1.3 / versionCode2010003，APK **310,464,198字节**，SHA-256 `B19BDE18AE73561C8BEE9ACB9764CA87415E5B923CFCE4E94057B9786DBA10DD`，builtAt `2026-12-26T01:22:14.1004943+08:00`；用户选节日22/表演23/玩耍28=73范围+14默认=87动作，root仅最终包。2026-12-26 01:22:56 `adb install -r`覆盖安装v2.1.2成功，versionName2.1.3/versionCode2010003/minSdk29/targetSdk34；冷启COLD421ms/pid11392，保留用户聊天、设置、模型。`round39-sony-start.png`宠物页正常，继续保留默认哈欠动作；启动/关键操作log无FATAL EXCEPTION/AndroidRuntime崩溃。
- **授权已开启直接保存**：打开真实m-chat-room，用户之前PC生成的表情739,160字节PNG仍在；真实adb触摸长按850ms，`round39-sony-generated-menu.png`显示「复制文字、复读这条回复、保存相册、删除这条消息（红色）」。点保存相册无需弹窗，`round39-sony-saved-toast.png`实拍「已保存到相册」；`round39-sony-gallery-logcat.txt`：`BigFatFishGallery(11392): saved 大肥鱼表情_20261226_012328_701.png bytes=739160`。MediaStore实际记录 `_display_name=…701.png, relative_path=Pictures/BigFatFish/, mime_type=image/png, _size=739160`，与原PC PNG大小一致，消息未删除。
- **未授权→系统授权→自动续存**：临时`pm revoke … READ_EXTERNAL_STORAGE`后原进程按Android机制退出，唤醒冷启新pid11878，权限granted=false；重开真实聊天长按同一消息，点保存相册，`round39-sony-gallery-permission-prompt.png`实拍Sony系统权限窗，文案“允许当前应用访问您设备上的照片、媒体内容和文件吗？大肥鱼需要使用存储设备权限，您是否同意？”按钮允许/拒绝；`round39-sony-permission-ui.xml`保存bounds。实际点「允许」后不重按保存，`round39-sony-gallery-permission-logcat.txt`记录新进程保存`大肥鱼表情_20261226_012515_621.png bytes=739160`；MediaStore新增第二条同路径同大小PNG，`dumpsys package`确认READ_EXTERNAL_STORAGE重新 granted=true。说明权限确认自动继续原保存任务有效。未另点拒绝；源码拒绝提示/失败清理由静态与JVM校验。
- **通知修复验证边界**：最终APK已含DownloadCompleteReceiver/新渠道/无持久系统完成行/旧行安全清理，编译与解包核验通过；真机没有制造大模型重复下载/重启，不能把静态结果写成真机通知复现已实测。本轮真机主要完成相册功能的直接授权和弹窗确认两条路径。
- **数据/环境披露**：测试向系统相册Pictures/BigFatFish新增两张真实生成表情副本（739,160字节×2，时间戳012328_701、012515_621），未删除；未发送新的聊天消息，未清空数据，未移除旧聊天或表情。测试结束保持最终v2.1.3安装、相册权限恢复granted并回Home熄屏、清理设备/sdcard临时截图、停止ADB与测试浏览器/静态服。图片解析复读清理是运行时代码/样例验证，不以修改用户真实历史消息来演示。

## 2026-12-20 第38轮：Sony XQ-AT72 真机 v2.1.2 “哈欠连天”默认动作实拍

- **最终被测包**：Android v2.1.2 / versionCode2010002，APK **339,686,616字节**，SHA-256 `F3D4550F95F14835DF58644C51149A4D5542113334F61B166A6A7C91DF470EBF`，builtAt `2026-12-20T13:03:47.0014492+08:00`。用户从完整7类选择吃喝/节日/表演/玩耍94范围+14默认=108动作；旧v2.1.1归档Cache不在root混放。
- **安装**：2026-12-20 13:06:21在Sony XQ-AT72上`adb install -r`覆盖成功，`dumpsys package com.bigfatfish.mobile`确认versionName2.1.2/versionCode2010002/minSdk29/targetSdk34/lastUpdateTime2026-12-20 13:06:21；保留既有数据/设置/已下载模型，未清应用数据。强制停止旧版后以`am start -W ... --es open_page m-pet.html`冷启动 **COLD451ms**，新pid23649。`round38-sony-package.txt`、`round38-sony-permission.txt`、`round38-sony-logcat.txt`保存证据；全程无FATAL EXCEPTION/AndroidRuntime崩溃/SIGSEGV/native模型错误。
- **真机视觉证据**：安装后进入宠物页，`round38-sony-initial.png`显示真实宠物舞台和原有饥饿94/心情99、本地陪伴、原有皮肤；等待自动动作进入空档时实拍 `round38-sony-yawn.png` 为闭眼、张嘴/垂手的大哈欠姿态，约0.9秒后`round38-sony-yawn-later.png`为困倦半睁眼的连续帧；人物整体高度/底座与普通动作一致、没有被拉伸成640原始宽度或小图样；随后正常回Home并熄屏。该最终包运行期间未发测试聊天消息、未改人设记忆或模型下载；包内manifest与DEX由最终APK解包核实blink=哈欠连天、动画227×272/120帧、hold218×267，无需用UI自动化注入假状态。
- **硬件/节奏说明**：真机直接实拍的是WebView宠物页的视觉哈欠及恢复正常待命；原生浮窗/PC状态机共享同一规范manifest/缩放公式，长动画冷却逻辑由源码静态回归/官方编译（原生）与真实PC ActionFrames时钟序列验证（`round38-pc-cadence-check.txt`），不把浏览器或PC时钟结果写成在真机浮窗单独实测。验收后设备已Home熄屏、ADB停止，静态服/Chrome清理后无测试监听。

## 2026-12-20 第37轮：Sony XQ-AT72 真机 v2.1.1 模型加载稳定性与文案复测

- **被测最终包**：Android v2.1.1（versionCode 2010001），APK **338,859,224字节**，SHA-256 `11832974DC1C466C3904AE2609E24CA55CCB1B94CFB5770D1ACE71E0D38DF765`，builtAt `2026-12-20T12:11:57.2962873+08:00`。本轮用户从完整7类重新多选「吃喝21/节日22/表演23/玩耍28」=94范围+14基础=108动作，不含原地/余额/其他；最终产物不同于上版2.1.0三范围87动作，旧包已归档至Cache而非在root混放。
- **安装与数据保留**：2026-12-20 12:12:52 `adb -s QV710J6E5F install -r`覆盖成功，保留既有数据与已下载模型（Qwen2.5-1.5B-Instruct Q4_K_M 1.12GB，3072上下文；界面初始为已选择未加载、本地模式开）。force-stop后 `am start -W` **COLD TotalTime366ms**，pid19847；`dumpsys package com.bigfatfish.mobile`确认versionName2.1.1/versionCode2010001/minSdk29/targetSdk34/lastUpdateTime2026-12-20 12:12:52。`round37-sony-package.txt`保存包信息；`round37-sony-permission.txt`仍`SYSTEM_ALERT_WINDOW: default`未改。升级截图`round37-sony-start.png`保留用户原模型与设置。
- **模型加载后闪退复测（真实最终包）**：清logcat，在确认界面显示“已选择模型，点「加载模型」开始”的状态点击加载按钮。随后每2秒采样共8次，**pid始终19847，无重启、无新崩溃、无native tombstone**；系统日志在`12-20 12:13:09.934 D/BigFatFishLocal(19847): model loaded text-02 version=0.1.7 (llama.cpp) context=3072`确认原生模型真正加载成功。实拍`round37-sony-after-load.png`显示绿色“已加载 · 文案 Qwen2.5-1.5B-Instruct Q4_K_M”，`round37-sony-local-load-logcat.txt`为清后完整日志。此前一次加载/卸载操作仅用于确认菜单选择与正常恢复，不产生聊天消息；自动化快速点“加载模型→卸载模型”未在加载窗口内命中卸载入口，不作为延迟卸载路径真机证据，该竞态由源码审计、编译与静态回归覆盖。设备日志旧历史仅见v2.0.5通知超时异常与正常用户/adb退出，未能取得曾发生一次闪退的原堆栈，本报告不编造原因或实际触发内存不足分支；已修复的内存准入、延迟释放、同步标记恢复与正常加载真实成功分别列证。
- **重复说明实拍**：v2.1.1升级后滚动到本地模型卡片，真实Sony截图`round37-sony-model-guidance.png`显示按钮上方仅一段说明：“下拉只列已下载的模型：文案模型只列文案类，视觉主模型和 mmproj 只列视觉类并成对选择。安卓端本地聊天使用文案模型；拍照、图片和图文分析使用视觉主模型与 mmproj。”，加粗“已下载”、三个模型下拉、加载/卸载/下载按钮和8px间距均正常，不再出现旧截图的2–4遍重复。浏览器对照截图`round37-model-guidance-390.png`与真实设备一致（夹具里的模型名/大小不同，以设备实拍为准）。
- **关于页更新**：最终APK内嵌m-about来自12-20最新设计，旧包多出的第四段过时“移动开发/简化版/后续考虑关联”已移除，三段作者故事、收束语、版本v2.1.1/开发者保留；实际浏览器390×844、360×740与APK解包验证见TEST_REPORT第37轮，浏览器对同一最终资产的真实渲染截图`round37-about-refreshed-390.png`；并在最终Sony v2.1.1真机通过应用支持的open_page意图实际打开关于页拍摄`round37-sony-about.png`（12:19，同一pid19847）：三段故事完整同屏，旧第四段不再出现，14px灰蓝正文/首行缩进/居中收束语与版本v2.1.1/开发者署名清晰；随后恢复m-chat页、Home熄屏。本轮未改PC，未发送新测试聊天消息，未删除用户数据。
- **验收后恢复**：通过界面正常卸载模型并重新选择原Qwen模型而不加载，最终`round37-sony-restored-ui.png`显示“已选择模型，点「加载模型」开始”，回到测试前已选未载状态；Home并熄屏，保留app进程以维持原piper预热，清理设备/sdcard临时截图，保存最终package/权限证据；测试用静态服、Chrome/adb在收尾时停止。

## 2026-12-19 第36轮：Sony XQ-AT72 真机验证 v2.1.0 会话级报读队列（并修复真实AudioTrack差异）

- **真机暴露并修复的问题**：首个候选v2.1.0（built23:19，hash `4E5F73A0…`）于23:20:11安装，真机自动报读触发新队列日志 `queue begin piper`→`queue generate engine=piper rate=22050`→`queue text piece chars=4`→`queue piece generated totalSamples=19200`后报 `queued audio playback failed / IllegalStateException: 无法播放语音 at TtsManager.writePcm→playQueuedSession`。根因是Sony的AudioTrack尚未play时 `write` 返回0（驱动拒绝预写），旧新循环把0当致命错误。候选只用于此真机发现，**不是最终交付**。
- **修复后硬件验证包/后续正式重选范围**：播放线程先按约200ms目标尝试写，若尚未play的首次write返回0则立即对**同一轨**调用play并继续写该片，不报错或重建轨；已play后的短暂0/暂停时也仅短等重试，负错误码才致命。JVM桩同步改为未play时write=0，实际TtsManager源码14项重新全过。修复后用于真机验证的四范围临时包为 **338,859,224字节，SHA-256 `9C737F418AC1EF325AEAD5DF47AD428C4B41B0BAF530931795F01BC8C5AC4D4D`，builtAt2026-12-19T23:23:04+08:00**。随后按用户本次重新选择的动作范围正式重建为309,632,710字节/hash11572B87…，见本节末尾最终确认。
- **硬件验证包安装**：23:23:39 `adb install -r`覆盖安装Sony成功；dumpsys versionName2.1.0/versionCode2010000，force-stop后COLD启动TotalTime440ms，pid22257。`round36-sony-package.txt`为当时硬件验证二进制安装证据；最终三范围重建后因Sony断开未再安装；`SYSTEM_ALERT_WINDOW: default`未改（round36-sony-permission.txt）。验收后回Home并熄屏、清/sdcard临时图并停止ADB。
- **最终真机报读成功证据**：在v2.1.0真机聊天发送ASCII测试问候，自动本地Piper报读。`round36-sony-local-queue-fixed-logcat.txt`记录23:24:01.533 `D/BigFatFishTTS(22257): queue begin piper`、23:24:01.534 `queue generate engine=piper rate=22050`、23:24:01.535 `queue text piece chars=13 totalChars=13`、23:24:01.867 `queue piece generated totalSamples=40936`、23:24:01.957 `playing queued engine=piper sampleRate=22050`；继续采集至播放时长(40936/22050≈1.856s)以后无 `queued audio playback failed`/`无法播放语音`/FATAL。截图`round36-sony-local-queue-fixed.png`中宠物新回复下方可见“播放中”指示。证明修复后的最终原生队列在真实AudioTrack上从生成进入播放，不因未play预写0失败。`round36-sony-local-queue-playing`对应前一失败候选，仅用于定位，不列成功证据。
- **手机本地多句队列与PC流验证边界**：真实手机离线回复仅一句，硬件实测证明会话生命周期/play正常；多片预取重叠、单轨持续写、暂停恢复/取消、NDJSON多片PC流与abort/POST cancel由真实TtsManager JVM14项及浏览器10项协议级测试验证。真机不需要/没有重新制造多片长回复以免更多写入用户聊天。并行PC会话此时已发布v2.1.0并曾live返回 `services.tts.streaming.supported=true, path=/api/link/tts/stream, cancelPath=/api/link/tts/cancel, transport=http-chunked`，但当时真实Cosy/Melo引擎available=false且PC进程随后未保持运行，故本轮没有完成真机→真实PC PCM流的端到端；手机消费端用符合该已提交协议的Node chunked服务器验证，不把mock当真实PC合成。
- **用户数据/测试记录披露**：为验证真实Piper自动报读，本轮测试在真机现有聊天发送了 `hello`（23:20，前一候选）和 `hello again`（23:23，最终版）两条ASCII消息，各有离线回复并保留在聊天历史，未删除或改写其它用户消息/人设/设置。期间真实用户还自行在22:37–22:41使用关联生图并评价；其真实PC生成的 `2026-12-19-其他-01.png` 已由Android构建器按自动同步规则作为第10张表情图编入最终v2.1.0（9张静态WebP合计小于2MB，另有1动画），这不是伪造素材。设备最终交由用户状态，回Home熄屏。 


- **本次动作分类最终确认（优先于上文旧授权）**：按用户新规则每次必须重新选择。第一次提示只列旧四类被指出；用户要求“显示全部的动作分类”，随后完整7类中本次选择 **节日22、表演23、玩耍28**，总87动作。官方重建最终APK **309,632,710字节，SHA-256 `11572B87115E5CEEF833C948CBE1F6657527D837E4C8C863933345E6BABF62FE`，builtAt2026-12-19T23:33:00.5638387+08:00**。此前同轮硬件验证二进制为修复AudioTrack后的四范围临时包9C737F41…/338,859,224字节；最终包沿同一修复源码与资源，仅按本次选择筛动作，因此不能声称最终三范围包已安装。重建后尝试覆盖安装时 `adb devices`已无Sony（USB断开/设备被取走），最终包未实装；先前设备上的9C…包已由用户不再连接，未清除其数据。最终包以官方签名/对齐/清单/hash/动作范围审核为交付依据。

## 2026-12-19 第 35 轮：Sony XQ-AT72 v2.0.8 × PC v2.0.10 真实本地服务/语音重连验收

- **最终安装**：`BigFatFish_Android_v2.0.8.apk`（338,777,208字节，SHA-256 `56085C24E57B244B729E0619AB0F378067D8C0A56752E325CB6B1E99AC5B3508`，108动作同前）2026-12-19 22:30:12覆盖安装Sony成功，`dumpsys package` versionName2.0.8/versionCode2000008，force-stop后COLD启动TotalTime395ms、pid17304，原聊天/设置/关联保留。`round35-sony-package.txt`、`round35-sony-after-upgrade.png`（关联·陪伴中）。
- **实际PC v2.0.10/真实用户服务**：本轮升级PC主目录到官方构建 v2.0.10（exe SHA-256 `346a8f1d…`），重启并恢复加载文案Qwen2.5-7B+独立视觉Qwen3-VL-2B+mmproj，同时没有关闭用户已启动的FunASR(50122)与CosyVoice2(50121)进程。live `/api/link/info`（round35-live-pc-capabilities.json）返回pc.version2.0.10、protocol2、vision available/ready=true/dedicated_vision_server、asr.available=true、CosyVoice2 available=true、MeloTTS=false、ComfyUI=false；手机设置实拍`round35-sony-voice-live.png`显示“语音输入：自动选择”和可用行，`round35-sony-engine-live.png`实见下拉本地Piper/MeloTTS与唯一PC引擎“CosyVoice2 (PC端)”，`round35-sony-asr-options.png`实见自动选择/本机语音识别/FunASR（PC端）。
- **真实CosyVoice2 PC合成与手机播放**：在真机选“CosyVoice2 (PC端)”（`round35-sony-cosy-selected.png`），点试听，随后截图`round35-sony-cosy-preview.png`；Android logcat（round35-sony-cosy-logcat.txt）在22:30:57记录本应用AudioTrack started、`D/BigFatFishTTS(17304): playing streaming engine=pc_stream sampleRate=24000`，不是手机内置TTS。确认真实PC CosyVoice2→链接HTTP→移动原生PCM播放成功，无错误弹窗。现已恢复原设置Piper/自动（round35-sony-voice-restored2.png）。
- **真实语音输入重连（问题1）**：①显式选“FunASR（PC端）”（round35-sony-asr-pc-selected.png），回聊天点麦克风，`round35-sony-mic-pc-first.png`显示蓝色录音按钮及系统绿色麦克风指示，logcat有com.bigfatfish.mobile ACTIVITY_RECORDING配置，1.3秒未见“语音输入正忙”。②点同一麦克风关闭；进设置改“本机语音识别”并触发录音态，再改回FunASR（PC端），回聊天重新点击；`round35-sony-mic-pc-after-local.png`再次显示蓝色录音+绿色系统麦克风指示，1.5秒无忙碌错误，`round35-sony-mic-return-logcat.txt`再次记录本应用AudioRecordingClient创建。JVM源码harness另验证首次→取消→立即PC重开→本地往返→再次PC，新会话产出PCM且旧会话无busy/回调，8项全过。说明：真机的本机模式画面显示监听按钮但未另行确认本地模型采集出文字，交替的native防竞态以源码harness为准。
- **真实PC FunASR端到端旁证**：测试PC FunASR期间环境语音被真实识别成“晚上好大肥鱼”，并在22:32于现有聊天中加入一轮用户文字及大肥鱼经关联PC的真实回复（见round35-sony-current.png/round35-sony-nav1.png）。这是实际FunASR采集/识别→手机→PC既有LLM→手机显示的真链路证据；该测试轮保留在聊天历史未删除，除此之外未编辑/清理用户历史。未进一步对真实PC视觉或ComfyUI发起生成（PC当时ComfyUI未运行见live caps，Comfy=false），避免再写入用户聊天。自然语言图画/表情包/重复文案/布局由新增11项＋旧14项浏览器生产资源与PC假客户端/协议mock验证。
- **权限/收尾**：`SYSTEM_ALERT_WINDOW: default`未改（round35-sony-permission.txt）；已停止麦克风、恢复Piper/自动原设置，回到宠物页Home并熄屏、清/sdcard临时截图并停止ADB。真实服务进程FunASR/CosyVoice未被本轮停止，PC v2.0.10主程序及其文案/视觉双模型保持运行。


## 2026-12-19 第 34 轮：Sony XQ-AT72 安装 v2.0.7，与更新后的 PC v2.0.9 实时关联验收

- **最终安装**：`BigFatFish_Android_v2.0.7.apk`（**338,777,208字节**，SHA-256 `7A23D84375FA4741269FE8B37A8AE78898101B9201C931F8B390F52A45B7A876`，108动作范围同前）于2026-12-19 21:44:31经`adb install -r`覆盖升级Sony XQ-AT72成功；`dumpsys package`确认versionName2.0.7/versionCode2000007，冷启动pid12487，旧配置/聊天/宠物状态保留。`round34-sony-package.txt`为包证据。
- **真机画面**：`round34-sony-after-upgrade.png`显示冷启后宠物页正常、置顶关、宠物状态角标“关联·陪伴中”（而非本地），说明保留的配对在新版里工作；`round34-sony-chat-link-live.png`进入聊天设置实拍：关联模式开关开，电脑卡片显示 **ZeU / NVIDIA GeForce RTX 4080 SUPER / 96 GB / 同一 WiFi / 已连接 / 29 ms延迟 / 电脑推理**。这是对端真实PC v2.0.9（已重启新exe、link HTTP51500监听）与手机v2.0.7新心跳/capabilities路径完成的实时LAN连接；手机状态持久化了新版PC返回的硬件信息。
- **PC v2.0.9真实运行/视觉能力**：官方构建安装到PC主目录并重启后，live `GET http://127.0.0.1:51500/api/link/info`返回 `protocol=2`, `pc.version=2.0.9`，在旧本地模型恢复（启动参数 `--load-model` 加载Qwen2.5-7B文案）后两个llama-server进程分别为文案与独立Qwen3-VL-2B视觉服务（含mmproj）。`round34-live-pc-capabilities.json`报告 `vision={available:true, ready:true, engine:"local", source:"dedicated_vision_server", models:[role vision: Qwen3-VL-2B-Instruct-Q4_K_M, role mmproj: mmproj-Qwen3-VL-2B-Instruct-F16]}`；这直接覆盖问题3的“真实加载了视觉两模型却被误判不可用”来源。手机新API通过同一capabilities读取；浏览器关联视觉集成测试已验证原图传PC→PC视觉回复→手机宠物消息显示，真机未做相册选图到PC模型的实际对话（避免额外生成/改动用户聊天记录）。
- **PC本地服务实测边界**：升级重启后的此刻FunASR/CosyVoice2/MeloTTS/ComfyUI没有运行（端口/进程核对），live capabilities对四项均诚实返回available=false，手机不会显示/误用未开启服务。本轮没有为了验收擅自启动耗时的真实TTS/ASR/ComfyUI服务；TTS PCM播放、FunASR优先输入、ComfyUI生成、服务上下线过滤均通过真实Android生产Web资源+mock PC协议及PC端合成/转写假客户端验证。手机真机连接到新版PC及双视觉能力上报为真实证据，不能把mocked服务路由声称为真实服务合成结果。
- **权限/收尾**：未改Sony悬浮权限，仍`SYSTEM_ALERT_WINDOW: default`（round34-sony-permission.txt）；没有修改用户聊天数据/清除应用数据。验收后返回宠物页再回Home并熄屏，清除/sdcard临时截图并停止ADB。PC v2.0.9继续运行并保持文案/视觉模型已加载，主目录源码commit/tag/Release及绿色版证据见PC发布说明-v2.0.9.txt与GitHub最新Release。


## 2026-12-19 第 33 轮：Sony XQ-AT72 安装 v2.0.6，六款新设计游戏逐一实拍验收

- **最终安装与数据保留**：用户选择构建后安装验收；第二轮查看完整7类后选定「表演23+吃喝21+玩耍28+节日22」=94范围动作+14基础=**108动作**。最终 `BigFatFish_Android_v2.0.6.apk`（**338,769,016字节 / 323.08MiB**，SHA-256 `EA39C459B03A28ABB1C5AB0633E80D943535C99EA93DE512D0470412E0A8D3A8`）于2026-12-19 20:15:20经 `adb install -r` 成功覆盖升级Sony XQ-AT72（Android12，设备序列QV710J6E5F），未卸载未清数据。`dumpsys package`确认versionName2.0.6/versionCode2000006/minSdk29/targetSdk34，lastUpdateTime2026-12-19 20:15:20；升级后主进程pid3567，`round33-sony-after-upgrade.png`显示宠物页正常、饥饿94/心情99等旧状态保留、置顶关、240px舞台与新稿气泡避让仍正常，动作资源已含本轮四范围108动作（APK清单复核）。**`round33-sony-package.txt`为最终安装证据。**
- **真机六页截图**：在最终包上按宠物页「互动」网格逐一点击打开对应页面，以真实Sony屏幕`screencap`抓取到Cache（均1096×2560实机原图），逐张核对如下：
  - `round33-sony-dice.png` 掷骰子：新稿标题/说明，顶部「用户 0 : 0 大肥鱼」双色大字，三局两胜提示，两枚问号骰面/中央空白/「掷骰子吧！」及底部主按钮/灰色再来一局全部对齐显示，无旧字号/无旧标签错位。
  - `round33-sony-rps.png` 猜拳：新稿顶部双色比分行与「3局2胜·选一个手势吧」，两枚蓝/红问号手势占位、出拳吧提示和石头/剪刀/布三按钮、底部说明/再来一局正常显示。
  - `round33-sony-ttt.png` 井字棋：顶部「用户 0 : 0 大肥鱼」、下方三行规则「3 局 2 胜」「每颗正常子只能活 3 步，注意闪烁提示。」「X 是用户，O 是大肥鱼。」完整可读无截断；常规局不出现「第 1 局」不占空间；空棋盘9格、底部「新的1局，用户先下 (X)」主提示与说明两行完整，主副间距符合新稿，底栏正常。真实WebView呈现验证新稿规则/提示修订生效。
  - `round33-sony-mines.png` 扫雷：实际状态文案「雷 7 / 旗 0，已开 0 / 42」20px级深青色，副提示、7×7蓝色棋盘、下方「扫雷开始！」「7×7 棋盘，共 7 颗雷。」、footer/再来一局全显示，无旧中点分隔符或溢出。
  - `round33-sony-sudoku.png` 数独：顶部「错误 0 · 用时 00:01」深青大字、三档难度按钮（普通选中蓝框）、完整9×9网格、1–9按键盘、底部初始主提示「新的一局，点击空格开始填数字。」深色大字、灰色说明、再来一局全部在屏；初始主提示不再旧灰色。
  - `round33-sony-number.png` 猜数字：「1—100」「已猜 0 / 5 次」层级、提示语、禁用的浅灰「再来一局」、输入框与数字键盘/清空/删除/蓝色猜一猜均在屏，底部按键区域完整。Sony屏幕比360×740更修长，初始与结束态滚动布局由Chromium两档专项数值验证；真机未刻意猜满5次改变用户统计。
- **真机验证边界**：本轮真机聚焦升级安装与六页新设计实际呈现，逐页初始截图全部成功；游戏完整交互/终局/重开由桌面Chromium当前生产WebView运行时的60套件1538项检查覆盖（RPS103、Dice110、TTT149、games-core116等）。Sony最终包截图未出现旧设计；未进行长时间新玩法压力或低端其他机型测试，新HUAWEI仍无线。
- **收尾状态**：查看完六页后点返回回到宠物页正常显示气泡，再按Home并熄屏；未开启置顶，`SYSTEM_ALERT_WINDOW: default`（round33-sony-permission.txt，与升级前一致），未改系统权限/未清除用户数据；清理设备/sdcard/r33-*临时截图并停止ADB server。Sony保留v2.0.6最终包、原数据与当前合法动作范围。


## 2026-12-19 第 32 轮：Sony XQ-AT72 实际安装 v2.0.5 并完成六项复核

- **确认与最终安装**：用户确认动作范围「节日、表演、吃喝」（80动作）并选择构建后安装当前Sony。最终APK `BigFatFish_Android_v2.0.5.apk`（295,976,032字节，SHA-256 `78523A81AB949AE50BDC0E1F98F1F02FBA8E0DBB926DDEE09C1552F1DE5AFBCC`）于2026-12-19 17:50:33经`adb install -r`覆盖安装成功，`dumpsys package`确认versionName2.0.5/versionCode2000005、lastUpdateTime2026-12-19 17:50:33；未卸载、未清数据。保留的旧数据包括宠物缩放95%、气泡显示开、设置网络开/免打扰关/聊天表情包关、local模式开等。**主目录交付的是上述最终哈希；过程中抓到后台提升问题的多个中间构建只在Cache/round32-bug-repro-build留档，不在主目录。**
- **1）滚动/控件记忆与主动关闭重开**：升级v2.0.5后首先实拍`round32-sony-cold-pet-top-240.png`：无气泡静止宠物舞台明显较上轮缩短，顶部完整。等待启动问候后`round32-sony-pet-bubble.png`显示气泡留在标题下方、舞台内且未遮住宠物。随后在同一次运行中：宠物页上滑到「样式」区域（`round32-sony-pet-scrolled-before-stop.png`，显示缩放95%、显示气泡文案开、气泡文字大小100%等）；点聊天TAB，初始顶部`round32-sony-chat-before-scroll.png`；聊天上滑至关联模式等位置`round32-sony-chat-scrolled-before-stop.png`（可见关联模式关、本地模式开）；点设置TAB，`round32-sony-settings-before-scroll.png`和上滑后`round32-sony-settings-scrolled-before-stop.png`（网络开/免打扰关/表情包关），标题旁v2.0.5；再点宠物TAB，`round32-sony-pet-restored-before-stop.png`仍回到「样式」区域、缩放95%/气泡设置原样，说明同会话记忆保留。之后执行`adb shell am force-stop com.bigfatfish.mobile`（用户主动结束程序后台场景），重新冷启动：`round32-sony-reopen-pet-top.png`宠物回到页面最顶（标题/舞台/状态/互动/样式开头均在首屏）；点聊天`round32-sony-reopen-chat-top.png`顶部显示「聊天/对话与模型」，与该次关闭前的聊天顶部截图文件哈希一致（358,710字节，视觉与开关状态相同）；点设置`round32-sony-reopen-settings-top.png`回到顶部并显示v2.0.5、网络开/免打扰关/表情包关不变。重开后再进宠物上滑`round32-sony-reopen-pet-style-check.png`显示缩放仍为95%、滑块位置/显示气泡文案开/气泡文字100%保持跨重启。浏览器15项补充覆盖了120%缩放、聊天online/link开、设置开关变更后重启仍保留以及新会话再往返恢复。
- **2）宠物区域240px与气泡**：Sony实拍`round32-sony-cold-pet-top-240.png`（无气泡启动早段）可见舞台比v2.0.4紧凑；`round32-sony-pet-bubble.png`有默认问候气泡，气泡完整在标题下方/舞台顶部内且宠物完整可见。高倍率/最长文本/200%气泡的更严格数值由同最终内嵌资源在Chromium390×844/360×740的82项量测验证。真机画面无法从release WebView读DOM数值，因此精确高度以Chromium computedStyle/rect和APK资源校验为准。
- **3）关于页新文案**：在设置页点击「关于」，`round32-sony-about-top.png`实拍显示标题「大肥鱼·蓝发鲸鱼娘」、4段作者自述原样、结尾新句「一只住在手机里的陪聊宠物。本地模型驱动，离线也能说话，数据留在本机。」居中排版、下方版本v2.0.5·移动端与开发者炒麵南瓜粥(bilibili)，旧长句已消失，未溢出。真实截图整页均可读。
- **4）置顶常驻真机验收**：
  - **测试权限**：Sony原`cmd appops get com.bigfatfish.mobile SYSTEM_ALERT_WINDOW`为default未授权；测试时用`cmd appops set ... allow`临时授予（等同用户在系统设置允许显示在其他应用上层），最终已恢复default并核对`round32-sony-permission-restored.txt`；不恢复会改变用户权限。
  - **最终构建成功路径**：启动后`round32-sony-final-build-pin-active.png`显示页面置顶开、提示“宠物已在桌面悬浮”、悬浮宠物及气泡覆盖在本App上；`dumpsys`确认PetOverlayService `isForeground=true foregroundId=4101` pid26581。按Home后`round32-sony-home-pinned-final.png`显示桌面/图标上仍有悬浮宠物。按APP_SWITCH实际打开Sony最近任务`round32-sony-recents-final-build.png`可见大肥鱼卡片与悬浮宠物；用真实上滑手势把卡片划走。等待11秒后（系统时钟17:52:44）：`pidof`仍为26581，`dumpsys activity recents`已无BigFatFish任务，`logcat`无FATAL/ForegroundServiceDidNotStart/后台提升拒绝；`round32-sony-after-recents-remove-final.png`显示Home上悬浮宠物仍完整显示，期间没再点App或通知。`dumpsys activity services`最终存活记录见`round32-sony-service-after-task-remove-final.txt`（process26581、startRequested=true、lastStartId=1、foregroundId4101；离开前台后OEM dump的isForeground字段显示false但进程实际存活且悬浮窗一直可见）。这验证了“开启置顶后常驻显示，不因任务从最近任务移除/后台进程被回收而消失”的核心路径。
  - **首版真机抓到的真实缺陷及修复**：中间构建b492…首次测置顶时，划掉最近任务约5秒后宠物消失/进程死亡；`round32-sony-logcat-full.txt`证实AndroidRuntime `ForegroundServiceDidNotStartInTimeException`：onTaskRemoved看门狗对仍存活的同进程Service再发startForegroundService，已运行服务进入onStartCommand却未再次startForeground。① 把startForeground提取`promoteToForeground()`在onCreate和**每次onStartCommand最先调用**，再按wanted/权限决定；中间构建仍有问题：`round32-sony-logcat-after-fix.txt`显示MY_PACKAGE_REPLACED时BootReceiver后台起服务被Sony `Service.startForeground() not allowed due to bg restriction`拒绝，因此**移除更新广播自启**（更新/重装后仍可在打开App时恢复）；② 中间构建提示看门狗在同进程再次start仍被后台限制，故最终`BootReceiver.restoreOverlayIfWanted`增加`if (PetOverlayService.isRunning()) return;`，看门狗只对真正新进程才尝试startForegroundService。最终交付hash78523…构建按上面路径清logcat重测>11秒通过（源码/原生与首轮一致；此前仅游戏字体/标签外部冲突，已恢复并重建、重装）。重装/系统强杀后的纯后台冷启动及开机自启仍受Sony/OEM策略限制，未做真机重启验证；静态`BootReceiver`路径在编译APK中并已测试源码守卫。 
  - **关闭置顶**：最终测试后重新打开App，`round32-sony-pin-on-return.png`显示仍为置顶开/宠物悬浮，点右上开关关闭；约数秒退出动作结束后`round32-sony-service-after-unpin.txt`中不再有活跃PetOverlayService（仅WebView辅助进程记录）；`round32-sony-home-after-unpin.png`Home截图无任何悬浮宠物，说明用户关闭置顶确实收回而非常驻粘住。随后把设备开回普通宠物页`round32-sony-final-unpinned-pet.png`（置顶关、缩放95%、宠物正常），清掉/sdcard/r32临时截图，设备熄屏。appops已恢复default拒绝。
- **最终哈希复测与游戏保留**：最终hash78523…于17:50:33安装后，除上述六项外还实拍`round32-sony-shipped-final.png`（宠物页顶部，240px、置顶关）及`round32-sony-shipped-dice-header.png`（骰子顶部仍为「用户 0 : 0 大肥鱼」24px大字；骰子上方无重复玩家标签），确认第31轮排版未被并发实验破坏。最终包置顶复测pid26581、服务记录c76efaa在移除最近任务后仍存活>11秒且无报错；关闭置顶后等待更久确认活跃PetOverlayService已移除，最终Home截图`round32-sony-shipped-final-unpinned.png`无悬浮宠物，权限已恢复default，设备已熄屏。
- **5）缩放下限50%**：真机原有95%保存值升级后保持；数值边界50/150与旧值归一由更新后的round28 26项和round32布局82项在最终嵌入资源上验证；原生PetOverlayService源码snapPercent同步50，APK javac/d8通过。真机未重新拖动到50%（避免额外改用户设置），最终95%状态留存。
- **6）关联默认关**：真实升级后的旧状态（上一版默认linktrue且未配对）在`round32-sony-chat-scrolled-before-stop.png`显示「关联模式」关，证明normalize迁移生效；重启后`round32-sony-reopen-chat-top.png`模式开关状态不变，本地模式仍开。全新安装/已配对保留/用户再次开启保存见浏览器15项测试。 
- **证据与限制**：最终有效截图/日志为Cache根`round32-sony-*`（归档时标为final）。中间失败日志仅用于复现记录，不是交付APK行为。Sony为release不可调试，无法读WebView DOM/存储；精确数值由最终APK内相同资源在桌面Chromium量测。未对英文TTS听感/其他机型作新验证；新HUAWEI仍未连接未修改。



## 2026-12-19 第 31 轮：Sony XQ-AT72 实际安装 v2.0.4 并复核

- **授权与安装**：用户选择「构建后安装到当前连接的 Sony」，动作范围选择「节日、吃喝、表演、玩耍」（4类共108动作）。最终APK `BigFatFish_Android_v2.0.4.apk`（338,764,920字节，SHA-256 `562E8863ABE4B11BD23F1B9B7DDE0E636D68CEF99E295552646B56F7CF67A4C1`）于2026-12-19 16:35通过`adb -s QV710J6E5F install -r`覆盖安装，输出`Performing Streamed Install / Success`（`Cache/round31-sony-install.log`）。`dumpsys package`确认versionCode2000004/versionName2.0.4、lastUpdateTime2026-12-19 16:35:16；未卸载、未清除应用数据。旧Sony从v2.0.1直接升级至最终v2.0.4。`Cache/round31-sony-package.txt`保存包信息。
- **安装后首屏**：唤醒并启动MainActivity，截图`round31-sony-after-install.png`显示原宠物数据与界面保留（用户原宠物缩放显示80%、原动作范围勾选「节日」仍在）；运行的是v2.0.4。实际真机操作只使用`adb shell input tap/swipe/keyevent/screencap`，未启用历史调试包或改包。
- **骰子真机**：在宠物页顶部点击「掷骰子」进入，截图`round31-sony-dice-initial.png`可见顶部比分为大号「用户 0 : 0 大肥鱼」，提示为统一后的小号「3 局 2 胜，比谁点数大。」，骰面上方不再有用户/大肥鱼两组标签，两颗问号骰子整体位于提示与「掷骰子吧！」中间。点击蓝色「掷骰子」按钮后截图`round31-sony-dice-rolled.png`：实际显示用户掷出2、大肥鱼掷出6、比分0:1、结果「大肥鱼获胜！」，两颗彩点骰子（蓝2点、红6点）仍在提示与结果之间居中，无重复玩家标签、无溢出/错位。该局为实际随机结果；退出后未保存比赛。
- **猜拳真机**：返回宠物页点击「猜拳」，截图`round31-sony-rps-initial.png`可见比分行与骰子同为大号、提示行缩为与骰子相同的13px小号，图标上方无用户/大肥鱼重复标题，两枚问号垂直居中。实际点击「石头」后截图`round31-sony-rps-result.png`：用户出石头（蓝拳）、大肥鱼出布（红掌），比分0:1、大肥鱼获胜，两枚手势图标同行同高并整体居中在提示与结果之间；界面无错位。Android端实际图标尺寸由视口决定，视觉位置与Chromium量测一致。
- **扫雷真机**：从宠物页点「扫雷」截图`round31-sony-mines-initial.png`（7×7蓝色棋盘）。在首格实际长按约850ms，截图`round31-sony-mines-flagged.png`显示青底红旗正常居中、状态「旗1」。随后实际点击相邻安全格展开9格（`round31-sony-mines-afterclick.png`），继续逐格翻牌直到踩中红雷并失败，截图`round31-sony-mines-revealed.png`状态「已开33/42」：首个误插旗格变浅红底红旗，exploded雷为浅红底红边红SVG，其余未插旗雷为浅底黑/深色SVG雷；它们各自在格内水平+垂直居中，没有偏左/偏上。对真机截图做像素包围盒核对（`round31-sony-*`）：红旗偏差0/0.5、错误旗0.5/0.5、踩中红雷0.5/0.5、多颗揭晓黑雷最大0.5设备像素，所有类型均≤半个物理像素。游戏结束后退出未改旗子或默认数据。
- **导航记忆真机（滚动）**：宠物页顶初始截图`round31-sony-after-install.png`。在可滚动内容区上滑后截图`round31-sony-pet-scrolled.png`，页面停在下方「样式」区域，可见缩放80%、显示气泡文案开、气泡驻留时间30秒等滑块/开关位置。实际点击底部「聊天」TAB（截图`round31-sony-chat-aftertab.png`，进入聊天/模型页），再点底部「宠物」TAB返回；等待加载后截图`round31-sony-pet-restored.png`显示仍回到下方「样式」同一位置（缩放80%、原滑块位置和显示气泡文案开均保持），而不是回到顶部。之后实际在宠物页上滑回上方，截图`round31-sony-pet-top-again/round31-sony-final-pet.png`证明回顶有效；最终返回并停在宠物页顶部，熄屏。未手工修改偏好设置、语音/模型数据或清除localStorage/SharedPreferences；页面滚动只更新导航快照，游戏临时状态不改变用户设置。收尾时宠物页显示饥饿94、心情99为应用实际运行数据。
- **边界**：Sony为release构建、WebView未开放调试socket，真机没有读取computedStyle/DOM数值；精确字号/中心偏差以桌面Chromium的33项布局断言为准，真机结论为实际安装+实际触摸/长按后的截图目视与像素复核。最终v2.0.4在Sony上保留；新HUAWEI仍未连接未修改（仍为第25轮debug-3）。本轮未专项验收英文int8 TTS听感、未改PC。设备上的临时截图已清走，证据保存在PC `Cache/…-cache/device-test-evidence/round31-*`。




## 2026-12-18 第 30 轮：只读实机复核与交付边界

- 最终v2.0.3（SHA-256 `B1EE8A2A…`，309,534,238字节，arm64-v8a only）按用户所选择只交付构建，未安装到新HUAWEI或Sony；新手机仍为第25轮debug-3，数据未动。v2.0.3的英文int8实际音色听感、arm64-only安装、新的开关恢复代码均未真机验证。
- 使用仍连接ADB的旧Sony XQ-AT72（系统侧已装v2.0.1 release，版本名2.0.1/2000001，非本轮构建）做只读现象复核：通过`adb shell input tap`在设置页切换「宠物免打扰」关→开后底部宠物TAB→设置TAB，截图显示仍为开；切换「聊天表情包」开→关后TAB往返显示仍关（后复测快速切换方向亦一致）；关闭「连接网络」后TAB往返截图显示仍关且其余两项未被误改。未复现用户描述的持续错误状态。测试期间临时改动的三项设置均已恢复原值（网络开、免打扰关、聊天表情包关），最终截图`round30-sony-settings-restored.png`；未清除/重置应用数据，也未安装APK。
- 因该release不可调试，不能通过WebView devtools读取DOM/存储；Sony截图仅作外观佐证。修复的功能回归来自Chromium：最新持久化存储为唯一真值、恢复首帧同步且禁用过渡、当前设置页三开关与动态提醒/人设自修复（见TEST_REPORT.md第30轮与`round30-switch-resume-report.json`）。


## 2026-12-18 第 29 轮：按用户选择仅交付构建，未安装/未做新真机测试

- v2.0.2最终release（SHA-256 `F3A218B0…`，461,946,868字节）已打包校验。用户确认“只交付构建，不安装（与前两轮一致）”，未向新HUAWEI或旧Sony安装，新手机仍是第25轮debug-3且数据未动。
- 本轮是记忆多选按钮的纯CSS/布局样式统一；桌面Chromium以390px移动视口比对了m-memory与m-pet的计算样式并留存截图，未做本轮Android真机观感验证。APK方面完成了版本2.0.2/2000002、v3签名、动作包与内置资源检查。


## 2026-12-18 第 28 轮：按用户选择仅交付构建，未安装/未做新真机测试

- v2.0.1最终release（SHA-256 `039493D4…`，461,946,868字节）已打包校验。用户本轮在确认范围时选择“只交付构建，不安装（与上轮一致）”，所以没有向新HUAWEI或旧Sony安装，也没有新真机结果。
- 新手机仍是第25轮debug-3验证包；此前数据保持。Android侧本轮改动只做了JDK javac/D8/签名构建与DEX标记检查，不能声称已在手机看到归一后动画或验证Android WebView clip-path/TTS等等本轮的观感。
- 替代证据：桌面Chromium 390px移动视口以真实资产量测（30–150各档、10种状态、宽启动裁切、当前动作实时缩放），150个WebP全帧alpha审计；详见TEST_REPORT.md第28轮和Cache归档。


## 2026-12-18 第 27 轮：未做新真机安装/验证（设备未连接，用户选择先交付构建）

- 本轮功能改动已通过桌面 Chromium 全量回归与 Android Java 编译/D8/签名；最终 APK（SHA-256 `722424F3…`，461,934,580 字节）已构建。
- 用户最初选择「覆盖安装最终 release 到新手机，保留数据」。随后 HDC `list targets -v` 为空；ADB 仅列出旧的 Sony XQ-AT72（`QV710J6E5F`），不是新 HUAWEI；尝试重启 HDC/ADB server 后仍没有新手机可用。因此没有向任何设备安装，也没有本轮真机功能、TTS英文听感、流式时延、旧Office文档解析或大文件上限的真机结果。
- 再次询问后用户选择「先交付构建，暂不安装」。新手机仍是第 25 轮 debug-3 验证包，保留此前下载的 Qwen3-0.6B 等数据；本轮最终 release 未写入手机。
- 可确认的替代验证：Python sherpa-onnx 1.12.26 使用随包 `assets/tts/melo_en/model.onnx` 成功合成两句英语（44.1kHz / 5 female speakers / 137728与70656采样 / RMS非静音，详见 TEST_REPORT.md 第27轮）；浏览器以真实本地 SSE 服务验证 online 流式、早TTS、history延后提交；local token流用 stub bridge 验证。


## 2026-12-17 第 26 轮：下载模型页长文案换行修复（仅交付，不安装）

- 本轮用户提供的新手机截图显示「模型保存在：/storage/emulated/0/Android/data/com.bigfatfish.mobile/...」超出屏幕右边并被截断。用户明确选择**只交付构建，不安装**，故本轮没有对 HUAWEI 手机做新的安装/真机操作；新手机仍为第 25 轮验证用的 debug-3 包（含下载状态诊断后缀）。
- 已在 Chrome 以 390px 手机视口复现：`.dl-sub` 内容宽 350px 时 scrollWidth 591px，路径在 `com.bigfatfish.moc…` 处被父级 `.screen { overflow-x:hidden }` 裁切；随后按移动端设计稿给 `.dl-sub` 加 `overflow-wrap:anywhere; word-break:break-word`，把「模型保存在：」设为 `white-space:nowrap` 的 `.dl-path-label`，并在运行时把目录的每个 `/` 后插入 `<wbr>` 换行点（模型目录先经 `escapeHtml`）。
- 浏览器专项 `test-round26-model-download-wrap.mjs` **4/4**：320/360/390/412/430/440/480/509px 全部 `scrollWidth==clientWidth`、右缘留 16px 安全边距、标签单行；超长无空格路径仍能兜底换行。最终构建对应的全量浏览器回归为 41 脚本/1060 项、0 失败（详见 `TEST_REPORT.md` 第 26 轮及 `round26-model-download-wrap-fixed-390.png`）。该 CSS/DOM 改动在 Android WebView 与 Chrome 同属 Chromium 排版，未涉及原生层；按用户选择本轮不把最终包安装到手机。


## 2026-12-17 第 25 轮：HUAWEI Mate 80 RS（HarmonyOS 7 + 卓易通）本地模型下载修复

- **新设备与连接**：`HUAWEI Mate 80 RS | ULTIMATE DESIGN`，型号 `SGU-AL10`，**HarmonyOS 7.0.0.130(SP6C14E130R3P3) / API 26**，HDC serial `5YZ0226128000990`。该机不原生运行 Android APK，用户是在 **卓易通 `com.droi.tong`** 的兼容容器里直接装 APK 打开（UI 包名显示 `com.bigfatfish.mobile`）。使用 HarmonyOS SDK 的 HDC 3.2.0d：`uitest screenCap`（存入 /data/local/tmp→`hdc file recv`）、`uitest dumpLayout` 读真实屏幕文本、`uitest uiInput` 点真实屏幕坐标。连接准备：HDC 的 Windows 端缺少 `.harmony` 主机密钥目录，补建 + 生成密钥并在手机点允许后显示 `Connected localhost`；这是电脑端连接问题，不是 App 缺陷。
- **复现（初始 release / debug-2）**：进入「下载模型」可见文案 4 个、视觉 2 个，均未下载。勾选 `Qwen3-0.6B Q4_K_M`，点「开始下载」：0.4s「下载中 0%／取消」/按钮「已加入下载队列（1个）」；3s 左右 -> 红色「下载失败」及「下载失败（错误码 429）」（截图 `round25-huawei-download-429-at-0.png`、`round25-huawei-download-failed-429.png`）。debug-2 的原始状态可见 `status=2 bytes=0 total=-1`，之后 `status=4 bytes=245760 total=396705472 reason=1`（PAUSED 等待重试），最后 `status=16 reason=429`；对应「一直 0%／没有反应」。
- **根因**：模型清单 8 个 URL 原指向 hf-mirror，下载时 302 跳到 Hugging Face Xet CDN。该出口被 Xet 限流：PC curl 的最终 317 字节响应明确写「…you hit the quota of 100000 resolvers requests per 5 minutes period…」，设备和 PC 都出现过 429；额度恢复后同 UA 的旧源又能 206，故不是 UA 或手机 ABI。是新手机当前网络下原下载源不稳定（时间窗限流），改源才是可靠修复。
- **修复与验证**：8 个 URL 全部改到 ModelScope 魔搭官方直链，本地文件名和尺寸不变；8 个 URL Range 验证均 HTTP 206、总长匹配、首4字节 GGUF（`round25-model-source-check.json`）。用卓易通「我的→文件互传→+→文件」导入 378.77MB 的 debug-3（**注意：文件互传列表有旧 290.32MB 缓存项，必须先在系统 picker 里重新选中 378.77MB 的新 APK 并完成导入，才会真的装上新构建**）；安装成功、打开 app 后走 Chat→下载模型→勾选 Qwen3-0.6B→开始下载：约 2s 为 `status=2 bytes=72474 total=396705472`，约 6–10s 内变为 `status=8 bytes=396705472 total=396705472 reason=0`、UI「已下载」（`round25-huawei-model-download-success.png`、`round25-model-download-confirm-layout.json`）。debug-3 build SHA-256 `D4976E390A6B99373408516298DBB154D8614414E30C8AFC83E8421D2668F2F1`。
- **新手机当前状态**：验证期间装的是带状态后缀（`… [status=…]`）的 debug-3 测试包；**用户本轮明确选「只交付构建，不安装」最终 release**，所以最终 release（SHA-256 `C2BF9B64FA6D21AC23777634D1924114BA6B070B3CFCD0A8FD91446A98A761F1`，290,315,830 字节）没有安装到新手机。手机数据里保留了这次成功下载的 Qwen3-0.6B（396,705,472 字节），以及安装 debug 时由用户授权的系统「继续安装」确认；最终用户可在手机上手动覆盖安装正式包。调试包中显示诊断状态的代码已在最终源中删除（`debugState` 字段/后缀均不存在）。
- **证据**：`device-test-evidence/round25-device-model-download-report.json`、`round25-model-source-check.json`、`round25-huawei-old-source-*.{png,json}`、`round25-huawei-debug2-raw-state.json`、`round25-huawei-model-selected.png`、`round25-huawei-model-download-success.png`、`round25-model-download-*.json`。


## 2026-12-17 21:48：开关再加固、一次点击输入与模型加载进度条（第 24 轮）

- **用户确认**：最终动作范围「节日、表演、玩耍」，并同意「覆盖安装最终 release，保留用户数据」。最终 APK：SHA-256 `2F11B9B0A285F5F0542F515FCFB0CC3A910D208D28A7558059D02AED496805D0`，**290,315,830 字节**，构建时间 21:48:21，version 2.0.0 / versionCode 2000000，无调试标记，87 个动作；**21:48:45** 通过 `adb install -r` 覆盖安装（不清理数据），启动正常，logcat 仍走既有 melotts：`load engine melotts` → `engine ready melotts` → `prepare ready melotts`。截图 `final-release-round24-pet.png`。
- **真机环境**：Sony XQ-AT72（Android 12），调试包 `Cache/round24-debug-2`（SHA-256 `20E8FFAF21BC232D05473070A519D16A1A4FEAD4C29FF2506F8E1F2607BAB2C8`，378,765,420 字节，全 7 范围/150 动作）；`r24-device-mobile-polish.mjs` **12/12**，无 JS 异常。测试用 CDP `Input.dispatchTouchEvent` 真实触摸，屏幕保持 awake。结束时 `stay_on_while_plugged_in=0`、ADB forward 已移除。
- **① 开关显示**：真机真实触摸设置页「聊天表情包」开关→ Pet tab → Settings tab 两轮（false→true→false，两个方向），及聊天页「本地模式」→ Pet tab → Chat tab 两轮（true→false→true），每轮点击后、跨 TAB 返回后 `aria-pressed`/`checked` 与 `BFNative.storeGet('bf_state_v1')` 四者一致；页面上把 checkbox/aria 手动写回旧值后 650ms 内也会被 `repairSwitchControlsFromState` 按 state 恢复、存储不变。**本轮常规操作下未复现用户提到的偶发值回退；补上的是上一轮守卫在“启动后 DOM 被外部/表单恢复写回”时的检测盲区。** 如需继续追偶发，请提供出现时的录屏与系统 WebView 版本。
- **② 聊天快捷分析浮层下首击输入**：真机打开 `#attachPanel`（高 290px，输入框 y≈490），第一次真实触摸 `.composer-input`：修复前 pointerdown 收起浮层导致 pointerup 命中消息列表，BODY 抢焦点；修复后首击 `active=composer-input`、panel `open=false,h=0`、focusCount=1，`dumpsys input_method` 显示 `mInputShown=true`，内层视口高度 **930→634**（输入法弹出），`Input.insertText` 写入「一次点击就能输入」成功。截图 `round24-device-chat-first-tap-focus.png`。
- **③ 模型加载进度条**：初始模型卡两条设计进度条均 `height=4px;border-radius:9999px;background=rgb(237,242,249)`，宽度为轨道 10%（文案）与 100%（mmproj）；点击 `#loadModel` 后真机状态「正在加载文案和视觉模型…」，两条 `class=is-loading`、`animation=mf-loading-bar`、`aria-busy=true`、`role=progressbar`，120ms 采样指示块确实位移（left -114.25→124.70）；真实加载 Qwen3-0.6B Q4_K_M + Qwen3-VL-2B-Instruct/mmproj 约 **4.5s** 完成，状态变「已加载 · 文案 … · 视觉 …」，动画移除并恢复 10%/100% 宽度。截图 `round24-device-model-loading-progress.png`、`round24-device-model-loaded.png`。
- **数据与边界**：测试前 `round24-current-prefs` 为基线（4 个 shared_prefs，`bf_state.xml` 8,903 bytes / SHA-256 `8d6fed05ced6ed18…`）。`r24-device-mobile-polish.mjs` 结束后 `round24-after-tests-prefs` 4 个文件逐字节与基线相同；force-stop 后再次写回基线，安装最终 release。最终 release 不可 `run-as`，安装后未再读 prefs；启动正常。本轮无新增权限，未重复相机/输入法等上一轮原生专项。


## 2026-12-17 21:08：移动端游戏体验优化（第 23 轮）

- **用户确认**：最终动作范围「节日、表演、玩耍」，并同意「覆盖安装最终 release，保留用户数据」。最终 APK：SHA-256 `B2DFD327DBD6F190E4EFADA6CC1A58D8E8A08CF13F3357F6757330F5494504DA`，**290,311,734 字节**，构建时间 21:08:24，version 2.0.0 / versionCode 2000000，无调试标记，87 个动作；**21:08:51** 通过 `adb install -r` 覆盖安装（不清理数据），启动正常，logcat 仍走既有 melotts：`load engine melotts` → `engine ready melotts` → `prepare ready melotts`；截图 `final-release-round23-pet.png`。
- **真机环境**：Sony XQ-AT72（Android 12）调试测试包 `Cache/round23-debug-1`（SHA-256 `FC81D0FDEA5F16DC53B2478DC7F5A14D1A39046B6E1941C7DA0F26DC8C00A791`，378,765,420 字节，全 7 范围/150 动作）；WebView 实际 CSS 视口 418×930、DPR 2.625。打开测试时保持屏幕 awake；结束时 `stay_on_while_plugged_in` 恢复 0、ADB forward 9224 已移除。`r23-device-game-polish.mjs` **26/26**，无 JS 异常。
- **数独真机**：无 `#clear`、数字区恰为 9 个数字键×9 列；状态行固定 30px，面板固定 138px。点空白、填对（`填对啦。`）、填错（`这个数字好像不对，再想想～`）、3 秒错误数字自动清除、选中给定格各状态高度/位置一致，错误数字清除后文案回到「已选中格子，选择数字填入。」。完整记录 `round23-device-game-polish.log` 及截图 `round23-device-sudoku-selected.png`。
- **井字棋真机**：两行分别为 `新的1局，用户先下 (X)` 与 `每颗棋子只能活3步，注意闪烁提示。`，两行中心与面板中心偏差 <0.01px；提示底至面板底边框内侧 **20.0px**。16 个盘外空位背景/边框均透明但保留约 68.9px 热区；落子后首行变 `轮到用户了。`，仍位于原第一行，字级 13px/行高18.2px/字重500/居中不变，第二行不变。截图 `round23-device-ttt-initial.png`、`round23-device-ttt-post-click.png`。
- **扫雷真机**：用 `Math.random=0` 的确定性首翻验证并读取 computed style：未点开格 `rgb(36,87,245)` 蓝底无边框/3px 圆角/13px 等宽 600/格间2px；长按旗子为 `rgb(15,143,142)` 青底 + 红色 PC 同款 SVG 旗（不再用「旗」文字）；翻开数字2为 `rgb(248,250,253)` 浅底、1px `rgb(226,232,240)` 边、数字色 `rgb(22,135,107)`；踩中雷为 `open mine boom` 浅红底红边 + PC 同款 SVG 雷；失败后未插旗雷浅底深色 SVG 雷；错误旗浅红底红 SVG 旗、正确旗青底。说明：PC 的 `--accent-deep`/`--accent-2` 未定义，PC 计算值对4/6号数字落到 `--text`，移动端取同一实际颜色；数字1–8全色板映射见代码与浏览器测试。截图 `round23-device-mines-flag.png`、`round23-device-mines-lost.png`。
- **猜拳真机**：三按钮的 DOM 与视觉均在 `#det`「我还没出手～」之后；`#det` 底→按钮顶 **16px**（与掷骰子页 `#roll` 上间距16px一致），按钮底→游戏区域底边 **31px**（与掷骰子按钮下间距31px一致）。按钮本身仍48px（掷骰子按钮50px，仅按要求对齐上下间距）。
- **数据与边界**：测试前 `round23-current-prefs` 4 个 shared_prefs 全备份（`bf_state.xml` 8,903 bytes / SHA-256 `8d6fed05ced6ed18…`，含本地模式、voice melotts 状态）。`r23-device-game-polish.mjs` 测试后 `round23-after-tests-prefs` 4 文件逐字节均与基线相同（游戏页不写用户数据）。force-stop 后再将基线4文件逐字节写回并安装最终 release。最终 release 不可 `run-as`，安装后未再读取 prefs。此轮只改游戏页面，未涉及权限/原生；无新增权限，未做新的相机/输入法专项。


## 2026-12-17 20:01：开关显示一致性修复（第 22 轮）

- **用户确认**：最终动作范围「节日、表演、玩耍」，并继续「恢复测试前的用户数据，覆盖安装最终 release」。最终 APK：SHA-256 `DB91718009F3F33F71ACEF34940625406260976292A1BD967D3D86D938027E5E`，**290,311,734 字节**，构建时间 20:01:26，version 2.0.0 / versionCode 2000000，无调试标记，87 个动作；20:01:46 通过 `adb install -r` 安装，启动日志仍加载既有 melotts 引擎（`prepare melotts` → `engine ready melotts`），截图 `final-release-round22-pet.png`。
- **复现（真机）**：Sony XQ-AT72 / Android 12，屏幕保持唤醒。进入聊天页把本地模式设为 false → 切到宠物 TAB → 再切到聊天新页把本地模式设为 true → 连续两次系统历史返回回到最初聊天页。修复前的 r21 调试包返回后 `#swLocal.checked=true` 而 `BFNative.storeGet` 中 `state.chat.modes.local=false`（等 7 秒仍不恢复）；这是 WebView 历史回退时 Chromium session form restoration 在启动脚本后覆盖 checkbox 的结果，不是设置写入失败。浏览器（BFCache 返回旧文档）也用同样场景复现。
- **修复后真机**：`r22-device-switch-restore.mjs` **7/7** 全通过。Scene A：本地模式初始 false（switch+存储一致），第二张聊天页改 true，历史返回第一张聊天页最终 `checked=true / state=true / data-bf-ready=1`；Scene B：聊天表情包初始 `aria-pressed=false / state=false`，第二张设置页改 true，返回第一张设置页后 `aria-pressed=true / state=true / ready=1`。无 JS 异常；`test-round22-switch-consistency.mjs` 已覆盖全部 14 个持久化布尔开关即时保存与 TAB 往返，及提醒行、人设启用两个动态开关（浏览器 7/7）。
- **设备与快照**：测试调试包 `Cache/round22-debug-2`，SHA-256 `AA402B73799EAA4B4A287C197D6805D4B203E2094E843B26D6389FB64BF66258`，378,765,420 字节，全 7 范围/150 动作、可调试。测试前 `Cache/round22-current-prefs` 为完整基线（`bf_state.xml` SHA-256 `b0e180c35950…`；聊天表情包 false、本地模式 true、voice melotts）。测试后仅 `settings.chatStickers: false→true` 一项差异，其余聊天/人设/提醒/记忆不变；force-stop 后 4 个 shared_prefs 逐字节写回，再覆盖安装最终 release。ADB 9224 转发已移除、屏幕常亮设置恢复 0。
- **本轮浏览器总回归**：最终 release 对应 Web 资源 37 脚本 / 1004 项检查全通过。本轮未重复上一轮全部真机相机/输入法/长按回归；上一轮真机 16/16 记录保留，本轮真机重点是开关缓存恢复。

## 2026-12-17 19:24：整体瘦身与运行响应优化（第 21 轮）

- **用户确认**：最终动作范围「节日、表演、玩耍」，并继续「恢复测试前数据、覆盖安装最终 release」。
- **最终 APK**：SHA-256 `20E4D36D84669328257CEA5610E5960A3B6EDD96B1419B4B090A7AAD079CFF3F`，**290,311,734 字节**（约 276.9 MB，比第 20 轮少 10,985,544 字节 / -3.646%），构建时间 2026-12-17 19:24:27，version 2.0.0 / versionCode 2000000，无调试标记，动作范围节日、表演、玩耍共 87 个动作；manifest 哈希 `303E74A5B663A4B224B32341E977C3C35B6F0F793A10A78BCFC4624795C5DB6B`。**测试构建** `Cache/round21-debug-1`：SHA-256 `ECF6DD9201244C522C0BC9722C229596F23D50F2819D4935BB6B443A3438A6CB`，378,765,420 字节，全 7 范围 150 动作、可调试。
- **真机专项合计 16/16**：`r21-device-piper.mjs` **3/3**、`r21-device-navigation.mjs` **2/2**、round20 回归复跑 `r20-device-scan.mjs` **3/3**、`r20-device-ime.mjs` **4/4**、`r20-device-chat-menu.mjs` **4/4**。全部在 round21 debug 包上执行，最终 release 于 **19:24:56** 覆盖安装。
- **压缩 Piper 模型实测**：先删除应用内 `files/tts/piper` 缓存，再通过 `BFNative.storeSet` 将 `voice.engine` 设为 piper 并加载语音页触发启动预加载。logcat 依次出现 `prepare piper`（19:22:31.445）→`assets ready: piper`（19:22:31.844，说明从 APK 压缩条目重新解包）→`load engine piper` →`engine ready piper`→`prepare ready piper`（19:22:33.675）；`run-as stat` 得模型恰好 63,201,423 字节，与 APK 内 raw 长度一致（APK 中压缩后 58,417,259 字节）。说明 aapt2 后重压的 ONNX 在真实 Android AssetManager 流读取下完全可用；`round21-device-piper-tts.log`、`round21-device-piper-report.json`。
- **单次触摸跳转**：真实 CDP `Input.dispatchTouchEvent` 在同一个页面逐跳点：`m-pet → m-settings → m-voice → m-settings → m-chat → m-chat-room`，每一跳只发一次 touchStart/touchEnd 即到，未补点；路径确认含轮询耗时约 200 / 200 / 223 / 223 / 219 ms。脚本 `round21-device-navigation-report.json`。
- **回归复跑**：round20 的扫码相机预览（`dumpsys media.camera` 活跃客户端 + 实拍）、手动配对表单、真实系统输入法互斥（innerHeight 930→634→930→634）、长按菜单（650ms 真实触摸显示复制/复读/删除，松手保持）均通过；清理旧 QR 截图路径与原生桥接死代码后未回归。
- **数据与最终状态**：测试前 `Cache/round21-current-prefs` 完整备份 4 个 shared_prefs（`bf_state.xml` SHA-256 `08fb1509…`，语音 engine melotts / 音量75 / 语速-1、2 人设、9 条聊天、1 条提醒）。测试后唯一状态差异为 `voice.engine: melotts → piper`（用于加载压缩 Piper 测试），其余聊天/人设/提醒/记忆/本地模型设置均一致；已 force-stop 并逐字节写回基线，再安装最终 release。最终启动 logcat 回到 `prepare melotts` / `engine ready melotts`，截图 `final-release-round21-pet.png`。ADB 9224 转发已移除、常亮设置恢复 0。
- **体积与证据**：最终 APK ZIP 内 549 条目，核心验证无失败；主目录无 `android/build`、`.android_packager.lock`、`tools/__pycache__` 或测试证据目录（已归档 `Cache/BigFatFish_Android_v2.0-cache/round21-main-cache`）；65,333,056 字节未用源文件归档到 `round21-pruned-source`。详查 `round21-size-audit.txt`、`round21-device-prefs-check.txt`、`round21-final-apk-inspection.json`、`round21-regression-summary.txt`（35 脚本 / 990 项检查）。

## 2026-12-17 18:30：扫码预览、长按菜单、主动搭话与输入法互斥（第 20 轮）

- **用户确认**：本轮手机保持连接 ADB；用户再次确认「节日、表演、玩耍」动作范围，并选择继续按此前流程恢复测试前数据、覆盖安装最终 release。
- **最终 APK**：SHA-256 `23066DED2DB33BF07EC6E5954F4032BE3BDFCEA86FEEC00AFD51279627748AD9`，301,297,278 字节（约 287.3 MB），构建时间 2026-12-17 18:30:08，version 2.0.0 / versionCode 2000000，无调试标记，87 个动作。**测试构建**：`Cache/round20-debug-1`，SHA-256 `BC861F962463E9370CEF785451D6AB20FCC976F5BE871485AD47D9FBE56C8A70`，389,746,868 字节，全 7 范围、可调试；最终 release 由 `adb install -r` 覆盖安装于 18:30:30。
- **真机自动化**：3 个专项脚本 **11/11** 通过。`r20-device-scan.mjs` **3/3**、`r20-device-ime.mjs` **4/4**、`r20-device-chat-menu.mjs` **4/4**。视口 418×930 CSS px（DPR 2.625）。
- **扫码实时预览**：打开 `m-pair-scan.html` 后 `hasQrPreview=true`、`bf-scan-preview` 生效，页脚提示恢复为「把二维码放进框内」。实拍 `round20-pair-scan-live-device.png` 中原设计渐变的扫描区显示为相机画面，扫描框/扫描线/提示仍覆盖其上；`dumpsys media.camera` 显示 `Active Camera Clients` 为 `com.bigfatfish.mobile`（PID 32452），离开页面后该客户端 DISCONNECT（`round20-device-camera-active.txt`）。未在镜头前放实物二维码做“解码成功”实测；ZXing 的识别代码与浏览器 fake 桥的返回路径已单测。
- **手动配对样式**：真机点击后直接显示设计底部弹窗，无系统 `window.prompt`；`#codeHost` 的「电脑地址」输入框 44px 高、12px 圆角、占位示例正常，六位码格和数字键盘、标题均保留。截图 `round20-pair-scan-manual-device.png`。
- **IME 互斥**：真实触摸输入框使 `window.innerHeight` 930→634（真系统输入法弹出）。点「+」后 input 失焦、原生 `hideKeyboard` 被调用，等到高度回 930 才显示解析面板（截图 `round20-device-attach-panel.png`）；再真实触摸文案输入区，面板关闭且高度再变 634（输入法重开，截图 `round20-device-ime-reopened.png`）。浏览器 CDP viewport 模拟和真机截图一致。
- **长按菜单**：真机在消息上 `Input.dispatchTouchEvent` 长按 650ms，弹出「复制文字 / 复读这条回复 / 删除这条消息」（截图 `round20-device-chat-longpress-menu.png`），松手后保持，点外关闭；无需原生右键或系统 Action Mode。完整删除/锚点滚动在浏览器测试验证。
- **浏览器侧专项（同轮）**：本地模型卸载默认文案/下拉重开 **6/6**；主动搭话概率/气泡/报读/真实模型触发 **8/8**；语音中间及最终文本进输入区、发送后进入聊天区并自动滚底 **6/6**；长按菜单、复制、复读、删除及锚点滚动 **11/11**。完整 32 脚本、969 项检查全过。
- **数据**：基线 4 个 share_prefs 与上一轮交付一致（`bf_state.xml` SHA-256 `686b1e84…`、语音引擎 melotts、音量 75、语速 -1、2 个人设、9 条聊天、1 条提醒）。设备测试后仅 `bf_state.xml` 多出运行时迁移的 proactive 默认字段（及启动时间 `lastActivity`），无实际聊天/提醒/人设记录变化；4 个文件全部从 `Cache/round20-current-prefs` 快照写回并逐字节验证，再安装最终 release。核对：`round20-device-prefs-check.txt`。
- **最终状态与清理**：9224 转发已移除，屏幕常亮恢复为 0；最终 release 于 18:30 启动，TTS 冷启动日志显示仍加载先前选定的 melotts（`final-release-round20-pet.png`）。测试 HTTP 服务与 Chrome 在交付前清理；构建缓存按上一轮约定继续归档到 `Cache/BigFatFish_Android_v2.0-cache`，主目录保持不含开发/测试缓存。

## 2026-12-17 17:10：移动端五项优化（第 19 轮）

- **用户确认**：本轮手机重新连接 ADB，用户选择“按此前流程真机验证并覆盖安装（保留数据）”；最终动作范围再次确认「节日、表演、玩耍」。
- **最终 APK**：`BigFatFish_Android_v2.0.0.apk`，SHA-256 `03108E2715FF4B11C40048F70ED4AAE3E9DB7059220BAA90D8CAB1271D73D63F`，301,289,086 字节（约 287.3 MB），构建时间 2026-12-17 17:10:39，version 2.0.0 / versionCode 2000000，无调试标记；87 个动作（三范围 + 基础）。**真机测试构建**：`Cache/round19-debug-1`，SHA-256 `745D6357CEE8CA5F3919C3A93FA33B221B48A252061E98F92BC0665332EC991B`，389,738,676 字节，全 7 范围、可调试；测试完已移除调试标记并构建最终 release，`adb install -r` 覆盖安装。
- **设备**：Sony XQ-AT72（Xperia 1 II），Android 12，arm64-v8a，ADB 串口 `QV710J6E5F`。
- **真机自动化**：3 个专项脚本 **18/18** 通过。`r19-device-voice.mjs` **6/6**、`r19-device-attachments.mjs` **5/5**、`r19-device-games.mjs` **7/7**。设备 WebView 实测视口 418×930 CSS px、DPR 2.625；被测页面均从被测 APK 的 `android_asset/www` 加载（与最终 APK 同一 Web 资源源码构建），最终 release 安装后另验冷启动预加载与宠物页实拍。
- **触控滚动**：在 `m-memory.html` 的可滚动区中，从「记忆半衰期」滑杆热区内（离当前滑块很远的位置）纵向划动，scrollTop 从 0 到 135.2，滑杆仍为 30 天、保存值仍为 30；也就是不再触发“滚动 + 滑块跳值”。为此还验证了真机轻点滑杆仍会改值（75→25）、横拖仍会改值（25→35），之后恢复了设备基线。
- **语音页与重启预加载**：真机 `m-voice.html` 显示新设计字段：`MeloTTS`、`中文·女声（ZH_FEMALE）`、`试听`、加载进度元素和两个带触控保护的滑杆。测试前设备已保存 `voice.engine=melotts`，debug 和最终 release 强制停止后冷启动，未打开语音页、未点试听，logcat 就出现 `prepare melotts` → `load engine melotts from /data/user/0/…/files/tts/melotts` → `engine ready melotts`。证据 `../Cache/BigFatFish_Android_v2.0-cache/device-test-evidence/round19-tts-cold-start-logcat.txt`。最终 release 启动后仍立即成功预加载所选 MeloTTS，说明设备状态与设置保留。
- **三个解析新设计态（WebView 真机渲染）**：通过 CDP 替换 `pickContent` 回调后（不改原生代码），真机 `m-chat-room.html` 中逐一验证 PDF 附件卡（项目说明.pdf · PDF · 2.4 MB）、图片附件卡（真实缩略图与 PNG 文案）、确认照片后的「刚拍的照片」卡片；三者都进入两行文本框 + 按钮工具条，移除后恢复原始输入框并保留已输入文字，页面无横向溢出。截图 `round19-chat-attachment-{file,image,photo}-device.png`。原生系统文件/相机选择器本轮未重复打开；第 15、16 轮的拍照确认页与本地视觉记录见下文。
- **互动游戏真机**：`m-game-rps.html` 在真机上以固定随机数走完 1:0 → 作弊局，得到 1:1、相同手势但大肥鱼 2.5× 放大、`和我出的一样，但我的更大所以我赢！`；`m-game-dice.html` 在 1:0 后让大肥鱼掷出 9 点（骰面 9 个点全亮，比分 1:1、PC 钩子文案）；`m-game-ttt.html` 确认真机有 9 个内格按钮 + 16 个盘外点、5×5 棋盘和寿命规则文案；扫雷 49 格 / 7 雷，数独 81 格带错误/计时，猜数字 0/5。截图 `round19-rps-cheat-device.png`、`round19-dice-cheat-device.png`。六款游戏更完整的规则和布局回归在浏览器（477 项游戏检查）完成。
- **人设**：`test-round19-persona.mjs` 在浏览器验证了当前人设进入系统提示词、回复文本原样报读、仅一个人设开启、关闭自定义回退默认。本轮真机没有新增人设对话发送测试，也没有修改手机里已有的默认/「女友」两个人设。
- **数据保留**：安装调试包后、测试前备份 4 个 shared_prefs 到 `Cache/round19-current-prefs`（基线 `bf_state.xml` SHA-256 `686b1e84…`，语音引擎 melotts、音量 75、语速 -1、2 个人设、9 条聊天、1 条提醒）。测试后只有 `bf_state.xml` 的 `voice.volume` 从 75 变为 35（轻点滑杆的实验），其余三个文件字节一致；随后强制停止应用并从快照写回 `bf_state.xml`，比对逐字节一致，再覆盖安装最终 release。核对记录在 `../Cache/BigFatFish_Android_v2.0-cache/device-test-evidence/round19-device-prefs-check.txt`。
- **清理与最终状态**：9224 端口转发已移除；测试 HTTP 服务与 headless Chrome 已停止并删除本轮 profile；临时设为常亮的系统设置恢复为 0；最终 release 已启动并停在宠物页，实拍 `../Cache/BigFatFish_Android_v2.0-cache/device-test-evidence/final-release-round19-pet.png`。最终 APK 静态检查与包内文件清单见 `round19-final-apk-inspection.txt`。

> 第 18 轮未做真机（2026-12-17 15:14）：用户当时明确选择「本轮只交付构建和浏览器验证，不安装」。第 18 轮 TTS 延迟优化最终 APK 已构建（SHA-256 `542552A796655F0C69E9E86A69DA689A9ECA37A38EDD977DC0773B1296A78D21`，301,268,606 字节，动作范围「节日、表演、玩耍」，共 87 个动作），但没有连接 Sony XQ-AT72、没有安装 APK，也没有修改手机上的用户数据、模型或设置。没有本轮的真机延迟数字或原生流式音频验证结果；下面 02:10 的上一则真机记录对应的是第 17 轮旧版整段合成 TTS，不能作为本轮新增预加载/`generateWithCallback` 路径的验证。详见本节及 [TEST_REPORT.md](TEST_REPORT.md) 的「TTS 预加载与按句流式播放（2026-12-17 15:14）」。

> 最新（2026-12-17 02:10）：本轮在 Sony XQ-AT72（Android 12）上验证本地流式语音输入、新设计稿人设页和按动作范围选择打包。最终 release APK SHA-256 `A154B42886E07501B7288CFB3BE048F52D93002A36DE8815FBF559EF3CA83F8`，292,122,090 字节，version 2.0.0（versionCode 2000000），无调试标记，使用「吃喝、节日、玩耍」3 个动作范围加 14 个基础动作（共 85 个）构建。可调试构建 `round17-debug-1`（SHA-256 `39F61825782CE4758F43F1B83FEDA4F5BB5D24B5B8CAAA8B36BBA9DBD018D590`，389,718,196 字节，7 个范围）验证了 MeloTTS 回灌「打开微信」「今天天气怎么样」「我想听你说话」时的中间文字实时进入输入框、最终文字替换且未发送；人设页按新设计稿显示，默认日期 2026-12-01，保留用户原有「女友」人设、头像、日期、编辑/删除，不显示标签和描述，添加页详情区 460px。测试前、后的四个 `shared_prefs` 文件哈希一致；最终 release 覆盖安装后，截图确认原有人设数据和动作范围面板（只显示吃喝/节日/玩耍）。最终应用停在宠物页。详见「2026-12-17 02:10：本地流式语音、新设计稿人设与动作范围」。

> 最新（2026-12-17 01:22）：本轮在 Sony XQ-AT72（Android 12）上修复并验证拍照确认页铺满、宠物缩放与设置开关首屏默认值闪现、以及聊天语音输入依赖系统语音识别服务的问题。最终 release APK SHA-256 `037A7227E8FFB3F249ACDDF08FDE233D05158E082A8153A2E83324BF7B2FCF06`，443,908,237 字节，version 2.0.0（versionCode 2000000），无调试标记，使用全部 7 个动作范围构建。可调试构建（`round16-debug-2`，SHA-256 `14F85DCB6D136AE7B90734021F2F4F70690CAA70AE9F1CEA3E2718A9CD5282FC`）验证了 Paraformer 离线中文语音输入；`round16-debug-1` 验证了真实系统相机拍摄后预览铺满和首屏水合。系统唯一语音识别服务（Tencent 应用宝）自身麦克风权限被撤销后，本地语音输入仍识别成功；最终 release 覆盖安装后额外实测了真实宠物回复点击报读回灌、麦克风监听、模型加载和文字进入输入框。测试基线（00:26）到最终状态的 `shared_prefs` 比对只有用户之后新增的一个人设（00:52），其余设置、聊天历史 8 条、提醒、模型选择均未变，因此保留当前数据而非用旧基线覆盖。最终应用停在宠物页。详见「2026-12-17 01:22：拍照铺满、首屏水合与离线语音」。

> 最新（2026-12-17 00:04）：本轮在 Sony XQ-AT72（Android 12）上验证提醒循环间隔/显式删除、到期通知+宠物气泡+piper 报读、本地文案与视觉双模型同时加载、真实相册图片与真实相机拍照的本地视觉分析、拍照确认页、聊天回复点击报读/暂停，以及提醒精确闹钟调度。最终 release APK SHA-256 `1F9C4DF6D3EDED892CD8E50030B91A7E02B7006742BD495EB4FA50C6474CC714`，369,700,733 字节，version 2.0.0（versionCode 2000000），无调试标记，使用全部 7 个动作范围构建。可调试构建实测：同时加载 Qwen3-0.6B Q4_K_M + Qwen3-VL-2B-Instruct + mmproj；真实相册测试图 24 秒、真实拍照模糊图 173 秒完成本地视觉回答；1 分钟提醒在 60.017 秒触发；通知标题/正文、宠物气泡、piper 合成日志均出现；聊天回复点击播放、暂停 12 秒、恢复和结束提示通过。测试前备份、测试后恢复用户 `shared_prefs` 基线，再覆盖安装最终 release；原有聊天历史、旧提醒、模型选择、语音设置等均保留。最终屏幕停在宠物页。详见「2026-12-17 00:04：提醒、本地视觉、拍照确认与聊天语音」。

> 最新（2026-12-16 19:36）：本轮验证按动作范围选择打包。根目录打包工具生成的两范围测试包（吃喝、表演，SHA-256 `DED1A8FD84C52A13A083C667F5C7B83C723B98C30886037EB997D4CC01231EB9`）覆盖安装后，宠物页「动作范围」只显示这两个选项；随后安装全部 7 个范围的最终 release（SHA-256 `FBDF7D88DBFEA439F3D82048742F123E9A7A05B469D628F779A025802BE3781F`），面板显示完整七个范围。两个安装都保留了原有数据（动作间隔 100 秒等）。打包器自检 11/11，子集/无范围运行时测试 13/13，既有全量回归通过。最终 release 为 2.0.0，无调试标记。详见下文「2026-12-16 19:36：动作范围选择打包」。

> 最新（2026-12-16 19:10）：本轮在 Sony XQ-AT72 上验证宠物页喂食/喝水/摸摸按钮统一主按钮样式、本地模型选择分组与视觉区不再被自动填充、默认人设改用 PC 正文、人设列表移除标题下详情小字、默认人设预览进入编辑页、详情区 360px 可滚动且无滚动条、长文本保存，以及标签不进入提示词。最终 release APK SHA-256 `665F0683DF7A925D1B93348649760F74FD4A1073F6584230FD73FC2F7D0081BF`，356,317,932 字节，仍为 2.0.0。可调试构建真机测试：按钮与人设 13/13、模型选择 7/7（通过 WebView 注入本地状态测试桩模拟已下载模型）；桌面新增宠物 28/28、模型规则 16/16、人设 20/20、标签提示词 5/5，既有全量回归通过。测试前用可调试构建备份了当前 `shared_prefs`，测试后恢复该基线，再还原发布清单、重建并覆盖安装最终 release；用户的动作间隔 100、MeloTTS、记忆一次最多回忆 5 条、仅一条初始问候等设置均保留。详见下文「2026-12-16 19:10：宠物按钮、模型分组与人设规则」。

> 最新（2026-12-16 18:34）：本轮在 Sony XQ-AT72 上验证宠物气泡可见头顶定位、置顶悬浮气泡的独立窗口与底部尖角、悬浮控制联动、未置顶固定滚动和聊天麦克风两态。最终 release APK SHA-256 `86957D946FD561D32D6431A5C7C1C49C0765A69401F8629B33B1E85F1FF5B7C1`，约 339.8 MB，仍为 2.0.0。悬浮控制 13/13、真机滑动 3/3、麦克风 5/5；另有页面气泡跟随当前帧头顶的动态测量、悬浮气泡 y 位置的动态采样，以及最终 release 的宠物页/记忆页冒烟截图和冷启动问候截图。详见下文「2026-12-16 傍晚：气泡、控件与悬浮动作」。测试结束已恢复原有设置与聊天/记忆数据，撤销临时麦克风权限，并安装最终 release。

> 最新（2026-12-16 17:00）：本轮完成设备权限补充、移除系统 TTS、修复「署名与许可」返回路径、接入「聊天表情包」：
> - 设备权限：提醒→通知，聊天语音→麦克风，拍照/扫码→相机，图片→照片/媒体，文件→文件读取/系统文件管理器；相机、存储、麦克风弹窗已在真机确认。
> - 语音引擎只保留 Piper 与 MeloTTS，系统 TTS 选项和 Java `TextToSpeech` 实现已删除；旧 `system` 状态迁移为 Piper。
> - 从设置进入「署名与许可」后，点页面返回会回到设置，不再去关于页。
> - 设置新增「聊天表情包」开关；打包时自动同步 PC `SysAtlas/表情图/其他`，聊天中按规则自动发送。当前包内 9 张表情（8 张静态图 + 1 个 120 帧动态 WebP），其他表情分类未打包。
> - 最终 APK SHA-256 `6DDF55C7F9B34860CCFF81F79810B14487D598DF62062F12CDCAFE43EE741D8E`，约 339.8 MB；仍为 2.0.0。
> - 桌面回归：新增专项 27/27、宠物动作 32/32、功能 48/48、网络 22/22、聊天附件 26/26、原生桥接 11/11。真机已确认相机/存储/麦克风权限请求、语音引擎菜单、设置开关、署名页返回设置、聊天自动表情图；Android 13+ 的通知与照片运行时权限路径未能在本机 Android 12 上直接验证。
> - 测试后已清除本轮测试聊天记录（保留原有一条初始问候）、撤销相机/存储/麦克风权限、删除测试截图/文件，并恢复屏幕常亮与超时设置；最终 release APK 已安装。

> 最新验证（2026-12-16 16:01）：**置顶「启动」动作 / 取消置顶「退出」动作已真机通过**；聊天输入区「+ / 麦克风」按钮、快捷分析面板、文件分析（TXT / DOCX / XLSX / PPTX / 文本型 PDF）、图片分析与拍照分析（本地 OpenAI 兼容 mock 接口）均已真机验证。最新 APK SHA-256 `21B5D991B3A879BD6173374315ED9DE89C87AC55AD03691953B391F7B16CBE04`，大小约 332.3 MB。图片理解仍要求开启在线模式并使用支持图片输入的模型；本机系统语音识别服务返回了权限错误。测试后已恢复在线模式关闭、原 API 地址、干净聊天记录、屏幕常亮与超时设置，并删除测试文件与临时麦克风授权。详见下文「2026-12-16 下午：置顶动作与聊天附件真机验证」。

> 修复进展（2026-12-16）：MeloTTS 资源目录映射、本地模型下载完成判定、悬浮宠物去提示、气泡蓝色边框均已修复；同时接入 PC 宠物动作库（未置顶喂食/喝水/摸摸动作、置顶默认原地、点击摸摸三段动作关联、拖拽动作、动作范围轮播）。版本仍为 2.0.0，最新 APK SHA-256 `75263134A20F9C886121E6D6C0B89921C63DA8F4DF45D242FF2D0AF1685530C6`。桌面预览的宠物动作测试 32 项全部通过；手机测试时 USB 已断开，**最新 APK（含原生悬浮窗动作播放）尚未完成真机复测**；本报告下述失败记录对应修复前的旧 APK。

- 测试日期：2026-12-16 凌晨
- 设备：Sony XQ-AT72（Xperia 1 II），Android 12（API 31），arm64-v8a
- 屏幕：1096×2560，密度 420 dpi，可用存储约 196 GB
- 网络：Wi-Fi 6，已连接互联网
- 被测 APK：`BigFatFish_Android_v2.0.0.apk`（SHA-256 `E71A68C47741D2301C6C40D249234D5AAA11937654BC287440C584171C8E1DAB`，与 `build-info.txt` 一致）
- 测试方式：USB 调试 + adb 安装/启动/点击/输入/截图/`logcat`/`dumpsys`、文件哈希校验
- 测试前手机上未安装本应用；测试结束后已清除应用数据（保留安装），测试提醒已删除，临时授予的悬浮窗 appops 和常亮设置已恢复。

## 2026-12-17 15:14：TTS 延迟优化（本轮未做真机验证）

- **用户决定**：本轮确认窗口选择「本轮只交付构建和浏览器验证，不安装」，动作范围选择「节日、表演、玩耍」。因此没有安装测试构建或最终 APK，没有启动手机上的应用，没有读取、写入或清除手机 `shared_prefs`、用户模型或设置；没有新的手机截图、logcat 或 ADB 验证结果。
- **构建**：最终 APK `BigFatFish_Android_v2.0.0.apk`，SHA-256 `542552A796655F0C69E9E86A69DA689A9ECA37A38EDD977DC0773B1296A78D21`，301,268,606 字节，构建时间 2026-12-17 15:14:35，version 2.0.0 / versionCode 2000000，无 `android:debuggable`；由 `tools/android_packager.py --ranges "节日,表演,玩耍"` 构建，14 个基础动作 + 73 个范围动作 = 87 个动作。`aapt` 未报告 debuggable，包内 manifest 只有这三个范围。
- **已做验证**：对最终 Web 资源（与最终 APK 包内一致）的浏览器回归 **21 个脚本、418 项检查全部通过**，其中新增 `test-round18-tts.mjs` **13/13**（mock 原生桥接，验证预加载触发、引擎切换加载进度与禁用试听、原生真正 ready 后才恢复、同引擎不重载、开关语音触发预加载、关闭语音不预热无关页面），更新 `test-features.mjs` **50/50**。打包器自检 **11/11**。Java 编译成功，APK 内含新 TTS 代码与新版语音页字段（静态检查见 `../Cache/BigFatFish_Android_v2.0-cache/device-test-evidence/round18-final-apk-inspection.txt`）。浏览器回归之后新增了原生播放头等待的 1 秒保底超时，随后重新构建了最终 APK；Web 资源未变。
- **未做与限制**：没有本轮真机首句播放延迟、扬声器输出、暂停/恢复/取消音频行为的实测；没有验证 `AudioTrack.MODE_STREAM` 在 Sony XQ-AT72 上的播放效果。上一则 02:10 真机记录验证的是旧版整段 `generate` TTS，不适用于本轮新增路径。详见 [TEST_REPORT.md](TEST_REPORT.md) 的「TTS 预加载与按句流式播放（2026-12-17 15:14）」与 `../Cache/BigFatFish_Android_v2.0-cache/device-test-evidence/round18-regression-summary.txt`。

## 2026-12-17 02:10：本地流式语音、新设计稿人设与动作范围

- 最终 APK：`BigFatFish_Android_v2.0.0.apk`，SHA-256 `A154B42886E07501B7288CFB3BE048F52D930A02A36DE8815FBF559EF3CA83F8`，292,122,090 字节（约 278.6 MB），构建时间 2026-12-17 02:10:53，version 2.0.0 / versionCode 2000000，无 `android:debuggable`。由 `tools/android_packager.py --ranges "吃喝,节日,玩耍"` 构建，动作范围仅「吃喝、节日、玩耍」，14 个基础动作 + 71 个范围动作 = 85 个动作。包内检查确认只有 `assets/asr/streaming-zipformer-small-ctc-zh/model.int8.onnx`（26,342,340 字节）、`tokens.txt` 和新的 Apache-2.0 许可文本，没有旧 Paraformer 资产；`pet_actions/manifest.json` 只有这 3 个范围、85 个动作。最终 release 在宠物页实拍动作范围面板只显示「吃喝、节日、玩耍」。
- 可调试构建：`round17-debug-1`（SHA-256 `39F61825782CE4758F43F1B83FEDA4F5BB5D24B5B8CAAA8B36BBA9DBD018D590`，389,718,196 字节，7 个范围）用于验证语音和人设页；测试完成后移除调试标记、重建并覆盖安装最终 release。
- 本地流式语音：`LocalVoiceInput` 从离线 `OfflineRecognizer/Paraformer` 切换为 sherpa-onnx `OnlineRecognizer` + `OnlineZipformer2CtcModelConfig`，模型为 `sherpa-onnx-streaming-zipformer-small-ctc-zh-int8-2025-04-01`；`AudioRecord` 16 kHz 单声道、300ms 前置缓冲能量 VAD，录音过程中约每 90ms 读取中间结果并通过 `onPartial` 回调；聊天页打开时后台预热模型。进入聊天页时日志记录模型加载 `local streaming ASR ready in 2594 ms`，首次安装解包并加载用时 2629ms。
- 流式显示链路：`MainActivity` 新增 `onPartial` 和 `window.__bfVoicePartial`，`bf-bridge.js` 支持 `voiceInput(onPartial)` 转发，`bf-runtime.js` 把中间结果作为输入框临时文字，最终结果到达后替换临时文字；停止时清理未完成中间结果，失败时保留已提交文字；中间和最终文字都不会自动发送成聊天消息。
- 真机语音测试（debug-1）：`r17-voice-stream-device.mjs` **21/21**。MeloTTS 预热后回灌「打开微信」「今天天气怎么样」「我想听你说话」：三次都收到多个中间结果（`打开 → 打开微信`、`今天 → 今天天气怎么 → 今天天气怎么样`、`我想 → 我想听你说 → 我想听你说话`），输入框实拍显示了中间文字，最终结果正确替换。测试期间临时把媒体音量调到 30 并以 TTS 音量 100 回灌，结束后恢复 15；未发送聊天消息，输入框和麦克风状态恢复。浏览器 `test-round17-voice-ui.mjs` **12/12** 覆盖了中间文字、最终替换、连续下一轮、失败清理和关闭恢复。
- 识别质量：在较早一轮回灌中，轻量模型把「打开微信」识别为「咖微信」；重跑 21/21 通过。该 int8 模型仅针对中文，准确度仍低于 PC 端更大的 FunASR 模型，用户可以在输入区手动修改后再发送。
- 人设新设计稿：真机 `r17-persona-device.mjs` **11/11**。默认人设日期显示 `2026-12-01`，用户原有「女友」日期显示 `2026-12-17`，字号 14px 且无「创建于」；列表不显示详情和标签；自定义人设使用与默认相同的大肥鱼头像；默认人设只显示「预览」，自定义人设「编辑」「删除」在开关下方并排居中；行高约 84px。添加页无标签区、详情区 460px，默认编辑页名称固定且无标签文案。最终 release 人设页实拍仍显示新样式和原用户人设。
- 数据与安装：测试前备份四个 `shared_prefs`（`bf_state.xml`、`bf_native.xml`、`bf_local_models.xml`、`WebViewChromiumPrefs.xml`）。基线为 2 个人设（默认人设、女友）、8 条聊天历史、1 条提醒；测试完成后重新抓取时四个文件 SHA-256 与基线逐字节一致，用户模型文件仍为 396,705,472 / 1,107,409,952 / 819,394,848 字节。最终 release 覆盖安装未清除数据，最终人设页实拍仍显示这两人；旧 `files/asr/paraformer-zh-small` 解包缓存已由新模型缓存替代。
- 自动化与验证：最终资源浏览器回归 20 个脚本、403 项检查全部通过；其中本轮更新的人设脚本 **28/28 + 4/4**，新增的流式语音 UI 脚本 **12/12**。打包器自检 **11/11**。历史 `test-games` / `test-games2` 仍有随机终局和计时不稳定问题，未纳入本轮 20 个脚本。
- 清理：移除 9224 端口转发；停止本轮测试用 HTTP 服务与 headless Chrome 并删除测试 profile；恢复媒体音量 15，确认麦克风关闭；最终应用停在宠物页。
- 证据：`../Cache/BigFatFish_Android_v2.0-cache/device-test-evidence/round17-voice-stream-partial-1.png`、`round17-voice-stream-partial-2.png`、`round17-voice-stream-partial-3.png`（中间文字实拍）、`round17-voice-stream-final-1.png`、`round17-voice-stream-final-2.png`、`round17-voice-stream-final-3.png`、`round17-voice-stream-result.json`、`round17-voice-device-report.json`、`round17-voice-stream-device.log`、`round17-voice-interim-browser.png`、`round17-voice-ui-report.json`、`round17-device-persona-list.png`、`round17-device-persona-add.png`、`round17-device-persona-default-edit.png`、`round17-persona-device-report.json`、`round17-persona-list-default.png`、`round17-persona-list.png`、`final-release-round17-persona.png`、`round17-final-action-ranges.png`、`final-release-round17-pet.png`、`final-release-round17-build-info.txt`、`round17-debug-1-build-info.txt`、`round17-final-build.log`、`round17-packager-self-test.log`、`round17-regression-summary.txt`、`round17-browser-regression/`（20 个浏览器回归日志、报告和结果）。

## 2026-12-17 01:22：拍照铺满、首屏水合与离线语音

- 最终 APK：`BigFatFish_Android_v2.0.0.apk`，SHA-256 `037A7227E8FFB3F249ACDDF08FDE233D05158E082A8153A2E83324BF7B2FCF06`，443,908,237 字节（约 423.3 MB），构建时间 2026-12-17 01:22:26，version 2.0.0 / versionCode 2000000，无 `android:debuggable`；打包工具以全部 7 个动作范围构建（150 个动作），`aapt` 确认 APK 含 `assets/asr/paraformer-zh-small/model.int8.onnx` 与 `tokens.txt`。可调试测试构建：`round16-debug-1`（SHA-256 `36355589F8470D2031213F903D384D2BCD5BF2FDF0111F889D6A9A4DA20FAC73`）和 `round16-debug-2`（SHA-256 `14F85DCB6D136AE7B90734021F2F4F70690CAA70AE9F1CEA3E2718A9CD5282FC`，443,908,237 字节）。debug-2 是接入最终 Paraformer 模型后的构建；相机与水合改动自 debug-1 起未再变化。
- 相机预览：在 debug-1 上用系统相机（Sony `com.sonyericsson.android.camera/.MultiWindowActivity`）拍摄后回到应用，确认页的 CDP 检查为 `object-fit: cover`，图片与照片面板的边界矩形完全相同（`386.3×757.5` CSS px）；图片 data URI 长 56,587 字符，natural size 为 900×1600，不是 220px 缩略图。旧版截图显示图片仅 247×478 预览像素在蓝色区域居中缩小；新版照片从卡片边缘铺满。缩略图-only 回退在浏览器测试中也通过。证据：`round16-camera-before.png`、`round16-camera-fill.png`。
- 首屏水合：CDP 实测运行时未设置 `data-bf-ready` 时，宠物图片、气泡、按钮开关、滑杆与数值均为 `visibility: hidden`，开关 `transition-duration` 为 `0s`；设置 `data-bf-ready` 后恢复显示。屏蔽 `bf-runtime.js` 的浏览器测试中，模板默认聊天表情包开关（`aria-pressed=true`）不可见；运行时加载后按保存状态显示为关；宠物 125% 缩放测试中，100% 图片与滑杆在运行时前隐藏，加载后 190px 模板图变为 238px 并显示。真机把宠物缩放临时设为 120% 后往返聊天页，最终仍为 228px 并显示 120 滑块，随后恢复 100%。`pageshow(persisted)` 的手动同步测试和设置开关立即保存测试通过。
- 语音根因：设备只有一个系统 `RecognitionService`，即 `com.tencent.android.qqdownloader/com.tencent.assistant.syscomponent4.SpeechService`；系统 `SpeechRecognizer` 报错来自该服务自身的 `RECORD_AUDIO` 未授权，而本应用 `RECORD_AUDIO` 一直是 granted。临时授予 Tencent 权限后权限错误消失，撤销后再次出现，确认不是本应用请求权限的 bug。
- 语音实现：删除 `SpeechRecognizer` 调用，新增 `LocalVoiceInput`（`AudioRecord` 16 kHz 单声道、VAD 分段、离线 `OfflineRecognizer`）并随 APK 内置 `sherpa-onnx-paraformer-zh-small-2024-03-09` 模型（`model.int8.onnx` 81,828,675 字节 + `tokens.txt`；原始模型 ModelScope 标注 Apache-2.0）。模型首次使用会解包到 `files/asr/paraformer-zh-small`，本次日志 `extracted local ASR model` 后 `local ASR ready in 3084 ms`；后续识别无系统服务、无网络调用。麦克风两态与连续监听沿用原 JS 循环。
- 语音真机实测：撤销 Tencent 的 `RECORD_AUDIO` 后，在 debug-2/final 上由设备扬声器播放 MeloTTS 合成语音回灌麦克风，识别出「打开微信」「今天天气怎么样」「我想听你说话」并填入聊天输入框；最终 release 在真实聊天页也进入蓝色监听态，点击宠物回复报读后模型加载并识别文字进入输入框（未发送，随后离开页面并强制停止清除草稿）。使用 TTS 测试时曾因媒体音量较低或 MeloTTS 首次合成较慢，30 秒无语音超时前没有拾到语音；把媒体音量调回 30 后识别成功。该限制是本次自播放回灌环境和模型首载耗时，不影响手持说话的主链路。对识别质量仍应保留预期：该模型仅约 82 MB、只针对中文优化，准确度低于 PC 端大模型。
- 数据核对：测试开始前将四个 prefs 文件备份在 `Cache/round16-baseline-prefs`。完成后重新抓取并解析比对，基线到最终状态的差异只有 `personas` 从 1 项增加到 2 项（用户在 00:52 新增一个人设）；聊天历史两边均为 8 条，所有 settings、宠物缩放、语音引擎、提醒和本地模型选择完全一致。因此没有覆盖用户新数据，直接保留当前 prefs 并覆盖安装最终 release；最终 release 截图确认宠物页、聊天历史和新增人设仍存在。
- 自动化与验证：浏览器回归 19 个脚本、384 项检查全部通过（`test-round16-mobile.mjs` 18/18，其余 18 个既有脚本通过），打包器自检 11/11。最终 release 用 `aapt` 确认无 debug 标记、ASR 资产存在；安装使用 `adb install -r`，未清除应用数据。
- 清理：删除设备上的 round16 截图和 UI dump、旧 `files/asr/zipformer-zh-14M` 解包目录和 `cache/analysis_images` 测试缓存；恢复 `stay_on_while_plugged_in=0`、媒体音量 15；撤销 Tencent 的麦克风权限；移除 9224 端口转发；停止测试用 HTTP 服务和 headless Chrome；最终应用停在宠物页。
- 证据：`../Cache/BigFatFish_Android_v2.0-cache/device-test-evidence/round16-camera-before.png`、`round16-camera-fill.png`、`round16-voice-recognized.png`、`round16-mobile-report.json`、`round16-mobile-test.log`、`round16-regression-summary.txt`、`round16-final-build.log`、`final-release-round16-build-info.txt`、`final-release-round16-pet.png`、`round16-debug-1-build-info.txt`、`round16-debug-2-build-info.txt`。

## 2026-12-17 00:04：提醒、本地视觉、拍照确认与聊天语音

- 最终 APK：`BigFatFish_Android_v2.0.0.apk`，SHA-256 `1F9C4DF6D3EDED892CD8E50030B91A7E02B7006742BD495EB4FA50C6474CC714`，369,700,733 字节，构建时间 2026-12-17 00:04:14，version 2.0.0 / versionCode 2000000，无 `android:debuggable`；打包工具以全部 7 个动作范围构建，`aapt` 确认包含新增视觉运行库和 `SCHEDULE_EXACT_ALARM`。
- 设备与数据：Sony XQ-AT72（Android 12 / API 31），1096×2560。测试前用可调试构建备份 `WebViewChromiumPrefs.xml`、`bf_local_models.xml`、`bf_native.xml`、`bf_state.xml`；测试完成后恢复同一基线，再覆盖安装最终 release，未清除应用数据。三份用户模型文件保持原大小：Qwen3-0.6B 396,705,472 字节、Qwen3-VL-2B 1,107,409,952 字节、mmproj 819,394,848 字节。
- 提醒表单：实际添加 15 分钟循环提醒，界面初始显示「循环提醒」和间隔下拉（时间/日期行隐藏）；选择「每 15 分钟」后列表显示「每 15 分钟」并带删除按钮，删除确认后从状态和原生调度中清除。旧格式「工作日 20:00」提醒保持原样，列表现在显示显式「删除」按钮。单次模式的日期/时间控件、过期今天顺延到明天并更新标签、失效单次提醒加载时停用等边界，由浏览器 `test-round15-mobile.mjs` 与 `test-reminder-once.mjs` 验证。
- 精确提醒：Android 12 上系统已允许精确闹钟（没有出现权限跳转）；直接用 1 分钟循环测试项，事件在创建后 60,017 ms 触发（上一版未声明精确闹钟权限时同样测试为 105 秒）。触发时 `dumpsys notification` 记录标题「大肥鱼提醒」、正文提醒内容，宠物页气泡显示同一内容；此前同路径测试的 logcat 记录 `BigFatFishTTS: speak/generate/generated piper`。测试提醒已删除，原生 `bf_native.xml` 恢复为 `reminders_json=[]`。精确闹钟请求流程在 Android 13+ 未在本机触发，因为本机 Android 12 已默认允许。
- 本地模型：真机点击「加载模型」同时加载文案 Qwen3-0.6B Q4_K_M 与视觉 Qwen3-VL-2B-Instruct Q4_K_M，界面状态为「已加载 · 文案 … · 视觉 …」。视觉服务监听本机回环端口，应用退出（强制停止）后无残留 `llama-server` 子进程。浏览器测试另外验证了同时加载/卸载的按钮状态与 mock 持久化。
- 图片与拍照解析：真实系统相册选择 640×480 PNG 测试图，回复包含「蓝色的正方形、红色的圆形、BIGFISH 2026」，模式条为「本地视觉 · Qwen3-VL-2B-Instruct Q4_K_M」，约 24 秒；真实系统相机拍摄一张模糊照片，先进入新的照片确认页，点「确认」后约 173 秒得到本地视觉回答（“模糊的白色和黑色…”）。图片结果带缩略图。两张真实输入都由本地视觉双模型完成，非在线 mock。
- 文字解析：同时加载两个模型后，本地聊天回复「2+2=4」；文档文字通过设备端测试桩提供时，本地文案模型回答「文档里的测试词是：大肥鱼绿色」。设备上的文件文字测试没有重新走系统文件选择器；原生文件提取链路沿用前轮已验证的实现。浏览器测试覆盖了纯文本文件走文案模型、带图片的文件走视觉主模型+mmproj、普通图片走本地视觉。
- 拍照确认页：真实拍照后页面显示全屏照片预览、「重拍」「返回聊天」「确认」和提示「确认后大肥鱼会开始分析这张照片」，确认后才发起分析。关闭和重拍不发起分析（浏览器测试 62/62 中的相机控件检查；真机验证了实际拍照—确认—分析链路）。
- 聊天回复语音：真机点击宠物回复文本显示「播放中」，再次点击显示「已暂停」；暂停 12 秒后仍未结束，第三次点击恢复「播放中」，播完后提示消失。自动回复也显示同一提示；可调起 piper 合成并播放。
- 最终 release 数据核对：覆盖安装后截图确认宠物页、聊天页本地模型卡片仍选中 Qwen3-0.6B 与 Qwen3-VL-2B/mmproj、聊天历史仍是用户原有内容（无本轮测试消息）、提醒页只剩用户原有的「喝水题提醒」且带删除按钮。没有清除应用数据或卸载重装，外部模型文件未动。
- 浏览器回归（最终资源）：`test-round15-mobile.mjs` **62/62**（双模型同时加载/卸载、本地图片/图文文件/纯文本文档路由、TTS 暂停恢复、提醒表单/历史/失效单次提醒、拍照确认页控件）、`test-chat-attachments.mjs` **33/33**、`test-core.mjs` **27/27**、`test-features.mjs` **48/48**、`test-mobile-improvements.mjs` **27/27**、`test-mobile-pet-optimization.mjs` **28/28**、`test-pet-actions.mjs` **32/32**、`test-local-model-rules.mjs` **16/16**、`test-models.mjs` **15/15**、`test-native-bridge.mjs` **11/11**、`test-net.mjs` **22/22**、`test-mobile-persona-rules.mjs` **20/20 + 5/5**、`test-memory-rules.mjs` **5/5**、`test-startup-greeting.mjs` **2/2**、`test-reminder-once.mjs` **2/2**、`test-qr.mjs` **5/5**、`test-inert.mjs` **1/1**、`test-ttt-win.mjs` **5/5**。打包器自检 **11/11**。未纳入本轮的小游戏 `test-games` / `test-games2` 仍有 TEST_REPORT 中记录的历史问题（数独错误计时器等）。
- 清理与最终状态：删除真机测试图片、`/data/local/tmp` 测试用 llama 服务文件和旧的 `/data/local/tmp/llama-test`、`llama-stripped` 目录；恢复 `stay_on_while_plugged_in=0`；未清除应用数据。最终 release 已启动并停留在宠物页，桌面悬浮关闭。提醒测试通知已不在通知栏。
- 证据：`../Cache/BigFatFish_Android_v2.0-cache/device-test-evidence/round15-camera-confirm.png`、`round15-image-picker.png`、`round15-local-vision.png`（本地视觉回复与播放中）、`round15-local-vision-webview.png`、`round15-reminder-bubble.png`、`round15-reminder-list.png`、`final-release-round15-pet.png`、`final-release-round15-chat.png`、`final-release-round15-chat-room.png`、`final-release-round15-reminder.png`、`round15-mobile-report.json`、`round15-regression-summary.txt`、`round15-final-build.log`、`packager-final-build-info.txt`。

## 2026-12-16 19:36：动作范围选择打包

- 被测最终 APK：`BigFatFish_Android_v2.0.0.apk`，SHA-256 `FBDF7D88DBFEA439F3D82048742F123E9A7A05B469D628F779A025802BE3781F`，356,317,932 字节，构建时间 2026-12-16 19:36:46，version 2.0.0 / versionCode 2000000，无 `android:debuggable`。该 APK 由主目录打包工具以全部 7 个动作范围构建，包含 150 个动作。
- 子集测试包：由同一打包工具以「吃喝、表演」构建，SHA-256 `DED1A8FD84C52A13A083C667F5C7B83C723B98C30886037EB997D4CC01231EB9`，225,402,964 字节，构建时间 2026-12-16 19:36:04，包含 58 个动作（含始终保留的基础动作）。该包不修改完整动作库。
- 设备：Sony XQ-AT72（Xperia 1 II），Android 12（API 31），1096×2560 / 420 dpi。
- 真机覆盖安装子集测试包：保留应用数据；打开宠物页、在内容区上滑到「动作」后，截图 `round14-device-subset-action-ranges.png` 显示「动作范围」只有「吃喝」「表演」两个选项，没有节日、玩耍、原地、余额、其他；动作间隔仍显示用户原有的 100 秒。选中范围的动作播放由同一运行时在浏览器子集包测试中验证。
- 真机覆盖安装最终 release：保留应用数据；上滑到同一位置后，`final-release-round14-action-ranges.png` 显示「动作范围」为完整七项（吃喝、节日、表演、玩耍、原地、余额、其他）；动作间隔仍为 100 秒，自动动作开关为开。最终设备停留在宠物页，悬浮关闭。
- 与打包器的关系：APK 的 `assets/pet_actions/manifest.json` 和 `assets/www/pet-actions.js` 包含的 `ranges` 与所选范围一致；`assets/www/m-pet.html` 构建后不包含任何硬编码范围胶囊，运行时根据包内 manifest 生成，因此子集包只能在完整库中显示选中的两个范围。原生 `PetActionEngine` 使用同一份包内 manifest，未打包范围没有可选键，也不会进入范围播放列表。
- 打包器验证：`tools/android_packager.py --self-test` 11/11；实际构建上面的子集包和最终包均成功并通过构建后校验；历史完整动作库仍为 150 个动作 / 7 个范围。运行时子集/无范围测试见 `packaged-action-ranges-report.json`（13/13）。
- 未验证项：没有为“零动作范围”另建安装 APK 并装到真机；该路径已由打包器自检、暂存包浏览器验证和运行时隐藏范围面板逻辑覆盖。真机安装的是两支真实打包 APK（两范围子集与全量最终包）。
- 数据与清理：本轮没有修改用户的动作范围选择（原本为空，安装后仍为空），也没有修改语音、记忆、人设等设置；两范围包和最终包均用 `adb install -r` 覆盖安装。测试结束后已停止测试服务器/Chrome，清理 `/sdcard` 临时截图，无本应用悬浮窗；最终 release 停留在宠物页顶部。
- 证据：`packager-selftest.txt`、`packager-list.txt`、`packager-verification.json`、`packager-subset-build-info.txt`、`packaged-action-ranges-report.json`、`packaged-action-ranges-subset.png`、`round14-device-subset-action-ranges.png`、`final-release-round14-pet.png`、`final-release-round14-action-ranges.png`。

## 2026-12-16 19:10：宠物按钮、模型分组与人设规则

- 被测最终 APK：`BigFatFish_Android_v2.0.0.apk`，SHA-256 `665F0683DF7A925D1B93348649760F74FD4A1073F6584230FD73FC2F7D0081BF`，构建时间 2026-12-16 19:10:29，356,317,932 字节；AndroidManifest 无 `android:debuggable`。调试阶段使用同源代码的可调试构建做 WebView CDP 检查，完成后恢复发布清单并全量重建 release。
- 设备：Sony XQ-AT72，Android 12（API 31），1096×2560 / 420 dpi。
- 数据基线（测试前从 release 数据备份）：宠物动作间隔 100、气泡文字 110%、气泡驻留 10 秒、宠物显示 100%；语音引擎 MeloTTS、音量 55、语速 0；一次最多回忆 5；仅一条初始聊天问候；一个人设（默认）且无自定义人设；没有已下载的本地模型。备份了 `bf_state.xml`、`bf_native.xml`、`bf_local_models.xml`、`WebViewChromiumPrefs.xml`；测试后已原样恢复，再安装最终 release。
- 启动迁移：可调试构建首次启动后，默认人设正文变为 PC `SysAtlas/默认人设.txt` 的 1328 字符完整文本，名称保持「默认人设」，旧标签保留，`personaRulesV2` 生效；用户原有动作间隔 100、MeloTTS、一次最多回忆 5、单条初始问候等均保留。`chat.local.modelRulesV2` 生效，视觉主模型/mmproj 为空。
- 宠物按钮：真机 DOM 与计算样式检查确认喂食、喝水、摸摸三者均为 `btn-primary`，背景均为 `rgb(36, 87, 245)`、白色文字；最终 release 截图见 `final-release-round13-pet.png`。
- 人设列表：默认人设条目没有标题下的说明 `<p>`，标签仍显示；真机 `round13-device-report.json` **13/13**。发布版列表截图见 `final-release-round13-persona-list.png`。
- 默认人设预览：点击「预览」跳转到 `m-persona-add.html?edit=default`，页面标题「默认人设」；名称字段显示「默认人设」且只读，详情区载入 PC 正文，标签区显示 7 个可编辑标签并选中「日常陪伴」「短回复」，底部按钮为「保存」。
- 人设详情与保存：真机详情区 `offsetHeight=360`、`overflow-y=auto`、WebKit 滚动条样式为 `display:none`、内部可滚动（`clientHeight=358`、`scrollHeight` 约 1868）；名称与详情都没有 `maxlength`。把默认人设详情改为 4813 字符并修改标签后保存，状态中完整保留，名称仍为固定的「默认人设」，标签保存为「短回复、结构化」。桌面浏览器还验证了默认人设 5991 字符、自定义人设 6809 字符完整保存。
- 模型选择规则：真机以 WebView 注入的本地状态测试桩模拟 2 个已下载文案模型与 2 个已下载视觉模型（没有下载或加载真实 GGUF）。本地文案下拉只列文案类，视觉主模型和 mmproj 只列视觉类；打开页面时视觉主模型/mmproj 保持「请选择...」，选择文案模型后仍为空；选择视觉主模型时 mmproj 同步为该模型，选择 mmproj 时视觉主模型同步；文案模型不被视觉选择覆盖。`round13-device-model-report.json` **7/7**。原生模型目录的 group 字段与 PC 分类一致，浏览器同逻辑测试 `local-model-rules-report.json` **16/16**。
- 标签只作展示：浏览器实际抓取发往在线接口的系统提示词，包含 PC 默认人设正文，但不包含「人设标签」「日常陪伴」「短回复」；自定义人设标签仍显示在列表/预览中。对应 `persona-prompt-report.json` **5/5**。
- 最终 release 冒烟：在恢复基线并安装最终 release 后截图验证：宠物页三按钮为蓝色；人设列表无标题下说明；默认人设编辑页显示 PC 正文和标签；记忆页显示保留的「一次最多回忆 5 条」；语音页显示保留的 MeloTTS/55%/语速 0。截图：`final-release-round13-pet.png`、`final-release-round13-persona-list.png`、`final-release-round13-persona-default-edit.png`、`final-release-round13-memory.png`、`final-release-round13-voice.png`。
- 自动化结果：桌面宠物专项 **28/28**（新增按钮样式检查）、模型规则 **16/16**、人设规则 **20/20**、标签提示词 **5/5**、功能 48/48、宠物动作 32/32、移动改进 27/27、聊天附件 26/26、原生桥接 11/11、网络 22/22、启动问候 2/2、记忆规则 5/5；真机按钮/人设 13/13、模型选择 7/7。
- 证据：`round13-device-report.json`、`round13-device-model-report.json`、`round13-device-pet-buttons.png`、`round13-device-persona-list.png`、`round13-device-persona-default-edit.png`、`round13-device-model-rules.png`、`pet-optimization-report.json`、`local-model-rules-report.json`、`persona-rules-report.json`、`persona-prompt-report.json`、`local-model-rules-browser.png`、`persona-list-no-detail.png`、`persona-default-edit.png`，以及上述最终 release 截图。
- 清理：恢复测试前的应用 `shared_prefs` 后再安装最终 release；本轮未执行授权或撤销操作，相机与麦克风权限保持现有状态；`screen_off_timeout=60000`、`stay_on_while_plugged_in=0`；无 `/sdcard` 测试文件；无本应用悬浮窗；无测试服务器/Chrome 进程；最终停留在宠物页，悬浮关闭。
- 说明：真机模型选择检查使用渲染层本地状态测试桩，不进行真实模型下载或本地推理；视觉主模型/mmproj 的成对和互斥规则由同一份 `bf-runtime.js` 在浏览器全量测试和真机测试桩中验证。

## 2026-12-16 傍晚：气泡、控件与悬浮动作

- 被测 APK：`BigFatFish_Android_v2.0.0.apk`，SHA-256 `86957D946FD561D32D6431A5C7C1C49C0765A69401F8629B33B1E85F1FF5B7C1`，构建时间 2026-12-16 18:34:24，356,313,836 字节。
- 启动问候：最终 release 冷启动约 3 秒时出现「晚上好呀，今天辛苦了。」，气泡位于当前动作帧可见头顶上方（`final-release-startup-bubble.png`）。浏览器事件模拟确认：修复了原生 overlay-off 事件会重启本地计时并取消启动问候的问题（`startup-greeting-report.json` 2/2）。
- 设备：Sony XQ-AT72，Android 12（API 31），1096×2560 / 420 dpi；测试使用 USB 调试，调试阶段安装过可调试构建，完成后已恢复发布清单并全量重新构建、覆盖安装 release。
- 未置顶页面：
  - 宠物气泡显示为 PC 测试句，底部保留尖角；页面气泡位置随当前动作帧的可见头顶变化，浏览器探针中连续 2 秒采集到 4 个不同的 `style.bottom` 值；真机页面气泡截图中气泡紧贴当前帧头顶。
  - 真实滑动（`input swipe`）验证：在宠物舞台内、5px 间隙内滑动，内容 `scrollTop` 保持 0；从下方内容区开始滑动，内容滚动而舞台位置不变（`device-scroll-report.json` 3/3）。
  - 页面状态与控件：三个宠物滑块和语音页滑块按 PC 步进取整，气泡文字显示为 110%、宠物显示为 100%、动作间隔 60 秒；显示气泡/自动动作开关默认开。
- 置顶悬浮宠物：
  - 宠物窗与只显示气泡的非触摸气泡窗独立；显示/隐藏/换帧/气泡缩放时宠物窗位置不变；气泡位于当前帧可见头顶上方，带底部尖角。
  - 页面置顶后会自动隐藏页内气泡；测试显示、喂食、喝水、摸摸都会转发到悬浮宠物；悬浮服务返回的测试句、喂食/喝水/点击文案和动作均可在截图中看到。
  - 悬浮检查 13/13（`device-overlay-report.json`）：测试句、气泡居中、显示气泡不移动宠物、气泡缩放、宠物缩放与脚底锚点恢复、显示气泡开关、点击宠物显示 PC 点击文案、10 秒隐藏、页面控制转发。
  - 真机窗口采样确认悬浮气泡的 y 随时间/动作帧变化，而宠物窗口固定；这验证了原生端也按当前帧可见头顶跟随。
  - 悬浮启动/退出：仍先播放「启动-蓝鲸现世」/「退出-女仆屈膝礼仪」后显示或移除；启动后弹出气泡，退出后窗口消失（`device-overlay-start.png`、`device-overlay-exit.png`）。
- 聊天麦克风：初次点击后按钮变蓝、`aria-pressed=true`；再次点击恢复白底和默认图标；第二次点击调用原生 `stopVoiceInput()`；真机记录 5/5（`device-mic-report.json`）。测试此项目时临时授予麦克风权限，随后已撤销。
- 记忆：真机最终记忆页显示「记忆半衰期 30 天」「每天最多学习 8 条」「一次最多回忆 5 条」；最后一项保留了原有用户值，前两项为新默认值。该页在最终 release 上截图（`final-release-memory.png`）。
- 数据恢复：调试阶段的悬浮/滑动/喂食/麦克风测试结束后，先以本轮开始时的应用状态（宠物显示 100%、气泡文字 110%、气泡驻留 10 秒、动作间隔 60 秒，饥饿 99、心情 100，仅一条初始问候、无记忆条目）覆盖恢复 `shared_prefs`，再安装最终 release。升级时的步进归一预期结果已保留：原始保存值 100/110/11/61 归一为 100/110/10/60；旧默认气泡 10 秒的迁移标记只对没有 `bubbleRulesV2` 的旧状态生效。悬浮位置恢复到本轮开始前的已保存位置（下次置顶时按新格式迁移）。
- 清理：撤销临时麦克风权限；关闭屏幕常亮并恢复 `screen_off_timeout=60000`、`stay_on_while_plugged_in=0`；删除 `/sdcard` 测试截图；最终设备没有本应用的悬浮窗、没有测试聊天消息、没有本地测试服务器/Chrome 进程。最终 release 停留在宠物页，桌面悬浮关闭。
- 证据：`device-overlay-report.json`、`device-scroll-report.json`、`device-mic-report.json`、`startup-greeting-report.json`、`device-page-bubble-visible-head.png`、`device-overlay-test-bubble-60s.png`、`device-overlay-click.png`、`device-overlay-feed.png`、`device-overlay-pet-scale-50.png`、`device-overlay-bubble-scale-150.png`、`device-overlay-start.png`、`device-overlay-exit.png`、`final-release-pet.png`、`final-release-memory.png`、`final-release-startup-bubble.png`。
- 未等待项：待机问候的 3–60 分钟真实间隔、原生悬浮窗在关闭自动动作后跨越完整启动/空档计时、免打扰/主动搭话对分钟级问候的跳过，没有在真机等待完整周期；相关字段均接入同一状态监听与 PC 调度逻辑，桌面动作探针已覆盖页面侧的空档/眨眼/自动动作时序。

## 结论

真机测试确认了 3 个**阻断级**问题：

1. **MeloTTS 完全不可用**：APK 里模型目录名与代码读取的目录名不一致。
2. **本地模型下载完成判定错误**：DownloadManager 预分配文件后，应用立即把未下载完的文件判为“已下载”，还能直接加载，导致本地聊天返回空内容或乱码。同一个模型换成校验正确的 GGUF 后，手机本地加载与对话可以正常工作。
3. **井字棋在大肥鱼获胜后不能再开一局**（上一轮桌面测试发现，本轮真机复现）。

另外确认了数独错误定时器问题、悬浮宠物拖到屏幕右下角时超出屏幕、模型页路径显示被截断，以及 TTS 错误提示重复前缀等问题。桌面自动化测试中的其他问题（井字棋 3 局 2 胜终局、数独通关、部分设置不生效等）仍以 `TEST_REPORT.md` 的记录为准。

## 新增/确认的问题

### 1. [阻断] MeloTTS 无法使用：资源目录名不匹配

- 现象：语音页选中“MeloTTS”后点“试听语音”，提示：
  `语音合成失败：语音合成失败：tts/melotts`
- 日志（`BigFatFishTTS`）：

```text
D BigFatFishTTS: speak melotts chars=18
E BigFatFishTTS: offline TTS failed
E BigFatFishTTS: java.io.FileNotFoundException: tts/melotts
    at android.content.res.AssetManager.open(AssetManager.java:881)
    at com.bigfatfish.mobile.TtsManager.copyAssetTree(TtsManager.java:419)
    at com.bigfatfish.mobile.TtsManager.ensureEngineAssets(TtsManager.java:383)
```

- 原因：`TtsManager.ensureEngineAssets` 读取的是 `tts/<engine>`，MeloTTS 的 engine 标识是 `melotts`，因此读取 `assets/tts/melotts`；但 APK 中 MeloTTS 资源目录实际叫 `assets/tts/melo`（`model.int8.onnx`、`lexicon.txt`、`dict/` 等都在该目录）。
- 位置：`TtsManager.java` 的 `ensureEngineAssets()` / `copyAssetTree()`（`#L375-L433`）；资源目录 `android/app/src/main/assets/tts/melo/`。
- 影响：MeloTTS 页面可见可选，但永远无法合成语音。Piper 正常。
- 建议：为引擎名和资源目录做显式映射（`melotts -> tts/melo`），或把资源目录改名为 `tts/melotts`；同时统一错误信息前缀，避免“语音合成失败：语音合成失败：…”和直接暴露内部路径。
- 证据：`../Cache/BigFatFish_Android_v2.0-cache/device-test-evidence/melotts-missing-assets.png`

### 2. [阻断] 本地模型“已下载”判定错误，会把未完成/损坏的 GGUF 当成完整模型

真机复现流程（Qwen3-0.6B Q4_K_M，0.40 GB）：

1. 进入“下载模型”，勾选 `Qwen3-0.6B Q4_K_M`，点击“开始下载”。
2. **约 3 秒后**页面已显示“已下载”，并提供“删除”；同时 DownloadManager 实际仍在后台下载（系统下载通知在之后数分钟仍持续刷新，文件修改时间到 00:08）。
3. 此时进入本地模式并发送聊天：“hello” 生成到 512 tokens 后报 `模型没有返回可用内容`，界面回落到离线回复；再发一条 “hi”，返回了 1920 个字符的 `getgetget…` 重复乱码。
4. 下载结束后检查设备上的文件：大小 396,705,472 字节（等于期望值），但 **SHA-256 是 `56ea261262d6cde074ea0a980225a721b3642430722452a716cee0dc11dbe306`**，而 Hugging Face / hf-mirror 的 LFS 校验值是 **`ac2d97712095a558e31573f62f466a3f9d93990898b0ec79d7c974c1780d524a`**，文件尾部还是 `00` 字节。用 PC 从同一 URL 直接下载得到的大小和 SHA-256 与官方 LFS 值一致，确认不是模型源文件问题。
5. 用校验正确的 GGUF 替换文件后，同样的 Qwen3-0.6B 模型在手机上加载成功并正常回复（“你好呀！我是大肥鱼～有什么想聊的吗？”），约 2.8 秒生成；说明本地推理链路本身可用，问题出在下载完成判定。

- 原因：`LocalModelManager.modelJson()` 把“目标文件存在且长度等于期望字节数”直接算作完成（`#L304-L315`），当文件完成时甚至直接从偏好设置移除下载 ID（`#L356-L364`）；没有在存在下载 ID 时先查询 DownloadManager 状态。DownloadManager 会在下载过程中把目标文件预分配到完整长度，因此长度检查会被提前满足。下载失败/中断时，这个长度正确但数据不完整的文件也会一直显示为“已下载”。
- 位置：`LocalModelManager.java`（`#L295-L395`、`#L405-L412`、`#L472-L506`）。
- 建议：
  - 有下载记录时，先查询 `DownloadManager` 状态；只有 `STATUS_SUCCESSFUL` 才算完成；处于 RUNNING/PENDING/PAUSED 时不能当已下载，更不能允许加载；失败状态必须有明确错误提示。
  - 不要在下载完成前删除下载 ID。
  - 下载到临时名字，成功后再改名为最终文件；或在模型清单中加入 SHA-256 并在完成后做校验。
  - 加载前确保没有对应文件仍在下载；否则在真机上加载到的是预分配文件，可能得到空回复或乱码。
- 证据：`../Cache/BigFatFish_Android_v2.0-cache/device-test-evidence/model-download-ui.png`、`model-download-premature-complete.png`、`local-chat-corrupt-empty.png`、`local-chat-corrupt-download.png`、`local-chat-valid-model.png`

### 3. [高] 井字棋大肥鱼获胜后“再来一局”保持禁用（真机复现）

- 真机步骤：打开宠物页 → 井字棋 → 依次点左上、上中、左中。
- 大肥鱼依次落在中心、右上、左下，斜线获胜；页面显示“大肥鱼赢了”，但提示仍是“大肥鱼思考中…”，底部“再来一局”灰化，点击无反应。
- 与上一轮桌面测试结论一致。位置：`m-game-ttt.html`（`#L806-L868`、`#L899-L902`）。
- 证据：`../Cache/BigFatFish_Android_v2.0-cache/device-test-evidence/ttt-restart-deadlock.png`

### 4. [中] 数独连续填错两个格子时，较早的错误数字不清除（真机复现）

- 真机步骤：第 1 行第 3 格填 `9`（错误），约 0.35 秒后第 1 行第 4 格再填 `9`（错误），等待 4.5 秒。
- 结果：第 4 格被清除；第 3 格的 `9` 仍保留并标红。原因同上一轮：全局只有一个 `revertTimer`。
- 位置：`m-game-sudoku.html`（`#L927-L934`、`#L956-L965`）。
- 证据：`../Cache/BigFatFish_Android_v2.0-cache/device-test-evidence/sudoku-two-wrong.png`

### 5. [中] 悬浮宠物拖到屏幕右下角时会超出屏幕

- 真机步骤：开启“置顶悬浮”，从宠物身体处拖动到屏幕右下角；随后 `dumpsys window` 中应用悬浮窗的实际窗口框为：

```text
mFrame=[575,1685][1096,2597]    # 屏幕实际为 1096×2560
```

- 现象：悬浮宠物的底部被屏幕边缘截断，底部“点击互动 · 长按拖动”提示条只露出上半部分。窗口底部超出屏幕 37px。
- 原因方向：`clampAndUpdate()` 使用 `getResources().getDisplayMetrics()` 和 `params.x/params.y` 夹取，但实际窗口位置还受到状态栏/系统栏 inset 的影响（本机观察 `params.y` 与实际 frame top 相差 79px），没有把系统栏和导航栏计入。`FLAG_LAYOUT_NO_LIMITS` 又允许窗口越出边界。
- 位置：`PetOverlayService.java`（`#L189-L248`）。
- 建议：用 `WindowManager.getCurrentWindowMetrics()` 取得窗口可用区域，或在实际窗口 frame 上做夹取（例如用 `root.getLocationOnScreen()` / `WindowInsets`），并在拖动和保存位置时都检查。参考 PC 需求第 17 条同样要求不超出屏幕边缘。
- 证据：`../Cache/BigFatFish_Android_v2.0-cache/device-test-evidence/overlay-bottom-overflow.png`

### 6. [低] 模型下载页的保存路径显示被截断

- 真机页面文字被截成：

```text
模型保存
在：/storage/emulated/0/Android/data/com.bigfatfish.mobile/f
下载由系统管理，完成后会自动出现在本地下拉中。
```

- 实际完整路径为 `/storage/emulated/0/Android/data/com.bigfatfish.mobile/files/Download/models`，页面上后半段没有换行而直接被屏幕边缘裁掉；用户看不到 README 所说的“实际路径”。
- 位置：`bf-runtime.js` 中 `initModelDownload` 写入 `模型保存在：...` 的提示；页面 `.dl-sub` 缺少长路径换行规则。
- 建议：对该提示或路径使用 `overflow-wrap: anywhere` / `word-break: break-all`，把路径放进独立可换行的元素；或显示相对路径。
- 证据：`../Cache/BigFatFish_Android_v2.0-cache/device-test-evidence/model-download-ui.png` 顶部

### 7. [低] 离线/TTS 错误提示出现重复前缀并暴露内部路径

- MeloTTS 失败时弹两个“语音合成失败：”前缀，且直接显示 `tts/melotts`。来源是 `TtsManager.friendlyError()` 给离线错误加了“语音合成失败：”，JS `speakText()` 的 catch 又加了一次；底层路径也直接进入 `FileNotFoundException.getMessage()`。
- 建议：统一在一处加前缀，TTS 错误改成用户能理解的“梅洛语音模型缺失/损坏，请重新安装”，并在日志中保留内部详情。

## 真机验证通过的部分

- 全新安装、启动和加载 `m-pet` 页面正常；测试过程中没有 `FATAL EXCEPTION`、ANR 或 `BigFatFishJS` 错误。
- 宠物页布局、喂食/喝水/摸摸按钮正常；状态页、设置页、添加提醒页等页面正常显示和滚动。
- **Piper 语音**：第一次点“试听语音”后模型解包并播放；`AudioTrack` 状态由 `started` 变 `stopped`，日志显示生成 75,000 个采样、22,050 Hz。实际扬声器声音是否正常需要用户听感确认。
- 系统 TTS：本机 `pm query-services -a android.intent.action.TTS_SERVICE` 没有任何 TTS 引擎，点试听会提示“语音合成失败：系统没有中文语音数据”；未崩溃。因此上一份报告里的 `<queries>` 缺失问题在本机无法直接验证，**仍建议按 Android 官方要求补上 `TTS_SERVICE` 查询声明**。
- **本地模型**：手动放入校验正确的 Qwen3-0.6B Q4_K_M 后，加载耗时约数秒，聊天发送 “hello” 后正常回复；见上文。说明 llama.cpp JNI 推理与聊天模板可以工作，问题集中在下载完成判定。
- **提醒**：添加“test”工作日 09:30 循环提醒后，`dumpsys alarm` 中出现 `com.bigfatfish.mobile.action.REMINDER` 的 `RTC_WAKEUP` 闹钟；长按删除后闹钟被取消。未等到实际触发时间，因此系统通知的最终展示未验证。
- **悬浮窗**：授予 `SYSTEM_ALERT_WINDOW` appops 后点击“置顶”可启动 `PetOverlayService`（前台服务、通知频道 `bf_overlay`、悬浮窗可见）；再次关闭后服务停止、悬浮窗消失并出现“已收起悬浮宠物”。系统权限返回 `prompt` 的授权返回路径在桌面桥接测试中验证，真机上用 appops 直接授权验证了启动/停止。
- **相机扫码入口**：点击扫码框会打开 Sony 相机；按返回会回到应用并正确走取消流程。未用真实二维码验证 ZXing 解码。
- 下载模型页能列出 6 个模型、勾选汇总、开始下载并调用 DownloadManager；下载状态判定有上文问题。

## 本轮真机未覆盖

- 在线模式 / 关联电脑模式的原生 HTTP 请求（本次没有在真机上走 API Key 或局域网配对对话）。
- 真实二维码照片的 ZXing 解码（只验证了打开/取消相机）。
- 实际到达提醒时间时的系统通知展示。
- 下载 1.12 GB 及以上模型的完整流程和失败恢复。
- 系统 TTS 在装有 Google/厂商 TTS 引擎的设备上的表现。
- 屏幕锁定、进入后台、被系统回收后的恢复，以及不同 Android 版本/厂商 ROM 的兼容性。
- 用户实际听到的 TTS 音质（只能从日志和 AudioTrack 判断播放发生）。

## 本轮对手机的改动

- 安装 `BigFatFish_Android_v2.0.0.apk`；测试结束已对应用执行 `pm clear`，清除测试聊天、提醒、模型等数据，**应用本身仍保留安装**。
- 删除测试提醒；测试期间使用的悬浮窗 appops 权限和屏幕常亮设置已恢复。
- 临时推入手机的测试模型已随 `pm clear` 删除；测试用 PC 模型文件和临时服务已清理。

## 2026-12-16 下午：置顶动作与聊天附件真机验证

- 设备：Sony XQ-AT72（Xperia 1 II），Android 12（API 31），1096×2560，adb 序列号 `QV710J6E5F`。
- 被测构建：版本仍为 2.0.0（versionCode 2000000），最终 APK 为 `BigFatFish_Android_v2.0.0.apk`（SHA-256 `21B5D991B3A879BD6173374315ED9DE89C87AC55AD03691953B391F7B16CBE04`，348,481,355 字节）。
- 测试方式：adb 安装 / 启动 / 点击 / 输入 / 截图 / `uiautomator` / `dumpsys` / `logcat`，以及手机通过 `adb reverse tcp:8877 tcp:8877` 访问 PC 上的本地 OpenAI 兼容 mock 接口。

### 1. 置顶启动 / 取消置顶退出

- 宠物页点击「置顶悬浮」后，悬浮窗立即出现并进入「启动」动作；`PetActionEngine` 先播放 `启动-蓝鲸现世`（时长 10 秒），随后进入原地动作时间线。证据：`../Cache/BigFatFish_Android_v2.0-cache/device-test-evidence/overlay-start-action.png`。
- 关闭置顶后，页面控制状态立即显示为关，但悬浮窗继续播放 `退出-女仆屈膝礼仪`（10 秒）；约 11 秒后再次检查时，`PetOverlayService` 已无前台服务记录，悬浮窗窗口也已移除。证据：`../Cache/BigFatFish_Android_v2.0-cache/device-test-evidence/overlay-exit-action.png`、`../Cache/BigFatFish_Android_v2.0-cache/device-test-evidence/overlay-after-exit.png`。
- 测试期间无 `FATAL EXCEPTION` 或应用崩溃；退出动作播放期间未观察到悬浮窗异常重新出现。

### 2. 聊天输入区与快捷分析面板

- 聊天输入区右侧显示「+」「麦克风」「发送」三个按钮，截图 `../Cache/BigFatFish_Android_v2.0-cache/device-test-evidence/chat-composer-buttons.png`。
- 点击「+」后按钮切换为关闭态，面板出现「拍照分析」「图片分析」「文件分析」三项及说明「分析结果会作为一条消息发出去」，截图 `../Cache/BigFatFish_Android_v2.0-cache/device-test-evidence/chat-attach-panel.png`。
- 键盘打开时点击「+」会先失去输入框焦点、收起键盘，再展开面板；点击选择入口会启动系统相机或系统文件 / 图片选择器，不触发网页内 JS 异常。

### 3. 文件分析（原生提取）

将测试文件推入 `/sdcard/Download/bf-analysis-test/`，通过系统文件选择器选中后直接在聊天区返回分析消息。离线 / 无本地模型环境下使用离线兜底，显示提取到的内容：

- TXT：提取到「大肥鱼测试报告 / 这是文件分析的测试文本 / ModuleNotFoundError: No module named 'jieba'」。证据：`../Cache/BigFatFish_Android_v2.0-cache/device-test-evidence/chat-file-analysis.png`。
- PDF：PDFBox-Android 成功加载资源并提取文本型 PDF 的两行内容；仅含路径图形、无可提取文字的 PDF 正确显示「PDF 中没有可提取的文字（可能是扫描件）」。
- DOCX：提取标题与两段正文（含「PyTorch 未安装」），正确保留段落。
- XLSX：读取共享字符串与工作表，提取到「项目状态 / 图片分析通过 / 文件分析待验证」。
- PPTX：读取第 1 页文本框，提取到「演示文稿分析测试」及两行正文。
- 在线模式下选择 DOCX 后，mock 接口收到的用户文本包含完整提取结果；该请求未经本地模型。

### 4. 图片分析 / 拍照分析

测试使用 PC 上的临时 mock 接口（`http://127.0.0.1:8877/v1`，`deepseek-chat` 模型名，不校验 API Key），并非真实视觉模型；因此本轮验证的是图片选择、压缩、上传、模型请求组装、回复展示与历史持久化链路。

- 图片分析：通过系统图片选择器选取 1000×600 PNG，原生层输出 1000×600 JPEG（41,325 字节）并由 mock 接口成功解码；聊天区显示选中的缩略图和 mock 回复。证据：`../Cache/BigFatFish_Android_v2.0-cache/device-test-evidence/chat-image-analysis.png`。
- 拍照分析：启动 Sony 系统相机，完成一次 900×1600 JPEG 拍照（9,490 字节），返回后自动进入图片分析流程；mock 接口成功解码该图片并收到回复。证据：`../Cache/BigFatFish_Android_v2.0-cache/device-test-evidence/camera-analysis-launcher.png`；mock 请求记录 `../Cache/BigFatFish_Android_v2.0-cache/device-test-evidence/analysis-mock-requests.jsonl`。
- mock 请求日志中图片条目只记录解码结果与尺寸，不记录图片 base64；共 4 条请求（普通文本、DOCX 文件、相册图片、相机照片）。

### 5. 麦克风

- 点击麦克风按钮后，系统弹出麦克风权限请求；授权后应用调用 `SpeechRecognizer`（中文识别）。本机 `settings get secure voice_recognition_service` 指向 `com.tencent.android.qqdownloader/...SpeechService`，该服务返回错误码 `ERROR_INSUFFICIENT_PERMISSIONS`。
- 应用本身已获得 `RECORD_AUDIO` 权限，因此最终版本将提示细化为「系统语音识别服务没有麦克风权限，请在系统设置中检查语音服务」；未发生崩溃。后续版本已改为随包的本地流式语音识别，相关说明见 README 的「离线语音引擎与 MeloTTS / Piper 验证」及本地模式章节。

### 6. 测试后的设备状态

- 在线模式关闭、本地模式保持开启，API 地址恢复为 `https://api.deepseek.com/v1`，模型为 `deepseek-chat`；临时在线模式和聊天接口未保留。
- 聊天记录只保留测试前的 1 条初始问候；测试产生的文件、在线模式 / 图片消息已清理。测试文件与手机端截图已删除，临时写入的 `/data/local/tmp/bf_state_cleaned.xml` 已删除。
- 临时授予的 `RECORD_AUDIO` 权限已撤销；`stay_on_while_plugged_in` 恢复为 0，`screen_off_timeout` 恢复为 60000。
- 最终 release APK 已覆盖安装；安装后再次确认：历史仅剩初始问候，「+ / 麦克风」可见，在线模式为关，无 `debuggable` 标记。

## 2026-12-16 傍晚：权限、语音引擎、返回路径与聊天表情包

- 设备：Sony XQ-AT72（Android 12 / API 31），1096×2560，adb 序列号 `QV710J6E5F`。
- 最终 APK：`BigFatFish_Android_v2.0.0.apk`，版本仍为 2.0.0，SHA-256
  `6DDF55C7F9B34860CCFF81F79810B14487D598DF62062F12CDCAFE43EE741D8E`，356,272,876 字节
  （约 339.8 MB）。

### 1. 设备权限

- 相机：从聊天「+ → 拍照分析」触发 `CAMERA` 权限请求，系统出现
  「大肥鱼需要使用摄像头权限…」弹窗；允许后进入 Sony 系统相机。证据：
  `../Cache/BigFatFish_Android_v2.0-cache/device-test-evidence/camera-permission-prompt.png`。
- 图片 / 文件：Android 12 使用 `READ_EXTERNAL_STORAGE`。从「文件分析」触发时出现
  「允许当前应用访问您设备上的照片、媒体内容和文件吗？」弹窗；允许后进入系统文件
  选择器。图片选择走同一 Android 12 权限路径。证据：
  `../Cache/BigFatFish_Android_v2.0-cache/device-test-evidence/storage-permission-prompt.png`。
- 麦克风：首次点击聊天麦克风出现系统麦克风权限弹窗；允许后仍因本机系统语音识别
  服务（腾讯 SpeechService）返回权限错误而无法转写，提示内容与上一轮一致。证据：
  `../Cache/BigFatFish_Android_v2.0-cache/device-test-evidence/microphone-permission-prompt.png`。
- 通知：清单声明 `POST_NOTIFICATIONS`，添加提醒的 JS 流程调用
  `requestNotificationPermission()`（桌面原生桥接回归确认调用 1 次）；本机已存在
  `bf_reminders` 通知渠道且应用通知默认允许。Android 12 不提供通知运行时弹窗；
  API 33+ 的运行时弹窗路径因测试机为 API 31 未直接覆盖。
- Android 13+ 的 `READ_MEDIA_IMAGES` / `READ_MEDIA_VISUAL_USER_SELECTED` 代码路径，
  以及文件使用系统文件管理器逐文件授权的路径，已写入代码与清单，但未能在本机
  API 31 设备上直接触发对应系统版本弹窗。
- 语音输入的系统语音识别（ASR，用于麦克风转文字）按需求保留；本次移除的是系统
  TTS（朗读）引擎。

### 2. 语音引擎

- 设置 → 宠物语音的下拉菜单实际只显示「Piper 语音」「MeloTTS」两项；无「系统语音」
  或「CosyVoice2」。证据：`../Cache/BigFatFish_Android_v2.0-cache/device-test-evidence/voice-engine-options.png`。
- `TtsManager.java` 中的 `TextToSpeech`、`UtteranceProgressListener` 及系统 TTS 字段、
  初始化、播放、回调方法已删除；Piper/MeloTTS 仍由 sherpa-onnx 在本地合成。
- 旧状态中的 `voice.engine = "system"` 在加载时迁移为 `piper`；Piper/MeloTTS 之间的
  选择和试听在桌面回归中通过。

### 3. 「署名与许可」返回路径

- 设置 → 署名与许可 → 点页面左上返回，回到「设置」页面而不是「关于」。
  真机确认；桌面回归 27 项中也覆盖了 settings → license → settings。

### 4. 聊天表情包

- 设置首页新增「聊天表情包」开关，默认开启；真机切换关闭/开启时显示对应 toast，并
  能持久保存。证据：`../Cache/BigFatFish_Android_v2.0-cache/device-test-evidence/settings-chat-stickers-device.png`、
  `../Cache/BigFatFish_Android_v2.0-cache/device-test-evidence/settings-chat-stickers-off.png`。
- 开启后第一次普通聊天（离线宠物模式）回复后自动发送一张表情图，独立显示在聊天中；
  真机截图：`../Cache/BigFatFish_Android_v2.0-cache/device-test-evidence/chat-sticker-device.png`。
- 打包资源只来自 PC `SysAtlas/表情图/其他`：当前 9 张，其中 8 张静态 PNG、1 张
  120 帧动态 WebP；包含文件名带 `2026-12-15` 的较新图片。APK 中 `assets/chat_stickers/`
  恰好有 9 个文件。其他分类（开心/难过/生气/害羞/惊讶/困倦/好奇）未进入 APK。
- `tools/build_chat_stickers.py` 在 `build_android_assets.py` 中自动运行；模拟向「其他」
  目录新增图片后重新生成，清单从 2 张变为 3 张，新增文件被自动识别。动态 WebP
  由同名 JSON 元数据切帧生成可供 WebView 播放的动画 WebP。
- 桌面自动化测试确认：关闭时不发送；开启时按规则补发；不会产生连续两张宠物图片；
  相邻表情 ID 不重复；重新加载后开关状态保留。普通文本回复后的表情发送与角色/语音
  不冲突。

### 5. 测试与清理

- 最终构建后的桌面回归全部通过：新增专项 **27/27**、宠物动作 **32/32**、功能
  **48/48**、网络 **22/22**、聊天附件 **26/26**、原生桥接 **11/11**。
- 新增专项报告：`../Cache/BigFatFish_Android_v2.0-cache/device-test-evidence/mobile-improvements-report.json`；最新的
  `pet-actions-report.json` 与 `chat-attachments-report.json` 已更新。
- 测试结束后：聊天记录只保留原有一条初始问候；相机、存储、麦克风权限均已撤销；
  测试产生的截图和文件夹已删除；`stay_on_while_plugged_in` 恢复为 0，
  `screen_off_timeout` 恢复为 60000；最终 release APK 已覆盖安装。
