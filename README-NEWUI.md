# 大肥鱼 · 合并版（BigFatFish）

本目录由原来的 NewUI 成品和源码备份合并而成，目录名统一为 `BigFatFish`。

- 成品入口：`BigFatFish.exe`
- 启动器：`启动大肥鱼.bat`
- 源码入口：`main.py`，源码包在 `app\`
- 依赖与构建工具：`vendor\`、`tools\`
- 版本记录：`E:\Program\大肥鱼 BigFatFish\版本记录\`（主程序目录之外）
- 模型：`models\`（配置中的模型路径已同步到本目录）
- 资源：`SysAtlas\`、`action\`、`runtime\`
- 表情包源文件：`SysAtlas\素材源\`；打包/部署工具：`tools\表情包工具\`
- 用户数据：`%APPDATA%\BlueFishPet`（不在程序目录内）

## 启动

- 双击 `启动大肥鱼.bat`，或直接运行 `BigFatFish.exe`。
- 程序默认以管理员身份运行，启动时会弹出 UAC 提示，请选择“是”。
- 首次运行如果被 SmartScreen 拦截，选择“更多信息 → 仍要运行”。

## 说明

- 当前成品包含最新表情包资源和上传/文档读取修复，版本 **v1.5.5**。
- 源码与成品放在同一目录，便于继续修改和重新打包。
- 请整体移动本目录，不要只复制 `BigFatFish.exe`。
