"""
PiGate Web 服务器 — aiohttp WebSocket 端点

职责：
  1. 提供前端静态文件（Vite build 产物）
  2. WebSocket /ws — 将手机浏览器的操作翻译为 Pi RPC 命令
  3. 将 Pi 的事件流翻译为前端协议

架构：
  [手机浏览器] ← WebSocket → [web.py] → [bridge.py] → [单一 pi --mode rpc]

协议：
  前端 → 后端 (JSON):
    {"type": "user_message", "content": "..."}
    {"type": "abort"}
    {"type": "new_session", "name": "..."}
    {"type": "switch_session", "name": "..."}
    {"type": "delete_session", "name": "..."}
    {"type": "rename_session", "old": "...", "new": "..."}
    {"type": "get_sessions"}
    {"type": "list_sessions"}
    {"type": "compact"}
    {"type": "set_model", "provider": "...", "model": "..."}
    {"type": "get_state"}
    {"type": "get_messages"}

  后端 → 前端 (JSON):
    {"type": "thinking_chunk", "text": "..."}
    {"type": "text_chunk", "text": "..."}
    {"type": "tool_start", "tool_id": "...", "tool_name": "...", "input": "..."}
    {"type": "tool_output", "tool_id": "...", "output": "...", "status": "..."}
    {"type": "message_end"}
    {"type": "state_update", "cost": {...}, "contextWindow": ..., "messageCount": ...}
    {"type": "session_list", "sessions": [...]}
    {"type": "session_switched", "name": "..."}
    {"type": "session_created", "name": "..."}
    {"type": "error", "message": "..."}

启动:
    python web.py
"""

import asyncio
import json
import os
import sys
import traceback
from pathlib import Path

from aiohttp import web

from bridge import PiBridge, PiRPCError
from sessions import SessionIndex

# ── 配置 ────────────────────────────────────────────────────

FRONTEND_DIST = Path(__file__).resolve().parent.parent / "frontend" / "dist"
PORT = 8787

# ── 全局单例 ────────────────────────────────────────────────

bridge: PiBridge = None
session_index: SessionIndex = None


# ── 事件翻译器 ─────────────────────────────────────────────

class EventTranslator:
    """
    将 Pi RPC 事件翻译为前端 WebSocket 协议。

    Pi 事件 → 前端事件映射：
      message_update/thinking_delta  → thinking_chunk
      message_update/text_delta      → text_chunk
      tool_execution_start           → tool_start
      tool_execution_update          → tool_output(streaming)
      tool_execution_end             → tool_output(final)
      agent_end                      → message_end + state_update
      compaction_start/end           → system message
    """

    def __init__(self):
        self._tool_counter = 0

    def translate(self, event: dict) -> list[dict] | None:
        """
        翻译一个 Pi 事件为 0~N 个前端事件。
        返回前端事件列表，或 None（不需要发送给前端的）
        """
        results = []
        event_type = event.get("type")

        # ── 文本流 ──
        if event_type == "message_update":
            msg_event = event.get("assistantMessageEvent", {})
            dtype = msg_event.get("type", "")

            if dtype == "thinking_delta":
                results.append({
                    "type": "thinking_chunk",
                    "text": msg_event.get("delta", ""),
                })
            elif dtype == "text_delta":
                results.append({
                    "type": "text_chunk",
                    "text": msg_event.get("delta", ""),
                })

        # ── 工具调用 ──
        elif event_type == "tool_execution_start":
            self._tool_counter += 1
            tool_id = f"tool_{self._tool_counter}"
            args = event.get("args", {})
            results.append({
                "type": "tool_start",
                "tool_id": tool_id,
                "tool_name": event.get("toolName", "unknown"),
                "input": json.dumps(args, ensure_ascii=False) if args else "",
            })

        elif event_type == "tool_execution_update":
            tool_id = f"tool_{self._tool_counter}"
            partial = event.get("partialResult", {})
            content = partial.get("content", [])
            text_parts = [
                b.get("text", "")
                for b in content
                if isinstance(b, dict) and b.get("type") == "text"
            ]
            results.append({
                "type": "tool_output",
                "tool_id": tool_id,
                "output": "".join(text_parts),
                "status": "running",
            })

        elif event_type == "tool_execution_end":
            tool_id = f"tool_{self._tool_counter}"
            is_error = event.get("isError", False)
            result = event.get("result", {})
            content = result.get("content", [])
            text_parts = [
                b.get("text", "")
                for b in content
                if isinstance(b, dict) and b.get("type") == "text"
            ]
            results.append({
                "type": "tool_output",
                "tool_id": tool_id,
                "output": "".join(text_parts),
                "status": "failed" if is_error else "completed",
            })

        # ── compaction ──
        elif event_type == "compaction_start":
            reason = event.get("reason", "manual")
            results.append({
                "type": "system_message",
                "message": f"🔄 正在压缩上下文...（{reason}）",
            })

        elif event_type == "compaction_end":
            result = event.get("result", {})
            tokens_before = result.get("tokensBefore", 0)
            results.append({
                "type": "system_message",
                "message": f"✅ 压缩完成（压缩前: {tokens_before:,} tokens）",
            })

        return results if results else None


