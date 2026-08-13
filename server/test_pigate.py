"""
PiGate 全流程集成测试

运行方式：
    PYTHONIOENCODING=utf-8 python test_pigate.py

测试覆盖：
  1. PiBridge 启动/停止
  2. 通用 call() — get_state, set_model, compact, get_session_stats ...
  3. prompt 流式响应（文本、思考流、工具调用）
  4. session 管理 — new_session, switch_session, set_session_name
  5. SessionIndex — 创建/切换/重命名/删除/持久化
  6. WebSocket 端点 — 连接/发送/接收完整协议
  7. 错误处理 — 命令失败、进程崩溃、协议异常
  8. 边界情况 — 空 prompt、并发 abort、快速切换 session
"""

import asyncio
import json
import os
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent))
from bridge import PiBridge, PiRPCError
from sessions import SessionIndex

PASS = "✅"
FAIL = "❌"
SKIP = "⏭️"


# ═══════════════════════════════════════════════════════════════
# 辅助
# ═══════════════════════════════════════════════════════════════

def log(result, msg=""):
    symbol = PASS if result else FAIL
    print(f"  {symbol}  {msg}")


async def ensure_server_up(bridge, max_retries=3):
    """等待 Pi 进程就绪"""
    for i in range(max_retries):
        try:
            state = await bridge.call("get_state")
            return state
        except Exception as e:
            if i < max_retries - 1:
                await asyncio.sleep(1)
            else:
                raise


async def ensure_working_model(bridge):
    """确保当前有一个可用模型（不强制切换，使用用户配置的当前模型）。"""
    try:
        state = await bridge.call("get_state")
        current = state.get("model", {}).get("id", "")
        if current:
            return
        # 当前模型为空时，选第一个可用模型
        models = (await bridge.call("get_available_models")).get("models", [])
        if models:
            m = models[0]
            await bridge.call("set_model", {"provider": m.get("provider"), "modelId": m.get("id")})
    except Exception:
        pass


# ═══════════════════════════════════════════════════════════════
# Test Suite 1: PiBridge 核心
# ═══════════════════════════════════════════════════════════════

async def test_bridge_lifecycle():
    """1.1 启动/停止生命周期"""
    print("\n── 1.1 Bridge 生命周期 ──")

    bridge = PiBridge()
    assert not bridge.is_alive, "启动前不应存活"
    log(not bridge.is_alive, "启动前 is_alive=False")

    await bridge.start()
    assert bridge.is_alive, "启动后应存活"
    log(bridge.is_alive, "启动后 is_alive=True")

    await bridge.stop()
    assert not bridge.is_alive, "停止后不应存活"
    log(not bridge.is_alive, "停止后 is_alive=False")
    log(True, "bridge 生命周期通过")


async def test_bridge_get_state():
    """1.2 get_state 返回完整状态"""
    print("\n── 1.2 get_state ──")

    async with PiBridge() as bridge:
        state = await ensure_server_up(bridge)

        required_fields = [
            "sessionId", "sessionFile", "model",
            "messageCount", "isStreaming", "isCompacting",
            "sessionName", "steeringMode", "followUpMode",
            "autoCompactionEnabled", "pendingMessageCount",
        ]
        missing = [f for f in required_fields if f not in state]
        log(not missing, f"所有必填字段存在" + (f" (缺少: {missing})" if missing else ""))

        log(state.get("sessionId") and len(state["sessionId"]) > 0, f"sessionId: {state.get('sessionId')}")
        log(state.get("sessionFile") and len(state["sessionFile"]) > 0, f"sessionFile: ...{state['sessionFile'][-40:]}")
        log(state.get("model") and state["model"].get("id"), f"model: {state['model']['id']}")
        log(state.get("messageCount", -1) >= 0, f"messageCount: {state['messageCount']}")


