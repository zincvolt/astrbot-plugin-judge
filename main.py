"""判官插件（astrbot_plugin_judge）—— 从 AstrBot 内置 astrbot 星拆分而来。

只做一件事：把内置 GroupChatContext（判定核心，随本插件一起搬运）挂到
AstrBot 的 4 个钩子上。行为与拆分前逐行一致，唯一区别是 priority：
- on_message 是 AdapterMessageEvent，被 access 分档统一压到 LISTENER_BAND，
  声明 maxsize-2 与内置时期一致（分档后同档按注册顺序，见下方说明）。
- on_llm_request / on_llm_response / after_message_sent 不属于分档范围，
  内置时期它们是 default 0 且内置星最后加载 → 实际排在所有外部插件之后。
  搬迁后本插件先加载，故显式声明 priority=-1 锁定同样的"最后"位置。
  其他插件这些钩子都是 default 0 或更高（meme 99999 / private_settle maxsize-500），
  所以 -1 不会插到任何插件前面，等价于搬迁前的相对顺序。

落库、空 @ 等待、消息持久化留在内置 astrbot 星，本插件不碰。
"""
from __future__ import annotations

import traceback
from collections.abc import Iterable
from sys import maxsize

from astrbot.api import star
from astrbot.api.event import AstrMessageEvent, filter
from astrbot.api.message_components import Image, Json, Plain
from astrbot.api.platform import MessageType
from astrbot.api.provider import LLMResponse, ProviderRequest
from astrbot.core import logger

from .group_chat_context import GroupChatContext

# 判官是纯监听插件（无斜线指令），给 access 的 ast 扫描一个行为声明，
# 避免在「/权限 列表」里被误列为「未声明指令（不符合插件规范）」。
DECLARED_BEHAVIOR = (
    "群聊选择性接话：每句话先过判官决定是否开口（话段聚合/在途硬锁/追文/额度短路）；"
    "配置在 data/judge.json 与 data/judge_api.json，面板「判官」页可调"
)


def _iter_message_components(event: AstrMessageEvent):
    messages = getattr(getattr(event, "message_obj", None), "message", None)
    if not isinstance(messages, Iterable) or isinstance(messages, (str, bytes)):
        return ()
    return tuple(messages)


