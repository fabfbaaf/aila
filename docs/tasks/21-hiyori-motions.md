# 21 日和的表情、动作和口型对上她的标签

## 背景

默认形象换成了 Live2D 的日和（`aila-desktop/scripts/setup-live2d.mjs` 下载，`src/renderer/src/avatar/Live2DAvatar.ts` 加载）。她说话时带的标签（`[happy]` `[sad]` `[surprised]` `[relaxed]` `[neutral]` 表情，`[nod]` `[shake]` `[tilt]` `[think]` `[bow]` `[wave]` 动作，见 `aila-ai/app/persona.py`）原来是给 VRM 形象设计的。在日和身上：

- 表情靠标准参数（`avatar/live2dParams.ts`），日和没有表情文件，开心、难过的区别不明显
- 挥手、伸懒腰这些只有头和表情的动作（日和没有手臂参数），`[wave]` 从模型自带的动作里随便挑一个播
- 口型跟着语音的音量开合，没在真机上看过对不对得上

## 要做的

1. 先跑 `npm.cmd run setup:live2d -- --accept-license` 装上日和（用户已经同意过 Live2D 的许可，见 `aila-desktop/README.md`「Live2D 模型」），读她的 `Hiyori.model3.json`、动作文件，列出她有哪些参数和动作
2. **表情**：给日和一张表情表：每个表情标签调哪些参数（眉、眼、嘴角、脸红……）、调多少，写成数据加纯函数（照 `live2dParams.ts`），别的 Live2D 模型照旧用标准参数
3. **动作**：每个动作标签对上日和自带的哪个动作（或者用参数做的点头、摇头、歪头），挑不出合适的就用参数做，不要随便播一个
4. **口型**：语音播放时的口型开合，节奏和幅度调到看着顺（开太大、闭不上、延迟都算问题）
5. 表情表和动作表只给日和用：认的是 `BUNDLED_LIVE2D`（`shared/model.ts`）那个模型，不改它的设计（Live2D 对日和的单独条款：不改角色设计）

## 不要改

- 日和的模型文件（只读，不改不重新导出）
- VRM 形象的表情和动作

## 验收

- 单测：表情表、动作表的纯函数
- 真机：在桌面上让她把每个表情、每个动作做一遍，口型配一段语音，录屏或截图放进分支说明，写清楚哪些满意、哪些还不行
- `AGENTS.md` 里的测试全过