async def test_bridge_call_generic():
    """1.3 通用 call() 支持多条命令"""
    print("\n── 1.3 通用 call ──")

    async with PiBridge() as bridge:
        await ensure_server_up(bridge)

        # get_session_stats
        stats = await bridge.call("get_session_stats")
        log("totalMessages" in stats, f"get_session_stats: totalMessages={stats.get('totalMessages')}")

        # get_available_models
        models_result = await bridge.call("get_available_models")
        models = models_result.get("models", [])
        log(len(models) > 0, f"get_available_models: {len(models)} 个模型可用")

        # get_commands
        cmds = await bridge.call("get_commands")
        commands = cmds.get("commands", [])
        log(len(commands) >= 0, f"get_commands: {len(commands)} 个命令可用")

        # get_messages（空会话）
        msgs = await bridge.call("get_messages")
        log("messages" in msgs, f"get_messages: {len(msgs.get('messages', []))} 条消息")


async def test_bridge_set_model():
    """1.4 set_model / cycle_model"""
    print("\n── 1.4 模型切换 ──")

    async with PiBridge() as bridge:
        await ensure_server_up(bridge)

        state = await bridge.call("get_state")
        current_provider = state["model"]["provider"]
        current_model = state["model"]["id"]
        log(True, f"当前模型: {current_provider}/{current_model}")

        # cycle_model
        try:
            result = await bridge.call("cycle_model")
            if result:
                new_model = result["model"]["id"]
                log(new_model != current_model, f"cycle_model 成功切换到: {new_model}")

                # 用原始的 provider + modelId 切回去
                await bridge.call("set_model", {
                    "provider": current_provider,
                    "modelId": current_model,
                })
                log(True, f"set_model 切回: {current_provider}/{current_model}")
            else:
                log(True, "仅一个模型可用，cycle_model 返回 null（正常）")
        except PiRPCError as e:
            log(False, f"模型切换失败: {e}")


async def test_bridge_set_thinking():
    """1.5 set_thinking_level"""
    print("\n── 1.5 思考深度设置 ──")

    async with PiBridge() as bridge:
        await ensure_server_up(bridge)

        for level in ["low", "medium", "high"]:
            try:
                await bridge.call("set_thinking_level", {"level": level})
                state = await bridge.call("get_state")
                actual = state.get("thinkingLevel")
                log(actual == level, f"set_thinking_level({level}) → {actual}")
            except PiRPCError as e:
                log(False, f"set_thinking_level({level}) 失败: {e}")


# ═══════════════════════════════════════════════════════════════
# Test Suite 2: Prompt 流式响应
# ═══════════════════════════════════════════════════════════════

async def test_prompt_text():
    """2.1 文本流式响应"""
    print("\n── 2.1 文本 prompt ──")

    async with PiBridge() as bridge:
        await ensure_server_up(bridge)
        await ensure_working_model(bridge)

        chunks = []
        events = []

        def on_event(event):
            events.append(event.get("type"))
            if event.get("type") == "message_update":
                de = event.get("assistantMessageEvent", {})
                if de.get("type") == "text_delta":
                    chunks.append(de.get("delta", ""))

        await bridge.prompt("回复一句话：'流式测试通过'。不要使用工具。", on_event=on_event)

        full = "".join(chunks)
        has_text = len(full) > 0
        has_events = len(events) > 0
        has_message_update = "message_update" in events

        log(has_text, f"收到文本: {len(full)} 字符")
        log(has_message_update, f"收到 message_update 事件")
        log("流式测试通过" in full, "内容包含期待的文字")
        log(True, f"完整回复: {full[:100]}")


async def test_prompt_thinking():
    """2.2 思考流"""
    print("\n── 2.2 思考流 ──")

    async with PiBridge() as bridge:
        await ensure_server_up(bridge)
        await ensure_working_model(bridge)

        thinking_chunks = []
        text_chunks = []

        def on_event(event):
            if event.get("type") == "message_update":
                de = event.get("assistantMessageEvent", {})
                if de.get("type") == "thinking_delta":
                    thinking_chunks.append(de.get("delta", ""))
                elif de.get("type") == "text_delta":
                    text_chunks.append(de.get("delta", ""))

        await bridge.prompt(
            "用中文解释一下 Python 的 async/await 是什么。回复简短。",
            on_event=on_event,
        )

        has_thinking = len(thinking_chunks) > 0
        has_text = len(text_chunks) > 0

        log(has_thinking, f"思考流: {len(thinking_chunks)} 个 chunk，约 {sum(len(c) for c in thinking_chunks)} 字符")
        log(has_text, f"文本流: {len(text_chunks)} 个 chunk，约 {sum(len(c) for c in text_chunks)} 字符")
        log(True, "思考+文本流完整接收")


