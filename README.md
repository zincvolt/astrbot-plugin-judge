# astrbot-plugin-judge

判官插件（群聊选择性接话），用于 [AstrBot](https://github.com/AstrBotDevs/AstrBot)。

让机器人像群友一样——**该说才说，看不懂装死**，而不是有问必答的客服。群里每句话先过一个判官（本地 1.7B 小模型或第三方 API），决定要不要开口。

## 主要功能

- **门口两道闸**：`group_allowed` 先按白名单短线（不在名单的群一条都不判，省 token）；`chat_enabled` 管 access 的「主动冒泡」——关掉的群只剩斜线指令，@ 也不接。
- **连续时间线**：判官读自己维护的 `_timeline`（群消息 + 它自己说过的话，每群 60 条），不再读「还没喂给主模型」的队列，所以回复之后上下文不会被切断。
- **人格自动注入**：只读 `data/persona.json`（唯一真相，无内置默认值），判官按人设判断该不该开口。
- **双后端**：本地模式走 `data/judge.json` + 本地 1.7B；第三方模式走 `data/judge_api.json` + API（密钥/额度独立），按主模型 provider 自动切换。两条链路都读时间线。
- **主模型上下文注入**：把同一段群聊追加到 `req.system_prompt` 末尾（system 消息不落历史，工具循环里不会重复拼），否则主模型只有「点名它的那几句」，会拿几小时前的话题硬答。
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
- `data/judge_api.json`：第三方判官配置、话段聚合、追文、人格注入、上下文注入、用量账本。

关键项（都能在控制台「判官」页调，保存后下一条群消息生效，不用重启）：

| 项 | 默认 | 说明 |
|---|---|---|
| `recent_max` | 12 | 判官视野条数（1–30） |
| `recent_chars` | 250 | 每行截断字数（20–400） |
| `persona_inject` | true | 是否把 `persona.json` 注入判官提示词 |
| `persona_max_chars` | 400 | 人格截断字数，0 = 整份（上限 2000） |
| `include_last_bot` | true | 是否把「它刚说的一句」放进提示词 |
| `context_inject` | true | 同一段群聊是否也注入主模型 |

- `data/api_mode.json` / `cmd_config.json`：模式与额度（由 apimode 插件 / WebUI 维护，本插件只读）。

配置可由 [整套方案主仓库](https://github.com/zincvolt/QQNTbotBUTafter261101) 的控制台（6190）「判官」页在线编辑。

## 依赖的外部状态

- `data/persona.json`：人格唯一真相，本插件只读，读不到就按「无人设」判断（不会用内置默认值替用户做决定）。
- `cmd_config.json` 的 `platform_settings.id_whitelist`：群白名单，与 AstrBot `whitelist_check` 同口径，**不给管理员豁免**。
- `data/plugins/astrbot_plugin_access/group_flags.json` 的 `auto_chat`：群接话总闸，文件不存在时按开处理。


## 出处

本插件 2026-11-23 从 AstrBot 内置星 `astrbot` 的 `group_chat_context.py` 拆出，判定核心与拆分前逐字节一致，4 个钩子的函数体照搬，仅用 `priority=-1` + access `JUDGE_BAND` 锁定原有执行顺序——行为逐行不变。拆分动机：内置星会随 AstrBot 升级被覆盖，拆成插件后判官代码不再受升级影响。

文档与完整接口说明见主仓库 `docs/plugins/judge.md`。

## 更新记录

- **1.1.4**：门口两道闸。`group_allowed` 白名单前置（不在名单的群一条都不判、连时间线都不记；不给管理员豁免，群级结论不因某个人说话而改变）；`chat_enabled` 接管 access「主动冒泡」——关掉的群连 @ 都不接，只放行斜线指令（`/`、全角 `/`、以及 `@它 + /指令`）。修的是「界面上写着关接话，@ 一下照样聊」，因为 @ 走内置回复通道、不经过 `need_active_reply`。
- **1.1.3**：主模型群聊注入从 user 消息尾部移到 `req.system_prompt` 末尾（工具循环里不会被每轮重复拼进 user content），未注入时打一行原因便于排查 @ / 引用场景。
- **1.1.2**：主模型也注入同一段群聊（`context_inject`），修「判官看得懂、主模型却拿几小时前的话题硬答」。
- **1.1.1**：判官改用连续时间线 `_timeline`（含它自己的发言），不再读喂完即清空的 `raw_records`；人格自动注入；本地判官同样读时间线；提示词改成多人对话判据；控制台可调项补齐。
- **1.0.1**：读图 provider 改为只在「启用中」的 provider 里查找（`_find_enabled_provider`）。原来用 `context.get_provider_by_id()`，配置指向已停用的本地 VL 时每张图都会刷一条 `WARN: Provider xxx was not found` + 一条 ERROR；现在静默降级成 `[Image]`。
- **1.0.0**：从内置星拆出，行为逐行不变。
