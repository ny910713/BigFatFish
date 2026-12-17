# 大肥鱼 UI 设计规范（v2.0 起）

> 设计来源：`design/UI/tokens.css` + 各 PC 设计帧（desktop / chat / settings / game / wechat）。
> 代码入口：`app/theme_light.py`（token）与 `app/ui_kit.py`（组件）。
>
> **新增或修改界面时，先看本文档，再直接复用 `app/ui_kit.py` 的组件。**
> 禁止在窗口代码里手写十六进制颜色、字号和按钮样式。

## 1. 设计 token

所有颜色/圆角/字号都从 `app/theme_light.py` 的 `LightTheme` 读取，窗口内写
`from .theme_light import LightTheme; theme = LightTheme()`（或直接用 `ui_kit.theme`）。

| token | 值 | 用途 |
|---|---|---|
| `BG` | `#F5F7FB` | 窗口/页面底色 |
| `BG_SOFT` | `#EDF2F9` | 次级底、输入区底、代码块底 |
| `PANEL` | `#FFFFFF` | 卡片、面板、输入框 |
| `PANEL_2` | `#F8FAFD` | 卡片内浅底、hover 底 |
| `BORDER` | `#E2E8F0` | 1px 分割线/卡片边框 |
| `LINE_STRONG` | `#CBD5E1` | 强调边框、滑杆轨道 |
| `TEXT` | `#0F172A` | 正文/标题 |
| `MUTED` | `#55657D` | 说明、次要文字 |
| `ACCENT` | `#2457F5` | 主色：主按钮、选中、链接、滑杆 |
| `ACCENT_DEEP` | `#1D46C8` | 主色 hover/按下 |
| `ACCENT_SOFT` | `#EDF2FF` | 主色浅底（选中标签、浅底按钮） |
| `ACCENT_2` | `#0F8F8E` | 次要强调（继续、聆听等） |
| `DANGER` | `#D64545` | 危险/失败/退出 |
| `DANGER_SOFT` | `#FEF2F2` | 危险浅底 |
| `WARNING` | `#B7791F` | 警告文案 |
| `WARNING_SOFT` | `#FDF3E3` | 警告浅底条 |
| `SUCCESS` | `#16876B` | 成功/已就绪 |
| `SUCCESS_SOFT` | `#E3F4EE` | 成功浅底徽标 |
| `MOOD` | `#F5A623` | 心情条/心情数值专用橙 |

深色只用于两种场景：桌宠本体的透明窗口（`app/theme.py`）和屏幕遮罩
（截图框选/微信窗口选择）；所有 Tk 窗口一律浅色。

## 2. 字体与字阶

统一字体：`Microsoft YaHei UI`（`theme.FONT_FAMILY`），等宽信息用
`ui_kit.mono_font()`。

| 角色 | 代码 | 用途 |
|---|---|---|
| page | `font("page")` 17px | 设置页/弹窗大标题 |
| h1 | `font("h1")` 14px | 卡片标题、结果标题 |
| h2 | `font("h2")` 14px | 卡片内标题 |
| title | `font("title")` 12px | 行标题/按钮组标题 |
| body | `font("body")` 12px | 正文、按钮 |
| small | `font("small")` 10px | 说明、副标题、hint |
| tiny | `font("tiny")` 9px | 徽标、脚注 |

字号单位是 **设计稿 CSS px**（`ui_kit` 内部用 Tk 负数字号 = 像素，保证与设计稿
逐像素对应；旧版正数 point 会把 17pt 渲染成约 23px，已不再使用）。
字重只使用 normal / bold；「强调」优先用颜色，不要滥用加粗。

## 3. 间距与圆角

- 间距阶梯：4 / 6 / 8 / 10 / 12 / 14 / 16 / 18（`theme.SPACE_*`，`ui_kit.SPACE`）。
- 页面左右留白 26；卡片内边距 14–16；卡片间距 12。
- 圆角：`RADIUS_SM=6`（按钮/输入框/小徽标）、`RADIUS=8`（卡片/气泡）、
  `RADIUS_LG=16`（大卡片/弹窗），胶囊开关为全圆角。
- Tk 没有原生圆角：按钮/开关/滑杆/徽标/复选框由 `ui_kit` 用 Canvas 自绘；
  `tk.Frame` 卡片使用 1px `highlight` 边框。

## 4. 组件规范

### 4.1 按钮 `ui_kit.Button`