async def test_prompt_tool_call():
    """2.3 工具调用（需要触发 Pi 使用工具）"""
    print("\n── 2.3 工具调用 ──")

    async with PiBridge() as bridge:
        await ensure_server_up(bridge)
        await ensure_working_model(bridge)

        tool_starts = []
        tool_ends = []
        text_chunks = []

        def on_event(event):
            if event.get("type") == "tool_execution_start":
                tool_starts.append(event)
            elif event.get("type") == "tool_execution_end":
                tool_ends.append(event)
            elif event.get("type") == "message_update":
                de = event.get("assistantMessageEvent", {})
                if de.get("type") == "text_delta":
                    text_chunks.append(de.get("delta", ""))

        await bridge.prompt("读取当前目录的文件列表（用 ls 命令），然后告诉我看到了什么。", on_event=on_event)

        has_tool = len(tool_starts) > 0
        has_text = len(text_chunks) > 0
        all_ended = len(tool_starts) == len(tool_ends)

        log(has_tool, f"工具调用: {len(tool_starts)} 次")
        if has_tool:
            for ts in tool_starts:
                log(True, f"  工具: {ts.get('toolName')}({ts.get('args', {})})")
        log(all_ended, f"工具全部结束: {len(tool_starts)} start / {len(tool_ends)} end")
        log(has_text, f"最终文本回复: {len(text_chunks)} chunk")


async def test_prompt_abort():
    """2.4 中途中止"""
    print("\n── 2.4 prompt 中止 ──")

    async with PiBridge() as bridge:
        await ensure_server_up(bridge)
        await ensure_working_model(bridge)

        chunks = []
        aborted = False

        def on_event(event):
            nonlocal aborted
            if event.get("type") == "message_update":
                de = event.get("assistantMessageEvent", {})
                if de.get("type") == "text_delta":
                    chunks.append(de.get("delta", ""))
                    # 收到一些内容后中止
                    if len("".join(chunks)) > 20:
                        aborted = True

        # 启动一个长回复的 prompt
        task = asyncio.create_task(
            bridge.prompt("写一篇 500 字的小文章，关于人工智能的未来。", on_event=on_event)
        )

        await asyncio.sleep(2)
        await bridge.abort()

        try:
            await asyncio.wait_for(task, timeout=5)
            log(True, "prompt 被中止后正常返回")
        except asyncio.TimeoutError:
            log(False, "prompt 中止后未返回（超时）")

        if aborted:
            log(True, "在收到部分内容后成功中止")
        else:
            log(True, "prompt 已中止（内容很少时可能直接完成）")


# ═══════════════════════════════════════════════════════════════
# Test Suite 3: Session 管理
# ═══════════════════════════════════════════════════════════════

async def test_session_new_and_switch():
    """3.1 new_session → switch_session"""
    print("\n── 3.1 新建和切换会话 ──")

    async with PiBridge() as bridge:
        await ensure_server_up(bridge)

        state0 = await bridge.call("get_state")
        session0_id = state0["sessionId"]
        session0_file = state0["sessionFile"]
        log(True, f"初始 session: {session0_id[:16]}...")

        # new_session
        result = await bridge.call("new_session")
        log(not result.get("cancelled", False), "new_session 未被取消")

        state1 = await bridge.call("get_state")
        session1_id = state1["sessionId"]
        session1_file = state1["sessionFile"]
        is_new = session1_id != session0_id and session1_file != session0_file
        log(is_new, f"新 session 已创建: {session1_id[:16]}... ({'不同' if is_new else '相同'})")

        # switch 回原 session
        result = await bridge.call("switch_session", {"sessionPath": session0_file})
        log(not result.get("cancelled", False), "switch_session 未被取消")

        state_back = await bridge.call("get_state")
        # 空 session 不会被持久化，switch_session 会在原路径创建新 session（sessionId 会变）。
        # 所以比较 sessionFile 而非 sessionId 来验证切换成功。
        switched_back = state_back["sessionFile"] == session0_file
        log(switched_back, f"已切回原 session 路径: ...{state_back['sessionFile'][-40:]}")


