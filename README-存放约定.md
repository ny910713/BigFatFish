# 大肥鱼 · 版本记录存放约定

## 这是哪里

2.0 版本更新文档的唯一存放位置。

```text
E:\Program\PetProgram\版本记录\
```

## 文件命名

| 平台 | 文件名 | 版本号来源 |
|---|---|---|
| PC | `PC发布说明-v{主}.{次}.{修订}.txt` | `E:\Program\DSH\BigFatFish\app\paths.py` 的 `APP_VERSION` |
| Android（移动端） | `An发布说明-v{主}.{次}.{修订}.txt` | `E:\Program\PetProgram\BigFatFish_Android_v2.0\android\VERSION.json` 的 `versionName` |

- 前缀固定为 `PC` 或 `An`；版本号前带小写 `v`。
- 两端版本号分别维护，可以不同；文件名里的版本号跟随各端当前版本。
- 例如 PC v2.0.1 → `PC发布说明-v2.0.1.txt`；Android v2.0.1 → `An发布说明-v2.0.1.txt`。
- 发布说明写清楚新增、修复、行为变化和必要的兼容说明；不要只写“优化体验”。

## 自动生成和维护

1. PC：`tools\bump_patch_version.py` 更新版本时，以及 PC 发布构建收尾时，都会确保生成 `PC发布说明-v<版本号>.txt`。
2. Android：`tools\android_version.py bump-patch --confirm` 更新版本时，以及成功运行 `tools\build_android.ps1` 打包时，都会确保生成 `An发布说明-v<版本号>.txt`。
3. 文件不存在时会先生成占位说明；正式发布前需要把本版本的实际修改内容补全到对应文件。已有文件内容不会被自动覆盖。
4. 2.0 早期不带平台前缀的 `发布说明-v2.0.0.txt`、`发布说明-v2.0.1.txt` 已迁移为 PC 端命名；后续不再使用不带前缀的文件名。
5. 历史 1.x 的 `Big fat fish-版本记录*.txt` 不再新增或改写。

## 版本号规则

- 修订号（Z）：修 bug；次版本号（Y）：加功能；主版本号（X）：不兼容改动。
- 排序按数字，不按字符串：`v1.2.10` 在 `v1.2.9` 之后。

## 不要放程序文件

这里只放文档，不放素材、工具、源码。

## 发布前检查

- PC 已有与 `APP_VERSION` 对应的 `PC发布说明-v<版本号>.txt`。
- Android 已有与 `versionName` 对应的 `An发布说明-v<版本号>.txt`。
- 两份说明的版本号分别和各自工程的版本号一致。