class Main(star.Star):
    def __init__(self, context: star.Context) -> None:
        self.context = context
        self.group_chat_context = None
        try:
            self.group_chat_context = GroupChatContext(
                self.context.astrbot_config_mgr,
                self.context,
            )
        except BaseException as e:
            logger.error(f"group chat context init failed: {e}")

    def group_context_enabled(self, event: AstrMessageEvent):
        group_context_settings = self.context.get_config(umo=event.unified_msg_origin)[
            "provider_ltm_settings"
        ]
        return (
            group_context_settings["group_icl_enable"]
            or group_context_settings["active_reply"]["enable"]
        )

    @filter.event_message_type(
        filter.EventMessageType.GROUP_MESSAGE,
        priority=maxsize - 2,
    )
    async def on_message(self, event: AstrMessageEvent):
        """群聊上下文感知 + 判官判定 + 主动接话（与内置时期逐行一致）"""
        message_components = _iter_message_components(event)
        has_context_content = False
        for comp in message_components:
            if isinstance(comp, Plain | Image | Json):
                has_context_content = True
                break

        group_context_enabled = False
        if self.group_chat_context:
            try:
                group_context_enabled = self.group_context_enabled(event)
            except BaseException as e:
                logger.error(f"group chat context: {e}")

        # 先过白名单（与 whitelist_check 同口径）：不在名单的群，机器人本来就
        # 不参与，连时间线都不必记。这一层必须放在最前面——on_message 比
        # pipeline 的白名单检查更早，不在这里挡，那些注定发不出去的消息
        # 会一路走到判官、白烧 token。
        if self.group_chat_context:
            try:
                if not self.group_chat_context.group_allowed(event):
                    return
            except BaseException as e:
                logger.warning(f"group judge | 白名单判定失败，按放行处理: {e}")

        # 判官时间线：不管群上下文开关开没开都要记。它读的是这条时间线，
        # 以前只有在 group_icl_enable 打开时才有人写，等于判官一直在盲判。
        if self.group_chat_context:
            try:
                await self.group_chat_context.record_timeline(event)
            except BaseException as e:
                logger.warning(f"group chat timeline: {e}")

        if group_context_enabled and self.group_chat_context and has_context_content:
            need_active = await self.group_chat_context.need_active_reply(event)

            group_icl_enable = self.context.get_config(umo=event.unified_msg_origin)[
                "provider_ltm_settings"
            ]["group_icl_enable"]
            if group_icl_enable:
                # Skip recording if a command handler matched (e.g. /reset,
                # /help, /new). Slash commands are bot instructions, not group
                # chat context that should be injected into future LLM requests.
                if not event.get_extra("handlers_parsed_params", {}):
                    try:
                        await self.group_chat_context.handle_message(event)
                    except BaseException as e:
                        logger.error(e)

            if need_active:
                # 标记这次发送由本插件认领：发完后才允许释放在途锁
                event.set_extra("_judge_inflight_owned", True)
                provider = await self.context.get_using_provider_async(
                    event.unified_msg_origin
                )
                if not provider:
                    logger.error("未找到任何 LLM 提供商。请先配置。无法主动回复")
                    return
                try:
                    session_curr_cid = await self.context.conversation_manager.get_curr_conversation_id(
                        event.unified_msg_origin,
                    )

                    if not session_curr_cid:
                        # 主动接话前如果没有会话（新群，或刚改过 unique_session），
                        # 建一个再继续，而不是直接放弃这条消息
                        try:
                            session_curr_cid = (
                                await self.context.conversation_manager.new_conversation(
                                    event.unified_msg_origin,
                                    platform_id=event.get_platform_id(),
                                )
                            )
                            logger.info(
                                f"created conversation for proactive reply: {session_curr_cid}"
                            )
                        except Exception as exc:  # noqa: BLE001
                            logger.error(f"无法为主动回复创建会话: {exc}")
                            return

                    conv = await self.context.conversation_manager.get_conversation(
                        event.unified_msg_origin,
                        session_curr_cid,
                    )

                    if not conv:
                        logger.error("未找到对话，无法主动回复")
                        return

                    prompt = event.message_str
                    image_urls = []
                    for comp in message_components:
                        if isinstance(comp, Image):
                            try:
                                image_urls.append(await comp.convert_to_file_path())
                            except Exception:
                                logger.exception("主动回复处理图片失败")

                    yield event.request_llm(
                        prompt=prompt,
                        session_id=event.session_id,
                        image_urls=image_urls,
                        conversation=conv,
                    )
                except GeneratorExit:
                    # 事件被插件 stop（比如直接发了表情包）时生成器会关闭，
                    # 这不是错误，别再打 traceback
                    raise
                except BaseException as e:
                    logger.error(traceback.format_exc())
                    logger.error(f"主动回复失败: {e}")

    @filter.on_llm_response(priority=-1)
    async def note_llm_response(
        self, event: AstrMessageEvent, response: LLMResponse
    ) -> None:
        """记住 bot 最近一句，第三方判官才能判断「你不是猫吗怎么汪汪叫」这类追问。

        原内置 persist_llm_response 的另一半（消息落库）留在内置星，本钩子只做判官这部分。
        """
        if self.group_chat_context:
            try:
                self.group_chat_context.note_bot_reply(
                    event.unified_msg_origin,
                    getattr(response, "completion_text", "") or "",
                )
            except Exception as exc:  # noqa: BLE001 - 别静默吞掉，冷却失效很难查
                logger.warning(f"note_bot_reply failed: {exc}")

    @filter.on_llm_request(priority=-1)
    async def decorate_llm_req(
        self, event: AstrMessageEvent, req: ProviderRequest
    ) -> None:
        """在请求 LLM 前让判官注入在途硬锁 / 追文提示 / 群上下文"""
        if not self.group_chat_context:
            return
        # 群消息一律进：判官关闭（active_reply=false）时 @ 回复仍需要群上下文，
        # 否则阿灰又会拿几小时前的话题答非所问。私聊只在主动回复开启时才进
        # （这里只管在途锁/追文提示，私聊判官本来就不参与）。
        if (
            event.get_message_type() != MessageType.GROUP_MESSAGE
            and not self.group_context_enabled(event)
        ):
            return
        try:
            await self.group_chat_context.on_req_llm(event, req)
        except BaseException as e:
            logger.error(f"group chat context: {e}")

    @filter.after_message_sent(priority=-1)
    async def after_message_sent(self, event: AstrMessageEvent) -> None:
        """消息发送后：释放在途锁、冷却起算、按需清会话"""
        if self.group_chat_context and self.group_context_enabled(event):
            try:
                # 所有分段都发完了（这个钩子在 send 循环之后触发）：
                # 释放在途锁，回复后冷却从这一刻开始算，不再靠耗时估算猜
                self.group_chat_context.note_message_sent(
                    event.unified_msg_origin,
                    owned=bool(event.get_extra("_judge_inflight_owned")),
                )
            except Exception as exc:  # noqa: BLE001 - 锁失效很难查，不能静默
                logger.warning(f"note_message_sent failed: {exc}")
            try:
                clean_session = event.get_extra("_clean_group_context_session", False)
                if clean_session:
                    await self.group_chat_context.remove_session(event)
            except Exception as e:
                logger.error(f"group chat context: {e}")