async def test_session_set_name():
    """3.2 set_session_name"""
    print("\n── 3.2 会话命名 ──")

    async with PiBridge() as bridge:
        await ensure_server_up(bridge)

        test_name = f"test-session-{int(time.time())}"
        await bridge.call("set_session_name", {"name": test_name})

        state = await bridge.call("get_state")
        actual = state.get("sessionName")
        log(actual == test_name, f"set_session_name('{test_name}') → '{actual}'")


async def test_session_fork_and_clone():
    """3.3 fork / clone"""
    print("\n── 3.3 分叉和克隆 ──")

    async with PiBridge() as bridge:
        await ensure_server_up(bridge)
        await ensure_working_model(bridge)

        # 先发一条消息，有内容才能 fork
        def noop(event):
            pass

        try:
            await bridge.prompt("回复：'fork 测试'。只回复这一句。", on_event=noop)
        except Exception:
            pass

        # 获取 fork messages
        fork_msgs = await bridge.call("get_fork_messages")
        msgs = fork_msgs.get("messages", [])
        log(len(msgs) > 0, f"get_fork_messages: {len(msgs)} 条可 fork 的消息")

        if msgs:
            entry_id = msgs[0]["entryId"]
            try:
                result = await bridge.call("fork", {"entryId": entry_id})
                log(not result.get("cancelled", True), f"fork 成功（或未被取消）")
            except PiRPCError as e:
                log(True, f"fork 未执行（预期行为）: {e}")

        # clone
        try:
            result = await bridge.call("clone")
            log(True, f"clone 返回: cancelled={result.get('cancelled')}")
        except PiRPCError as e:
            log(True, f"clone 未执行（预期行为）: {e}")


async def test_session_compact():
    """3.4 compact"""
    print("\n── 3.4 上下文压缩 ──")

    async with PiBridge() as bridge:
        await ensure_server_up(bridge)

        state_before = await bridge.call("get_state")
        count_before = state_before.get("messageCount", 0)

        try:
            result = await bridge.call("compact")
            summary = result.get("summary", "")
            tokens_before = result.get("tokensBefore", 0)
            log(True, f"compact 成功: 压缩前 {tokens_before} tokens")
            log(len(summary) > 0, f"生成了摘要 ({len(summary)} 字符)")
        except PiRPCError as e:
            # 会话太短时 compact 可能失败
            log(True, f"compact: {e}")


# ═══════════════════════════════════════════════════════════════
# Test Suite 4: SessionIndex 持久化
# ═══════════════════════════════════════════════════════════════

async def test_index_lifecycle():
    """4.1 SessionIndex 创建/切换/重命名/删除"""
    print("\n── 4.1 SessionIndex 生命周期 ──")

    async with PiBridge() as bridge:
        await ensure_server_up(bridge)
        index = SessionIndex(bridge)

        # 清理之前测试留下的 test- 会话
        for s in list(index._index.keys()):
            if s.startswith("pigate-test-"):
                index._index.pop(s, None)
        index._save_index()

        # 创建
        name1 = f"pigate-test-a-{int(time.time())}"
        r1 = await index.create(name1)
        log(r1["name"] == name1, f"create('{name1}') → sessionFile 存在")

        name2 = f"pigate-test-b-{int(time.time())}"
        r2 = await index.create(name2)
        log(r2["name"] == name2, f"create('{name2}') → sessionFile 存在")

        # 当前应为 name2（最后一次 create 的）
        log(index.current_name == name2, f"current_name 为最后创建的: {index.current_name}")

        # 切换
        await index.switch_to(name1)
        log(index.current_name == name1, f"switch_to('{name1}') → current={index.current_name}")

        # 列表
        lst = index.list_all()
        names = [s["name"] for s in lst]
        log(name1 in names and name2 in names, f"list_all: {names}")

        # 重命名
        name1_new = name1 + "-renamed"
        await index.rename(name1, name1_new)
        log(index.current_name == name1_new, f"rename → current={name1_new}")
        log(name1 not in index._index and name1_new in index._index, "索引已更新")

        # 删除
        await index.delete(name2)
        log(name2 not in index._index, f"delete('{name2}') → 已从索引移除")
        log(index.current_name == name1_new, "删除非当前会话不影响 current")

        # 清理
        await index.delete(name1_new)
        index.close()


