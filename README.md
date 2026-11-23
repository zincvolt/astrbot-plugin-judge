# astrbot-plugin-judge

判官插件（群聊选择性接话），用于 [AstrBot](https://github.com/AstrBotDevs/AstrBot)。

让机器人像群友一样——**该说才说，看不懂装死**，而不是有问必答的客服。群里每句话先过一个判官（本地 1.7B 小模型或第三方 API），决定要不要开口。

## 主要功能

- **双后端**：本地模式走 `data/judge.json` + 本地 1.7B；第三方模式走 `data/judge_api.json` + API（密钥/额度独立），按主模型 provider 自动切换。
- **话段聚合**：一句话拆成两三句发，等这一口气说完（`burst_settle`）再判一次，不重复不漏。
- **在途硬锁**：回复生成/分段发送期间，连 @ 和唤醒前缀都挡掉，发完立刻放开，杜绝双发。
- **看不懂追上下文**：判官回 `?` 时取更早的记录重判一次；仍看不懂默认沉默（可选 `ask` 让主模型追问）。
- **额度短路**：主对话额度耗尽时判官跳过判定，不花判官 token；召唤词直通不受影响。
- **召唤词 / @ 直通**：明确叫它的话不经过概率闸。
- **私聊短路**：判官链对私聊第一行就返回 False；私聊的连发等待由 `astrbot-plugin-private-settle` 负责。

## 安装

把本仓库整个目录放进 AstrBot 的 `data/plugins/`，重启 AstrBot。建议先装 [astrbot-plugin-access](https://github.com/zincvolt/astrbot-plugin-access)：它负责权限闸门和 handler 分档，本插件的 `on_message` 依赖它的 `JUDGE_BAND` 末档来保持与复读机等纯监听的正确顺序（复读命中时不该再主动回复）。

## 配置

- `data/judge.json`：本地判官 prompt、summon、规则。
- `data/judge_api.json`：第三方判官配置、话段聚合、追文、用量账本。
- `data/api_mode.json` / `cmd_config.json`：模式与额度（由 apimode 插件 / WebUI 维护，本插件只读）。

配置可由 [整套方案主仓库](https://github.com/zincvolt/QQNTbotBUTafter261101) 的控制台（6190）「判官」页在线编辑。

## 出处

本插件 2026-11-23 从 AstrBot 内置星 `astrbot` 的 `group_chat_context.py` 拆出，判定核心与拆分前逐字节一致，4 个钩子的函数体照搬，仅用 `priority=-1` + access `JUDGE_BAND` 锁定原有执行顺序——行为逐行不变。拆分动机：内置星会随 AstrBot 升级被覆盖，拆成插件后判官代码不再受升级影响。

文档与完整接口说明见主仓库 `docs/plugins/judge.md`。

## 更新记录

- **1.0.1**：读图 provider 改为只在「启用中」的 provider 里查找（`_find_enabled_provider`）。原来用 `context.get_provider_by_id()`，配置指向已停用的本地 VL 时每张图都会刷一条 `WARN: Provider xxx was not found` + 一条 ERROR；现在静默降级成 `[Image]`。
- **1.0.0**：从内置星拆出，行为逐行不变。