# ── WebSocket 处理 ─────────────────────────────────────────

async def ws_handler(request: web.Request) -> web.WebSocketResponse:
    """WebSocket 主处理逻辑"""
    ws = web.WebSocketResponse()
    await ws.prepare(request)

    translator = EventTranslator()
    current_task = None  # 当前 prompt 任务

    async def send_json(data: dict) -> None:
        """安全地发送 JSON 到 WebSocket"""
        try:
            if not ws.closed:
                await ws.send_json(data)
        except Exception:
            pass

    # 连接后立即发送会话列表、状态、当前 session 消息和终端会话
    await _send_session_list(ws)
    await _send_state_update(ws)
    await _send_session_messages(ws)
    await _send_terminal_sessions(ws)

    async def handle_prompt(content: str) -> None:
        """处理用户消息（流式 prompt）"""
        def on_event(event: dict) -> None:
            """从 Pi RPC 收到事件 → 翻译 + 发送到前端"""
            translated = translator.translate(event)
            if translated:
                # 在回调中安全地创建协程
                for msg in translated:
                    asyncio.ensure_future(send_json(msg))

        try:
            await bridge.prompt(content, on_event=on_event)

            # prompt 完成后自动获取状态（token 用量等）
            await send_json({"type": "message_end"})
            await _send_state_update(ws)

        except PiRPCError as e:
            await send_json({"type": "error", "message": str(e)})
        except Exception as e:
            await send_json({"type": "error", "message": f"内部错误: {e}"})

    # PCM 缓冲区: 按 session 收集语音二进制帧
    pcm_buffers: dict = {}
    pcm_cleanup_until: dict = {}  # 清理期截止时间戳（防重复 chunk）

    try:
        async for msg in ws:
            # 二进制帧 = PCM 音频数据
            if msg.type == web.WSMsgType.BINARY:
                import time
                now = time.time()
                if id(ws) not in pcm_cleanup_until or now > pcm_cleanup_until[id(ws)]:
                    pcm_buffers.setdefault(id(ws), []).append(msg.data)
                continue
            if msg.type != web.WSMsgType.TEXT:
                continue

            try:
                data = json.loads(msg.data)
            except json.JSONDecodeError:
                continue

            cmd = data.get("type")

            try:
                # ═══════════════════════════════════════════════
                # 用户消息
                # ═══════════════════════════════════════════════
                if cmd == "user_message":
                    content = data.get("content", "").strip()
                    if not content:
                        continue
                    # 确保旧 prompt 任务完全结束后再发新消息
                    was_aborted = False
                    if current_task and not current_task.done():
                        await bridge.abort()
                        was_aborted = True
                        try:
                            await asyncio.wait_for(current_task, timeout=5)
                        except (asyncio.TimeoutError, asyncio.CancelledError):
                            pass
                    
                    # 如果是 abort 之后发新消息，用 fork 清除 aborted assistant 消息
                    if was_aborted:
                        try:
                            fork_msgs = await bridge.call("get_fork_messages")
                            candidates = fork_msgs.get("messages", [])
                            if candidates:
                                # 从最后一个 user message 分叉（跳过 aborted assistant）
                                last_entry = candidates[-1]["entryId"]
                                await bridge.call("fork", {"entryId": last_entry})
                        except Exception:
                            pass  # 非关键，忽略
                    
                    current_task = asyncio.create_task(handle_prompt(content))

                # ═══════════════════════════════════════════════
                # 中止
                # ═══════════════════════════════════════════════
                elif cmd == "abort":
                    await bridge.abort()
                    # 等旧 prompt 任务完全结束（它会自己发 message_end）
                    if current_task and not current_task.done():
                        try:
                            await asyncio.wait_for(current_task, timeout=5)
                        except (asyncio.TimeoutError, asyncio.CancelledError):
                            pass

                # ═══════════════════════════════════════════════
                # 会话管理
                # ═══════════════════════════════════════════════
                elif cmd == "new_session":
                    name = data.get("name", f"workspace-{session_index.count + 1}")
                    try:
                        result = await session_index.create(name)
                        await send_json({
                            "type": "session_created",
                            "name": result["name"],
                        })
                        await _send_session_list(ws)
                        await ws.send_json({"type": "session_messages", "messages": []})
                    except (ValueError, RuntimeError) as e:
                        await send_json({"type": "error", "message": str(e)})

                elif cmd == "switch_session":
                    name = data.get("name", "")
                    try:
                        await session_index.switch_to(name)
                        await send_json({
                            "type": "session_switched",
                            "name": name,
                        })
                        await _send_session_list(ws)
                        # 加载新 session 的消息历史
                        await _send_session_messages(ws)
                        # 刷新 context bar
                        await _send_state_update(ws)
                    except (ValueError, RuntimeError) as e:
                        await send_json({"type": "error", "message": str(e)})

                elif cmd == "delete_session":
                    name = data.get("name", "")
                    await session_index.delete(name)
                    await _send_session_list(ws)
                    await _send_terminal_sessions(ws)

                elif cmd == "delete_session_file":
                    name = data.get("name", "")
                    try:
                        result = await session_index.delete_file(name)
                        await send_json({
                            "type": "session_file_deleted",
                            "name": result["name"],
                            "deleted": result["deleted"],
                        })
                        await _send_session_list(ws)
                        await _send_terminal_sessions(ws)
                    except (ValueError, RuntimeError) as e:
                        await send_json({"type": "error", "message": str(e)})

                elif cmd == "rename_session":
                    old = data.get("old", "")
                    new = data.get("new", "")
                    try:
                        await session_index.rename(old, new)
                        await _send_session_list(ws)
                    except ValueError as e:
                        await send_json({"type": "error", "message": str(e)})

                elif cmd in ("list_sessions", "get_sessions"):
                    await _send_session_list(ws)

                # ═══════════════════════════════════════════════
                # 模型控制
                # ═══════════════════════════════════════════════
                elif cmd == "set_model":
                    provider = data.get("provider", "")
                    model_id = data.get("model", "")
                    try:
                        model = await bridge.call("set_model", {
                            "provider": provider,
                            "modelId": model_id,
                        })
                        await send_json({
                            "type": "model_changed",
                            "provider": provider,
                            "model": model_id,
                            "full": model,
                        })
                    except PiRPCError as e:
                        await send_json({"type": "error", "message": str(e)})

                elif cmd == "cycle_model":
                    try:
                        result = await bridge.call("cycle_model")
                        if result:
                            model = result.get("model", {})
                            await send_json({
                                "type": "model_changed",
                                "provider": model.get("provider"),
                                "model": model.get("id"),
                                "thinkingLevel": result.get("thinkingLevel"),
                            })
                    except PiRPCError as e:
                        await send_json({"type": "error", "message": str(e)})

                # ═══════════════════════════════════════════════
                # 上下文压缩
                # ═══════════════════════════════════════════════
                elif cmd == "compact":
                    try:
                        result = await bridge.call("compact")
                        summary = result.get("summary", "")
                        tokens_before = result.get("tokensBefore", 0)
                        await send_json({
                            "type": "compact_done",
                            "summary": summary[:200] if summary else "",
                            "tokensBefore": tokens_before,
                        })
                    except PiRPCError as e:
                        await send_json({"type": "error", "message": str(e)})

                # ═══════════════════════════════════════════════
                # 状态查询
                # ═══════════════════════════════════════════════
                elif cmd == "get_state":
                    await _send_state_update(ws)

                elif cmd == "get_messages":
                    try:
                        result = await bridge.call("get_messages")
                        messages = result.get("messages", [])
                        await send_json({
                            "type": "messages_list",
                            "messages": messages,
                        })
                    except PiRPCError as e:
                        await send_json({"type": "error", "message": str(e)})

                elif cmd == "get_session_stats":
                    try:
                        stats = await bridge.call("get_session_stats")
                        await send_json({
                            "type": "session_stats",
                            "stats": stats,
                        })
                    except PiRPCError as e:
                        await send_json({"type": "error", "message": str(e)})

                # ═══════════════════════════════════════════════
                # 终端会话发现
                # ═══════════════════════════════════════════════
                elif cmd == "discover_sessions":
                    await _send_terminal_sessions(ws)

                elif cmd == "load_terminal_session":
                    file_path = data.get("file_path", "")
                    if not file_path:
                        await send_json({"type": "error", "message": "load_terminal_session: file_path 为空"})
                    else:
                        try:
                            # 切换到终端 session
                            result = await bridge.call("switch_session", {"sessionPath": file_path})
                            if result.get("cancelled"):
                                await send_json({"type": "error", "message": "会话加载被取消"})
                            else:
                                # 获取 session 名称（从文件路径推断）
                                file_name = Path(file_path).stem
                                # 尝试设置一个友好的名称
                                try:
                                    await bridge.call("set_session_name", {"name": file_name})
                                except Exception:
                                    pass
                                # 加入 PiGate 索引
                                session_index._index[file_name] = file_path
                                session_index._current_name = file_name
                                session_index._save_index()
                                # 通知前端
                                await send_json({
                                    "type": "terminal_session_loaded",
                                    "name": file_name,
                                    "file_path": file_path,
                                })
                                await _send_session_list(ws)
                                await _send_session_messages(ws)
                                await _send_state_update(ws)
                                await _send_terminal_sessions(ws)
                        except PiRPCError as e:
                            await send_json({"type": "error", "message": f"加载终端会话失败: {e}"})

                # ═══════════════════════════════════════════════
                # 语音转文字（PCM 裸数据方案）— AudioWorklet
                # ═══════════════════════════════════════════════
                elif cmd == "speech_to_text_pcm":
                    chunks = pcm_buffers.pop(id(ws), [])
                    import time
                    pcm_cleanup_until[id(ws)] = time.time() + 2.0  # 2秒内忽略残留帧
                    if not chunks:
                        await send_json({"type": "error", "message": "speech_to_text_pcm: 无音频数据"})
                    else:
                        try:
                            import aiohttp
                            # 合并所有 PCM chunk
                            pcm_bytes = b''.join(chunks)
                            total_samples = int(data.get("totalBytes", len(pcm_bytes))) // 2
                            print(f"[speech_to_text_pcm] 收到 {len(chunks)} 个 chunk, 共 {len(pcm_bytes)} bytes ({total_samples} 采样点, {total_samples/16000:.1f}s)", flush=True)
                            if len(pcm_bytes) < 3200:  # < 100ms
                                await send_json({"type": "error", "message": "录音太短，请重试"})
                            else:
                                # 直接发原始 int16 PCM 到 ASR
                                async with aiohttp.ClientSession(
                                    timeout=aiohttp.ClientTimeout(total=15)
                                ) as session:
                                    async with session.post(
                                        "http://localhost:8000/v1/audio/pcm",
                                        data=pcm_bytes,
                                        headers={"Content-Type": "application/octet-stream"}
                                    ) as resp:
                                        if resp.status == 200:
                                            result = await resp.json()
                                            text = result.get("text", "")
                                            if text and text not in (".", "。", ""):
                                                await send_json({"type": "speech_result", "text": text})
                                            elif text:
                                                print(f"[speech_to_text_pcm] 识别为静音/单字: '{text}'", flush=True)
                                                await send_json({"type": "speech_result", "text": text})
                                        elif resp.status == 503:
                                            await send_json({"type": "error", "message": "语音服务未启动"})
                                        else:
                                            err_body = await resp.text()
                                            print(f"[speech_to_text_pcm] ASR HTTP {resp.status}: {err_body[:200]}", flush=True)
                                            await send_json({"type": "error", "message": f"语音识别失败 (HTTP {resp.status}): {err_body[:100]}"})
                        except Exception as e:
                            import traceback
                            traceback.print_exc()
                            await send_json({"type": "error", "message": f"语音识别失败: {e}"})

                # ═══════════════════════════════════════════════
                # 通用 RPC 命令（前端斜杠命令的后端入口）
                # ═══════════════════════════════════════════════
                elif cmd == "rpc_command":
                    method = data.get("method", "")
                    params = data.get("params", {})
                    if not method:
                        await send_json({"type": "error", "message": "rpc_command: method 为空"})
                    else:
                        try:
                            # Session 管理方法 → 走 session_index，不是直接 bridge.call
                            if method == "new_session":
                                name = params.get("name", f"workspace-{session_index.count + 1}")
                                await session_index.create(name)
                                await _send_session_list(ws)
                                await _send_state_update(ws)
                                await send_json({"type": "rpc_result", "method": method, "data": {"name": name}})
                            elif method == "switch_session":
                                name = params.get("name", "")
                                if name:
                                    await session_index.switch_to(name)
                                    await _send_session_list(ws)
                                    await _send_state_update(ws)
                                await send_json({"type": "rpc_result", "method": method, "data": {"name": name}})
                            elif method == "list_sessions":
                                await _send_session_list(ws)
                            elif method in ("delete_session", "rename_session"):
                                # 这些已经在 Chat.tsx 中走专门的命令类型，不会走 rpc_command
                                pass
                            else:
                                result = await bridge.call(method, params)
                                await send_json({
                                    "type": "rpc_result",
                                    "method": method,
                                    "data": result,
                                })
                        except PiRPCError as e:
                            await send_json({"type": "error", "message": f"{method}: {e}"})
                        except (ValueError, RuntimeError) as e:
                            await send_json({"type": "error", "message": f"{method}: {e}"})

                elif cmd == "set_thinking_level":
                    level = data.get("level", "medium")
                    try:
                        await bridge.call("set_thinking_level", {"level": level})
                        await send_json({
                            "type": "thinking_level_changed",
                            "level": level,
                        })
                    except PiRPCError as e:
                        await send_json({"type": "error", "message": str(e)})

                # ═══════════════════════════════════════════════
                # 未知命令
                # ═══════════════════════════════════════════════
                else:
                    await send_json({
                        "type": "error",
                        "message": f"未知命令: {cmd}",
                    })

            except Exception as e:
                traceback.print_exc()
                await send_json({"type": "error", "message": str(e)})

    except Exception as e:
        traceback.print_exc()
    finally:
        # 清理
        if current_task and not current_task.done():
            current_task.cancel()

    return ws