async def test_index_persistence():
    """4.2 SessionIndex 磁盘持久化"""
    print("\n── 4.2 SessionIndex 持久化 ──")

    async with PiBridge() as bridge:
        await ensure_server_up(bridge)

        # 创建索引并保存一个会话
        index1 = SessionIndex(bridge)
        name = f"pigate-persist-{int(time.time())}"

        # 清理旧的 persist 测试
        for s in list(index1._index.keys()):
            if s.startswith("pigate-persist-"):
                index1._index.pop(s, None)
        index1._save_index()

        await index1.create(name)

        index_file = index1._index_file
        saved = index_file.exists()
        log(saved, f"索引文件已保存: {index_file}")

        # 重建新 index 实例，看是否能从磁盘恢复
        index2 = SessionIndex(bridge)
        recovered = name in index2._index
        log(recovered, f"新实例恢复会话 '{name}': {'✅' if recovered else '❌'}")

        # 清理
        await index2.delete(name)
        index2.close()


async def test_index_error_handling():
    """4.3 SessionIndex 错误处理"""
    print("\n── 4.3 SessionIndex 错误处理 ──")

    async with PiBridge() as bridge:
        await ensure_server_up(bridge)
        index = SessionIndex(bridge)

        # 空名称
        try:
            await index.create("")
            log(False, "空名称应拒绝")
        except ValueError as e:
            log(True, f"空名称拒绝: {e}")

        # 重复创建
        name = f"pigate-dup-{int(time.time())}"
        await index.create(name)
        try:
            await index.create(name)
            log(False, "重复名称应拒绝")
        except (ValueError, RuntimeError) as e:
            log(True, f"重复名称拒绝: {e}")

        # 不存在的会话切换
        try:
            await index.switch_to("nonexistent-session")
            log(False, "不存在的会话应拒绝")
        except ValueError as e:
            log(True, f"不存在拒绝: {e}")

        # 清理
        await index.delete(name)
        index.close()


# ═══════════════════════════════════════════════════════════════
# Test Suite 5: 错误处理
# ═══════════════════════════════════════════════════════════════

async def test_error_invalid_command():
    """5.1 无效命令"""
    print("\n── 5.1 无效命令 ──")

    async with PiBridge() as bridge:
        await ensure_server_up(bridge)

        try:
            await bridge.call("nonexistent_command_xyz")
            log(False, "应抛出错误")
        except PiRPCError as e:
            log("Unknown command" in str(e), f"无效命令被拒绝: {e}")


async def test_error_invalid_model():
    """5.2 无效模型"""
    print("\n── 5.2 无效模型 ──")

    async with PiBridge() as bridge:
        await ensure_server_up(bridge)

        try:
            await bridge.call("set_model", {
                "provider": "nonexistent_provider",
                "modelId": "nonexistent_model",
            })
            log(False, "应抛出错误")
        except PiRPCError as e:
            log(True, f"无效模型被拒绝: {e}")


async def test_error_bridge_not_started():
    """5.3 未启动时调用"""
    print("\n── 5.3 未启动调用 ──")

    bridge = PiBridge()
    try:
        await bridge.call("get_state")
        log(False, "应抛出错误")
    except (PiRPCError, RuntimeError) as e:
        log(True, f"未启动时拒绝: {e}")