| kind | 外观 | 用途 |
|---|---|---|
| `primary` | 主色实心 + 白字（32px 高） | 每屏唯一主操作（保存、添加、切换并重载） |
| `secondary` | 白底 + 1px 边框 + 正文色（32px 高，小号 28px） | 常规操作（浏览、清空、测试连接） |
| `soft` | 主色浅底 + 主色字 | 次强调（行内操作、继续） |
| `teal` | 青绿浅底 + 青绿字（hover 青绿实心） | 设计稿 --accent 场景：猜一猜、继续 |
| `ghost` | 无底色，hover 出现浅底 | 弱操作（取消、更多） |
| `danger` | 白底 + 红字红边 | 危险但需确认（直接发送、解除关联） |
| `danger_solid` | 红色实心 | 不可逆操作（退出、删除） |
| `icon` | 无底，28×28 | 关闭、更多、图标按钮 |

规则：一屏最多一个 `primary`；`danger`/`danger_solid` 只用于会破坏数据的操作；
所有按钮统一 hover/按下/禁用反馈（由组件内置）。不要用 `tk.Button` 直接配
`bg/fg` 画按钮。

### 4.2 开关与选择

- `ui_kit.Switch`：34×19 胶囊，主色=开、`SWITCH_OFF`=关，点击即切换；
  与 `tk.BooleanVar` 双向绑定，禁调用 `set_enabled(False)`。
- `ui_kit.Checkbox`：16px 圆角复选，用于多选项/菜单开关。
- `ui_kit.Slider`：4px 轨道 + 主色填充 + 白底主色描边滑块；数值显示放在右侧
  或上方，格式「当前值 MB / 上限」。
- `ui_kit.Select`：白底细边框下拉，点击整行弹出列表；用于 GPU/时间/音色等枚举值。

### 4.3 卡片 / 标题 / 说明

- `ui_kit.card(parent)`：白色卡片 + 1px 边框 + 内边距，页面内容都放进卡片。
- `ui_kit.page_header(parent, "页面标题", "副标题")`：设置页/长弹窗标题区。
- `ui_kit.section_title(parent, "小标题", "说明")`：卡片内分组标题。
- `ui_kit.note(parent, text, tone="plain"|"warn"|"danger"|"success"|"accent")`：
  说明/警告条（浅底 + 语义色文字 + 8pt）。
- `ui_kit.divider(parent)`：1px 分割线，`pady=(8, 6)`。

### 4.4 徽标与状态

`ui_kit.Badge(text, tone=...)`：圆角 soft 底色 + 语义色文字，18px 高。
状态语义统一：

| 状态 | tone | 文案示例 |
|---|---|---|
| 未部署/未启用 | neutral | 未部署 / 未启动 |
| 进行中 | accent | 部署中 68% / 加载中 40% |
| 就绪/成功 | success | 已就绪 |
| 警告 | warning | 偏紧 / 显存不足 |
| 错误 | danger | 出错 |
| 跟随/次要 | teal | 跟随 GPU / 当前显示卡 |

### 4.5 输入与对话框

- 输入框统一 `ui_kit.input_entry(parent, textvariable, ...)`：白底 + 1px
  边框，焦点主色边。
- 弹窗统一 `ui_kit.Dialog(parent, title, width=560)`：浅色背景、居中、模态、
  底部按钮区（左取消右主操作），`Escape` 关闭；正文放在 `dlg.body`。
  弹窗标题由系统标题栏承担（`window.title(...)`）；复杂弹窗（如切换显卡）可在
  `dlg.body` 顶部用 `ui_kit.page_header` 再加窗内标题与右上「取消」。
- 系统原生标题栏：所有窗口调用 `ui_kit.apply_window(win)`，使用浅色标题栏
  （Windows 11 上标题栏颜色与 `BG` 一致，圆角由系统绘制）。
- **设置窗口**使用设计稿的自绘窗口栏：`960×740` 固定窗口、无系统边框、
  42px 白色标题栏（左「设置」，右 — / ×）、拖拽标题栏移动、圆角窗口区域；
  侧栏 178px（`PANEL_2` 底、14px 线性图标、35px 导航项、选中 `ACCENT_SOFT` 药丸）、
  内容区白底 + 固定 72px 页头。其它窗口（聊天/微信/小游戏）使用同一套
  token/组件，标题栏为系统浅色标题栏。
