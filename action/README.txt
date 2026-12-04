大肥鱼 · 用户扩展动作目录
========================================

这里只放用户新增/替换的动作。程序内置动作位于 SysAtlas/默认动作。

动作格式：action/<分类>/<动作名>.webp + <动作名>.json。
WebP 为行优先精灵表；JSON 保存 FrameWidth/FrameHeight/Columns/Rows/FrameCount/SampleFps、role、loop。
actions.json 是总清单。

role 可用值：idle、click、reaction、reminder、start、exit、eat、drink、drag。

转帧工具
========================================
转帧工具已移出主程序，位置：
  E:\Program\Webm转帧工具\启动转帧工具.bat
  E:\Program\Webm转帧工具\WebMToPNG\WebMToPNG.exe
启动器需要管理员权限，并会自动把当前 action 目录作为 --action-dir。
支持：WebM→PNG、WebP精灵表→PNG、PNG动作文件夹→WebP+JSON、PNG动作文件夹→WebM。
转换器启动时会重新扫描此目录下的动作分类。