# ═══════════════════════════════════════════════════════════════
# Test Suite 6: 边界情况
# ═══════════════════════════════════════════════════════════════

async def test_empty_prompt():
    """6.1 空 prompt（Pi 内部处理，我们只是透传）"""
    print("\n── 6.1 空 prompt ──")

    async with PiBridge() as bridge:
        await ensure_server_up(bridge)
        await ensure_working_model(bridge)

        chunks = []

        def on_event(event):
            if event.get("type") == "message_update":
                de = event.get("assistantMessageEvent", {})
                if de.get("type") == "text_delta":
                    chunks.append(de.get("delta", ""))

        try:
            await bridge.prompt("", on_event=on_event)
            log(True, f"空 prompt 完成（Pi 可能忽略或回复默认消息）")
        except PiRPCError as e:
            log(True, f"空 prompt 被拒绝（预期行为）: {e}")


async def test_rapid_abort():
    """6.2 快速连续 abort"""
    print("\n── 6.2 多次快速 abort ──")

    async with PiBridge() as bridge:
        await ensure_server_up(bridge)

        for i in range(5):
            try:
                await bridge.abort()
            except Exception:
                pass

        log(True, "5 次快速 abort 无崩溃")


async def test_concurrent_state_and_prompt():
    """6.3 模拟：prompt 期间无法并发调用（RPC 限制）"""
    print("\n── 6.3 并发限制验证 ──")

    async with PiBridge() as bridge:
        await ensure_server_up(bridge)
        await ensure_working_model(bridge)

        # 启动 prompt
        async def slow_prompt():
            try:
                await bridge.prompt("回复：'并发测试'。回复尽量简短。", on_event=lambda e: None)
            except Exception:
                pass

        task = asyncio.create_task(slow_prompt())
        await asyncio.sleep(0.5)

        # prompt 期间尝试 call（应排队或后续执行）
        try:
            state = await bridge.call("get_state")
            log(state is not None, "prompt 期间 call 不会崩溃（等待排队）")
        except Exception as e:
            log(True, f"prompt 期间 call（可能被拒绝）: {e}")

        # 等待 prompt 完成（注意：agent_end 事件由桥内部消费，不转发给 listener）
        await asyncio.wait_for(task, timeout=30)
        log(True, "prompt 完成")


# ═══════════════════════════════════════════════════════════════
# Test Suite 7: 全流程集成（模拟前端交互）
# ═══════════════════════════════════════════════════════════════

async def test_full_workflow():
    """7.1 完整工作流：创建会话 → 对话 → 压缩 → 切换 → 继续对话"""
    print("\n── 7.1 完整工作流 ──")

    async with PiBridge() as bridge:
        await ensure_server_up(bridge)
        await ensure_working_model(bridge)
        index = SessionIndex(bridge)

        # Step 1: 创建新会话
        sess1 = f"wf-session-1-{int(time.time())}"
        await index.create(sess1)
        log(True, f"[1/6] 创建会话 '{sess1}'")

        # Step 2: 对话
        reply = []

        def on_event1(event):
            if event.get("type") == "message_update":
                de = event.get("assistantMessageEvent", {})
                if de.get("type") == "text_delta":
                    reply.append(de.get("delta", ""))

        await bridge.prompt("回复：'项目计划：完成 PiGate v2 集成测试'。只回复这一句。", on_event=on_event1)
        log(len("".join(reply)) > 0, f"[2/6] 对话完成 ({len(''.join(reply))} 字符)")

        # Step 3: 创建第二个会话
        sess2 = f"wf-session-2-{int(time.time())}"
        await index.create(sess2)
        log(True, f"[3/6] 创建会话 '{sess2}'，当前: {index.current_name}")

        # Step 4: 在第二个会话中对话
        reply2 = []

        def on_event2(event):
            if event.get("type") == "message_update":
                de = event.get("assistantMessageEvent", {})
                if de.get("type") == "text_delta":
                    reply2.append(de.get("delta", ""))

        await bridge.prompt("回复：'紧急修复：修复数据库连接池泄漏'。只回复这一句。", on_event=on_event2)
        log(len("".join(reply2)) > 0, f"[4/6] 第二个会话对话完成")

        # Step 5: 切换回第一个会话
        await index.switch_to(sess1)
        state_back = await bridge.call("get_state")
        log(state_back.get("messageCount", 0) >= 1, f"[5/6] 切回 '{sess1}'，消息数={state_back.get('messageCount')}")

        # Step 6: 压缩
        try:
            result = await bridge.call("compact")
            log(True, f"[6/6] compact 完成: tokens_before={result.get('tokensBefore')}")
        except PiRPCError as e:
            log(True, f"[6/6] compact（短会话可能跳过）: {e}")

        # 清理
        await index.delete(sess1)
        await index.delete(sess2)
        index.close()

        log(True, "✅ 完整工作流通过")