async def _send_state_update(ws: web.WebSocketResponse) -> None:
    """获取 Pi 当前状态 + 真实 token 用量并发送给前端"""
    try:
        state = await bridge.call("get_state")
        model = state.get("model") or {}
        context_window = model.get("contextWindow", 0)

        # 尝试获取真实 token 用量（get_session_stats 返回实际 usage）
        cum_input = 0
        cum_output = 0
        cum_total = 0
        cache_read = 0
        ctx_tokens = 0
        ctx_window = context_window
        try:
            stats = await bridge.call("get_session_stats")
            tokens = stats.get("tokens", {}) or {}
            cum_input = tokens.get("input", 0) or 0
            cum_output = tokens.get("output", 0) or 0
            cum_total = tokens.get("total", 0) or 0
            cache_read = tokens.get("cacheRead", 0) or 0
            # contextUsage 是当前上下文窗口的实际占用
            ctx_usage = stats.get("contextUsage") or {}
            if ctx_usage.get("tokens") is not None:
                ctx_tokens = ctx_usage["tokens"]
            if ctx_usage.get("contextWindow"):
                ctx_window = ctx_usage["contextWindow"]
        except Exception:
            pass  # 非关键，忽略

        # 计算 cache 命中率
        cache_hit_rate = 0
        if cum_input > 0:
            cache_hit_rate = round(cache_read / cum_input * 100, 1)

        await ws.send_json({
            "type": "state_update",
            "model": model.get("id", "unknown"),
            "provider": model.get("provider", "unknown"),
            "contextWindow": ctx_window,
            "contextTokens": ctx_tokens,
            "thinkingLevel": state.get("thinkingLevel"),
            "sessionId": state.get("sessionId"),
            "sessionName": state.get("sessionName"),
            "messageCount": state.get("messageCount", 0),
            "totalTokens": cum_total,
            "cacheHitRate": cache_hit_rate,
            "tokens": {
                "input": cum_input,
                "output": cum_output,
            },
        })
    except Exception:
        pass


