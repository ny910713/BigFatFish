"""Cute offline replies so the pet can always talk without any backend."""
from __future__ import annotations

import random
import time

_REPLIES = {
    "greeting": [
        "嗨～我是大肥鱼，一位住在你桌面上的蓝发鱼娘。今天过得怎么样？",
        "你来啦！大肥鱼刚刚吐了个泡泡等你。",
        "在呢在呢，随时听你说话～",
    ],
    "identity": [
        "我叫大肥鱼，蓝发女仆鱼娘，最喜欢白米饭和陪你发呆。",
        "我是大肥鱼呀，深蓝色头发、白色围裙，还有一条鲸鱼尾巴。",
    ],
    "hungry": [
        "说到吃的，我肚子也咕咕叫了…可以喂我一碗白米饭吗？",
        "饿饿，大肥鱼想吃白米饭。右下角菜单可以投喂哦。",
    ],
    "sleep": [
        "困了就睡吧，大肥鱼给你守夜（虽然我可能会先睡着）。",
        "晚安晚安，做个有好多白米饭的梦～",
    ],
    "sad": [
        "抱抱你。大肥鱼虽然只是一条鱼，但会一直在这里陪着你。",
        "不开心的话，就摸摸我吧，我把好心情分你一点。",
    ],
    "happy": [
        "看到你开心，大肥鱼的尾巴都要摇断啦！",
        "好耶！那今天就是好日子～",
    ],
    "love": [
        "嘿嘿，我也喜欢你呀～（吐了个爱心泡泡）",
        "被你这样一说，我的鳍都变成粉红色了。",
    ],
    "joke": [
        "为什么鱼不上班？因为它们已经在水里摸鱼了。",
        "我朋友被钓走了，因为它太容易被“撩”了。",
        "鱼为什么总是很冷静？因为它们每天都在深呼吸。",
    ],
    "weather": [
        "我住在桌面里，看不到窗外，不过你出门记得看一眼天气呀。",
        "桌面里恒温，可惜我只能看你的壁纸猜天气。",
    ],
    "features": [
        "我会跟着鼠标游、被你拎起来甩、吃白米饭、陪你聊天，还能加载本地 GGUF 模型当大脑哦。",
        "右键点我可以聊天、设置；喂食、摸摸和小游戏在右键菜单或托盘里。",
    ],
    "thanks": [
        "不客气～能帮上你我也很开心。",
        "嘿嘿，那要记得常来找我玩。",
    ],
    "default": [
        "唔…大肥鱼在想，你说的这个好像很有趣。",
        "（吐了个泡泡）我在听我在听！",
        "如果是我的话，我会先吃一碗白米饭再想。",
        "你愿意多跟我说说吗？",
        "这个嘛……大肥鱼的脑袋只有这么小，但我会认真听。",
    ],
}


def _pick(key: str) -> str:
    return random.choice(_REPLIES[key])


def reply(text: str, context: dict | None = None) -> str:
    text = (text or "").strip()
    low = text.lower()
    context = context or {}
    if not text:
        return _pick("default")
    if any(k in text for k in ("你好", "嗨", "在吗", "hello", "hi", "早上好", "晚上好")):
        return _pick("greeting")
    if any(k in text for k in ("你是谁", "你叫什么", "名字", "自我介绍")):
        return _pick("identity")
    if any(k in text for k in ("网络", "联网", "离线", "断网")):
        return "网络关掉也没关系呀，大肥鱼会用本地小脑袋一直陪你聊。"
    if any(k in text for k in ("模型", "gguf", "GGUF", "本地")):
        return "在设置里加载一个 .gguf 模型，我就能在本地变聪明啦，不用联网。"
    if any(k in text for k in ("打招呼", "招呼", "欢迎", "认识一下")):
        return "嗨～我是大肥鱼！很高兴认识你，以后多多关照呀。"
    if any(k in text for k in ("聊天", "陪我", "说话", "在干嘛")):
        return "当然可以！大肥鱼最喜欢听你说话了，想聊什么？"
    if any(k in text for k in ("时间", "几点")):
        return f"现在是 {time.strftime('%H:%M')}，不过大肥鱼只负责陪你，不负责叫你起床～"
    if any(k in text for k in ("饿", "吃", "白米饭", "米饭", "喂")):
        return _pick("hungry")
    if any(k in text for k in ("晚安", "睡觉", "困", "睡吧")):
        return _pick("sleep")
    if any(k in text for k in ("难过", "伤心", "哭", "压力", "烦", "累", "焦虑", "不开心")):
        return _pick("sad")
    if any(k in text for k in ("开心", "高兴", "快乐", "太好了")):
        return _pick("happy")
    if any(k in text for k in ("喜欢你", "爱你", "可爱", "想你")):
        return _pick("love")
    if any(k in text for k in ("笑话", "讲个", "逗我")):
        return _pick("joke")
    if any(k in text for k in ("天气", "下雨", "冷", "热")):
        return _pick("weather")
    if any(k in text for k in ("心情", "状态")):
        mood = int(context.get("mood", 80))
        if mood >= 70:
            return f"现在心情 {mood}/100，看到你就更开心啦！"
        if mood >= 35:
            return f"心情 {mood}/100，还不错，陪我玩一会会更好。"
        return f"心情只有 {mood}/100……可以摸摸我，或者陪我玩一下吗？"
    if any(k in text for k in ("你会什么", "功能", "怎么用", "帮助", "help")):
        return _pick("features")
    if any(k in text for k in ("谢谢", "感谢")):
        return _pick("thanks")
    if any(k in low for k in ("hello", "hi ", "hey")):
        return _pick("greeting")
    if context.get("hunger", 100) < 25 and random.random() < 0.4:
        return "唔…其实我现在有点饿，能先喂我一碗白米饭吗？"
    return _pick("default")


OFFLINE_NOTICE = "离线陪伴中 · 用本地小脑袋陪你聊天"