- 设置窗口按更新后的设计稿补上 **1px `LINE_STRONG` 外框 + 多层柔和投影**：
  外框由窗口内 1px 包边实现；阴影由 `app/window_shadow.py` 的
  `WindowShadow` 分层窗口绘制（不抢焦点、不占任务栏、跟随移动/最小化）。
- 桌面宠物气泡的尾巴尖对齐**宠物可见头顶**（约 2–3px），不能按动作素材的
  透明画布边界定位（`renderer.compose` 用当前帧 alpha bbox 计算可见头顶）。
- 设置窗口侧栏结构：顶部圆形头像 + 名字/身份，底部 `v2.0.0` / `LOCAL` 两行。
- 卡片：白底 + 1px 边框；带卡片头时头部 42px、底部 1px 分隔线横贯卡片，
  正文内边距 14px。概览页按钮使用 4 列等宽网格（3 个操作按钮占 3 列，
  情绪 4+3、互动 4+2）。
- 原生 `tkinter.messagebox` 只用于系统级确认/错误；有设计要求的交互请用
  `ui_kit.Dialog` 自绘。

### 4.6 菜单

右键菜单由 `app/webview_pet_menu.py` 生成、在 `webui/pet-menu.html` 中渲染：
白底卡片、1px 边框、设计稿行高、悬停底色、危险项 danger 色与分隔线。
浮动托盘按钮由 `app/webview_tray.py` 与 `webui/tray-live.html` 负责；不再保留
Tk 右键菜单或 Tk 浮动托盘。

## 5. 交互反馈

- hover：背景 `HOVER_SOFT` / `MENU_HOVER`；按下 `PRESSED_SOFT`；禁用 `MUTED` 文字。
- 可点击控件 `cursor="hand2"`；只读/禁用 `arrow`。
- 焦点：输入框/下拉使用主色 1px 边框；按钮使用系统 focus 时不额外画环。
- 动画不是必须；Tk 端只保留必要的状态切换（如开关滑块、按钮按下）。

## 6. 新增界面的检查清单

1. 颜色是否全部来自 `LightTheme`？搜索 `#[0-9A-Fa-f]{6}` 应只出现在主题文件。
2. 字体是否用 `ui_kit.font(role)`，没有散落的 `font=(...,12)`？
3. 按钮是否使用 `ui_kit.Button` 且层级正确（一屏一个 primary）？
4. 开关/滑杆/复选框/徽标是否复用 `ui_kit` 组件？
5. 弹窗是否使用 `ui_kit.Dialog` 或至少 `apply_window()`？
6. 是否保持原有中文文案、快捷键和功能行为？
7. 是否在浅色/深色桌面、125%/150% 缩放下检查过不遮挡、不溢出？
8. 是否运行了 `python -m py_compile app\*.py` 与相关冒烟脚本？
9. 是否运行了 `python tools\check_ui_style.py`（硬编码颜色 / 裸按钮 / 散落字体的自动检查，
   应输出 `UI style check OK`）？

### 已登记的小例外

- `app/mini_games.py` 的扫雷旗子使用 `Segoe UI Emoji` 图标字体；该文件现在只作为
  WebView2 小游戏的隐藏数据逻辑，不创建可见窗口。
- 截图框选/微信选窗的深色蒙版是设计稿要求的功能性遮罩，颜色来自
  `theme.OVERLAY_MASK` / `OVERLAY_TEXT`。

## 7. 代码示例

```python
from . import ui_kit
from .theme_light import LightTheme

theme = LightTheme()

def build_page(parent):
    ui_kit.page_header(parent, "模型服务", "人设、模式控制、在线模式、本地模式、本地服务、关联手机")

    card = ui_kit.card(parent)
    card.pack(fill="x", padx=26, pady=(0, 12))

    ui_kit.section_title(card, "本地服务", "按需加载本地服务")
    row = tk.Frame(card, bg=theme.PANEL)
    row.pack(fill="x", pady=(6, 0))
    ui_kit.label(row, "语音合成", role="title").pack(side="left")
    ui_kit.Badge(row, "已就绪", tone="success", bg=theme.PANEL).pack(side="right")
    ui_kit.note(card, "切换显卡会自动停止并重载服务。", tone="warn")

    footer = tk.Frame(card, bg=theme.PANEL)
    footer.pack(fill="x", pady=(10, 0))
    ui_kit.Button(footer, "取消", kind="ghost", bg=theme.PANEL).pack(side="right", padx=(8, 0))
    ui_kit.Button(footer, "保存", kind="primary", bg=theme.PANEL).pack(side="right")
```