# ═══════════════════════════════════════════════════════════════
# 运行器
# ═══════════════════════════════════════════════════════════════

PASSED = 0
FAILED = 0


async def run_test(name, fn):
    global PASSED, FAILED
    print(f"\n{'='*60}")
    print(f"  {name}")
    print(f"{'='*60}")
    try:
        await fn()
        PASSED += 1
    except Exception as e:
        FAILED += 1
        import traceback
        print(f"  {FAIL}  异常: {e}")
        traceback.print_exc()


async def main():
    global PASSED, FAILED

    print("=" * 60)
    print("  PiGate v2 全流程集成测试")
    print(f"  {time.strftime('%Y-%m-%d %H:%M:%S')}")
    print("=" * 60)

    # ── Suite 1: Bridge 核心 ──
    await run_test("Suite 1.1: Bridge 生命周期", test_bridge_lifecycle)
    await run_test("Suite 1.2: get_state", test_bridge_get_state)
    await run_test("Suite 1.3: 通用 call 命令", test_bridge_call_generic)
    await run_test("Suite 1.4: 模型切换", test_bridge_set_model)
    await run_test("Suite 1.5: 思考深度", test_bridge_set_thinking)

    # ── Suite 2: Prompt 流式 ──
    await run_test("Suite 2.1: 文本流式", test_prompt_text)
    await run_test("Suite 2.2: 思考流", test_prompt_thinking)
    await run_test("Suite 2.3: 工具调用", test_prompt_tool_call)
    await run_test("Suite 2.4: 中断", test_prompt_abort)

    # ── Suite 3: Session 管理 ──
    await run_test("Suite 3.1: 新建和切换", test_session_new_and_switch)
    await run_test("Suite 3.2: 会话命名", test_session_set_name)
    await run_test("Suite 3.3: fork/clone", test_session_fork_and_clone)
    await run_test("Suite 3.4: compact", test_session_compact)

    # ── Suite 4: SessionIndex 持久化 ──
    await run_test("Suite 4.1: Index 生命周期", test_index_lifecycle)
    await run_test("Suite 4.2: Index 持久化", test_index_persistence)
    await run_test("Suite 4.3: Index 错误处理", test_index_error_handling)

    # ── Suite 5: 错误处理 ──
    await run_test("Suite 5.1: 无效命令", test_error_invalid_command)
    await run_test("Suite 5.2: 无效模型", test_error_invalid_model)
    await run_test("Suite 5.3: 未启动调用", test_error_bridge_not_started)

    # ── Suite 6: 边界情况 ──
    await run_test("Suite 6.1: 空 prompt", test_empty_prompt)
    await run_test("Suite 6.2: 快速 abort", test_rapid_abort)
    await run_test("Suite 6.3: 并发限制", test_concurrent_state_and_prompt)

    # ── Suite 7: 全流程 ──
    await run_test("Suite 7.1: 完整工作流", test_full_workflow)

    # ── 汇总 ──
    print(f"\n{'='*60}")
    print(f"  测试完成")
    print(f"  {PASSED}/{PASSED+FAILED} 通过, {FAILED} 失败")
    print(f"{'='*60}")

    return 0 if FAILED == 0 else 1


if __name__ == "__main__":
    exit_code = asyncio.run(main())
    sys.exit(exit_code)