async def _send_session_list(ws: web.WebSocketResponse) -> None:
    """发送会话列表给前端"""
    sessions = session_index.list_all()
    try:
        await ws.send_json({"type": "session_list", "sessions": sessions})
    except Exception:
        pass


async def _send_session_messages(ws: web.WebSocketResponse) -> None:
    """获取当前 session 的消息历史并发送给前端"""
    try:
        msg_result = await bridge.call("get_messages")
        raw_messages = msg_result.get("messages", [])
        # 转换为前端格式
        frontend_msgs = []
        for m in raw_messages:
            converted = _convert_pi_message(m)
            if converted:
                frontend_msgs.append(converted)
        await ws.send_json({
            "type": "session_messages",
            "messages": frontend_msgs,
        })
    except Exception:
        pass  # 非关键，忽略


async def _send_terminal_sessions(ws: web.WebSocketResponse) -> None:
    """扫描并发送终端创建的会话列表"""
    try:
        terminal = session_index.discover_terminal_sessions()
        await ws.send_json({
            "type": "terminal_sessions",
            "projects": terminal,
        })
    except Exception:
        pass  # 非关键，忽略


def _convert_pi_message(m: dict) -> dict | None:
    """将 Pi 的 AgentMessage 转换为前端 Message 格式"""
    import hashlib
    role = m.get("role", "")
    ts = m.get("timestamp", 0)
    raw_content = m.get("content", [])
    if isinstance(raw_content, str):
        raw_content = [{"type": "text", "text": raw_content}]
    elif not isinstance(raw_content, list):
        return None

    content = ""
    thinking = ""
    tools = []

    for block in raw_content:
        if not isinstance(block, dict):
            continue
        bt = block.get("type", "")
        if bt == "text":
            content += block.get("text", "")
        elif bt == "thinking":
            thinking += block.get("thinking", "")
        elif bt == "toolCall" or bt == "tool_use":
            tools.append({
                "id": block.get("id", "") or block.get("toolCallId", ""),
                "name": block.get("name", "") or block.get("toolName", ""),
                "input": json.dumps(block.get("arguments", {}), ensure_ascii=False),
                "status": "completed",
            })

    # toolResult 消息转 system 消息
    if role == "toolResult":
        return {
            "id": hashlib.md5(str(ts).encode()).hexdigest()[:8],
            "role": "system",
            "content": f"🔧 {m.get('toolName', 'tool')} result: {content[:200]}",
            "thinking": "",
            "tools": [],
            "timestamp": ts,
        }

    # 跳过空内容（如 aborted 的 assistant 消息）
    if not content and not thinking and not tools:
        return None

    frontend_role = "user" if role == "user" else "ai"
    return {
        "id": hashlib.md5(str(ts).encode()).hexdigest()[:8],
        "role": frontend_role,
        "content": content,
        "thinking": thinking,
        "tools": tools,
        "timestamp": ts,
    }


async def _set_default_model(bridge: PiBridge) -> None:
    """
    将模型切换到用户偏好的模型（环境变量 PIGATE_MODEL，格式 "provider/modelId"，
    如 "ark/ark-code-latest"）。未设置时保留 Pi 当前模型不变。
    """
    pref = os.environ.get("PIGATE_MODEL", "").strip()
    if not pref:
        return  # 没有偏好 → 保留当前模型

    if "/" not in pref:
        print(f"[PiGate]   [WARN] PIGATE_MODEL 格式应为 provider/modelId，忽略: {pref}")
        return
    provider, model_id = pref.split("/", 1)

    try:
        state = await bridge.call("get_state")
        current = state.get("model", {}).get("id", "")
        if current == model_id:
            return  # 已经是目标模型

        # 只在模型确实可用时才切换
        try:
            models = (await bridge.call("get_available_models")).get("models", [])
        except Exception:
            models = []
        available = {f"{m.get('provider')}/{m.get('id')}" for m in models}
        if f"{provider}/{model_id}" not in available:
            print(f"[PiGate]   [WARN] 偏好模型不可用: {provider}/{model_id}，保留当前模型")
            return

        print(f"[PiGate]   切换模型: {provider}/{model_id} (当前: {current})")
        await bridge.call("set_model", {"provider": provider, "modelId": model_id})
    except Exception as e:
        print(f"[PiGate]   [WARN] 模型切换失败: {e}")


# ── Static Routes ──────────────────────────────────────────

async def _index_handler(request: web.Request) -> web.FileResponse:
    return web.FileResponse(FRONTEND_DIST / "index.html")


async def _sw_handler(request: web.Request) -> web.FileResponse:
    return web.FileResponse(FRONTEND_DIST / "sw.js")


async def _manifest_handler(request: web.Request) -> web.FileResponse:
    return web.FileResponse(FRONTEND_DIST / "manifest.json")


async def _health_handler(request: web.Request) -> web.Response:
    return web.json_response({
        "status": "ok",
        "alive": bridge.is_alive if bridge else False,
        "sessions": session_index.list_all() if session_index else [],
        "currentSession": session_index.current_name if session_index else None,
    })


async def _spa_fallback(request: web.Request) -> web.FileResponse:
    """SPA fallback — 所有未匹配 GET 请求返回 index.html"""
    return web.FileResponse(FRONTEND_DIST / "index.html")


# ── Server Lifecycle ───────────────────────────────────────

async def on_startup(app: web.Application) -> None:
    global bridge, session_index

    print("[PiGate] 启动 Pi RPC 引擎...")

    bridge = PiBridge()
    try:
        await bridge.start()
    except PiRPCError as e:
        print(f"[PiGate]   [FATAL] 引擎启动失败: {e}")
        print("[PiGate]   请确保 'pi' 命令可用且已登录认证")
        raise

    # 设置默认模型（跳过空回复的模型）
    await _set_default_model(bridge)

    session_index = SessionIndex(bridge)

    # 恢复上次的会话（如果有索引记录）
    await session_index.refresh()
    current = session_index.current_name or "default"

    print(f"[PiGate]   ✅ Pi RPC 引擎就绪")
    print(f"[PiGate]   当前会话: {current}")
    print(f"[PiGate]   会话数:   {session_index.count}")


async def on_shutdown(app: web.Application) -> None:
    global bridge
    if bridge:
        print("[PiGate] 关闭 Pi RPC 引擎...")
        await bridge.stop()
    print("[PiGate] 服务已停止")


# ── App Factory ────────────────────────────────────────────

def create_app() -> web.Application:
    app = web.Application()

    # 静态文件
    dist_path = FRONTEND_DIST
    if dist_path.exists():
        print(f"[PiGate] 前端路径: {dist_path}")

        # assets
        assets_path = dist_path / "assets"
        if assets_path.exists():
            app.router.add_static("/assets", assets_path)

        # 独立文件
        if (dist_path / "sw.js").exists():
            app.router.add_get("/sw.js", _sw_handler)
        if (dist_path / "manifest.json").exists():
            app.router.add_get("/manifest.json", _manifest_handler)
        if (dist_path / "audio-processor.js").exists():
            async def _audio_processor_handler(request):
                return web.FileResponse(dist_path / "audio-processor.js",
                    headers={"Content-Type": "application/javascript"})
            app.router.add_get("/audio-processor.js", _audio_processor_handler)

        # 根路径
        app.router.add_get("/", _index_handler)
    else:
        print(f"[PiGate] [WARN] 前端未构建: {dist_path}")
        print(f"[PiGate]   请先运行: cd pigate && npm run build")

    # WebSocket — 必须在 SPA fallback 之前注册
    app.router.add_get("/ws", ws_handler)

    # 健康检查
    app.router.add_get("/health", _health_handler)

    # SPA fallback — 必须在所有固定路由之后注册
    if dist_path.exists():
        app.router.add_route("GET", "/{tail:.*}", _spa_fallback)

    # 生命周期
    app.on_startup.append(on_startup)
    app.on_shutdown.append(on_shutdown)

    return app


# ── 启动 ────────────────────────────────────────────────────

def main() -> None:
    import ssl
    from pathlib import Path

    print("=" * 50)
    print("  PiGate v2 — 移动端 Pi 远程操控")
    print("=" * 50)

    app = create_app()

    # HTTPS 证书（mkcert 生成）。自动探测 server 目录下的 *.pem / *-key.pem 对，
    # 或用环境变量 PIGATE_CERT / PIGATE_KEY 显式指定。
    cert_dir = Path(__file__).resolve().parent
    cert_file = Path(os.environ.get("PIGATE_CERT", "")) if os.environ.get("PIGATE_CERT") else None
    key_file = Path(os.environ.get("PIGATE_KEY", "")) if os.environ.get("PIGATE_KEY") else None
    if cert_file is None or key_file is None:
        certs = sorted(cert_dir.glob("*.pem"))
        if certs:
            cert_file = certs[0]
            key_file = cert_dir / (certs[0].stem + "-key.pem")

    if cert_file and key_file and cert_file.exists() and key_file.exists():
        ssl_context = ssl.create_default_context(ssl.Purpose.CLIENT_AUTH)
        ssl_context.load_cert_chain(str(cert_file), str(key_file))
        scheme = "https"
        ws_scheme = "wss"
    else:
        ssl_context = None
        scheme = "http"
        ws_scheme = "ws"

    # 动态探测本机 IP（局域网 / Tailscale）
    lan_ips: list[str] = []
    try:
        import socket
        for ip in socket.gethostbyname_ex(socket.gethostname())[2]:
            if not ip.startswith("127."):
                lan_ips.append(ip)
    except Exception:
        pass

    print(f"\n  [WEB] {scheme}://localhost:{PORT}")
    for ip in lan_ips:
        print(f"  [WEB] {scheme}://{ip}:{PORT}")
    print(f"  [WS]  {ws_scheme}://localhost:{PORT}/ws")
    print(f"  [API] {scheme}://localhost:{PORT}/health")
    print(f"\n  Press Ctrl+C to stop\n")
    web.run_app(app, host="0.0.0.0", port=PORT, ssl_context=ssl_context)


if __name__ == "__main__":
    main()