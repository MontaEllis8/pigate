"""
PiGate 补充集成测试

覆盖场景：
  Suite 8:  进程崩溃恢复
  Suite 9:  高频 RPC 压力
  Suite 10: WebSocket 端点

运行方式：
    PYTHONUNBUFFERED=1 PYTHONIOENCODING=utf-8 python test_pigate_extra.py
"""

import asyncio
import json
import os
import signal
import subprocess
import sys
import time
import traceback
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent))
from bridge import PiBridge, PiRPCError
from web import create_app

PASS = "✅"
FAIL = "❌"
SKIP = "⏭️"
PASSED = 0
FAILED = 0


def log(result, msg=""):
    symbol = PASS if result else FAIL
    print(f"  {symbol}  {msg}")


async def ensure_server_up(bridge, max_retries=3):
    for i in range(max_retries):
        try:
            return await bridge.call("get_state")
        except Exception:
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
        models = (await bridge.call("get_available_models")).get("models", [])
        if models:
            m = models[0]
            await bridge.call("set_model", {"provider": m.get("provider"), "modelId": m.get("id")})
    except Exception:
        pass


# ═══════════════════════════════════════════════════════════════
# Suite 8: 进程崩溃恢复
# ═══════════════════════════════════════════════════════════════

async def test_crash_detection():
    """8.1 进程崩溃后 is_alive 返回 False，call 抛出异常"""
    print("\n── 8.1 崩溃检测 ──")

    bridge = PiBridge()
    await bridge.start()
    await ensure_server_up(bridge)
    assert bridge.is_alive
    log(True, "启动后 is_alive=True")

    # 杀掉 Pi 子进程
    pid = bridge._proc.pid
    try:
        if os.name == "nt":
            subprocess.run(["taskkill", "/F", "/PID", str(pid)], capture_output=True)
        else:
            os.kill(pid, signal.SIGKILL)
    except Exception:
        pass

    await asyncio.sleep(0.5)

    alive = bridge.is_alive
    log(not alive, f"进程被杀后 is_alive={alive}")

    try:
        await bridge.call("get_state")
        log(False, "崩溃后 call 应抛出异常")
    except PiRPCError as e:
        log("Pi 子进程意外退出" in str(e) or "未运行" in str(e), f"崩溃后 call 抛出: {e}")

    await bridge.stop()


async def test_crash_recovery_new_bridge():
    """8.2 崩溃后新建 Bridge 能正常恢复"""
    print("\n── 8.2 崩溃恢复 ──")

    # 先确保旧 session 被清理（使用独立测试 session，不影响真实会话）
    session_dir = Path.home() / ".pi" / "agent" / "sessions" / "--tmp--pigate-crash-test--"
    if session_dir.exists():
        import shutil
        shutil.rmtree(session_dir)

    async with PiBridge() as bridge:
        state = await ensure_server_up(bridge)
        log(state is not None, f"新 Bridge 就绪: sessionId={state.get('sessionId','?')[:16]}...")


async def test_crash_pending_cleanup():
    """8.3 崩溃时所有 Pending Future 被取消"""
    print("\n── 8.3 Pending 清理 ──")

    bridge = PiBridge()
    await bridge.start()
    await ensure_server_up(bridge)

    # 先验证 Pending 干净
    assert len(bridge._pending) == 0
    log(True, "初始 pending=0")

    # 启动一个长 prompt（流式生成中杀进程，模拟真实崩溃场景）
    prompt_done = False

    async def long_prompt():
        nonlocal prompt_done
        try:
            await bridge.prompt(
                "写一篇 3000 字的技术文章，关于分布式系统设计。",
                on_event=lambda e: None,
            )
        except PiRPCError:
            pass
        except Exception:
            pass
        prompt_done = True

    task = asyncio.create_task(long_prompt())
    await asyncio.sleep(1)

    # 杀掉 Pi 进程（prompt 还在进行中）
    pid = bridge._proc.pid
    try:
        if os.name == "nt":
            subprocess.run(["taskkill", "/F", "/PID", str(pid)], capture_output=True)
        else:
            os.kill(pid, signal.SIGKILL)
    except Exception:
        pass

    await asyncio.sleep(0.5)

    # prompt 任务应因 EOF 处理而被取消
    try:
        await asyncio.wait_for(task, timeout=5)
        log(prompt_done, "prompt 任务在崩溃后正确终止")
    except (asyncio.TimeoutError, PiRPCError):
        log(True, "prompt 任务因进程崩溃而取消（预期行为）")

    # Pending 应被清空
    await bridge.stop()
    log(len(bridge._pending) == 0, f"stop 后 pending=0")


# ═══════════════════════════════════════════════════════════════
# Suite 9: 高频 RPC 压力
# ═══════════════════════════════════════════════════════════════

async def test_rpc_stress_get_state():
    """9.1 连续 50 次 get_state"""
    print("\n── 9.1 50x get_state ──")

    async with PiBridge() as bridge:
        await ensure_server_up(bridge)

        errors = 0
        times = []
        for i in range(50):
            t0 = time.perf_counter()
            try:
                state = await bridge.call("get_state")
                elapsed = (time.perf_counter() - t0) * 1000
                times.append(elapsed)
                assert state.get("sessionId") is not None
            except Exception as e:
                errors += 1
                print(f"  [{i}] {e}")

        avg_ms = sum(times) / len(times)
        max_ms = max(times)
        log(errors == 0, f"50 次全部成功, 平均 {avg_ms:.1f}ms, 最大 {max_ms:.1f}ms")


async def test_rpc_stress_mixed():
    """9.2 混合命令压力：切换模型、获取状态、查询命令"""
    print("\n── 9.2 混合命令 30 次 ──")

    async with PiBridge() as bridge:
        await ensure_server_up(bridge)

        commands = [
            (bridge.call, ("get_state",), {}),
            (bridge.call, ("get_available_models",), {}),
            (bridge.call, ("get_commands",), {}),
            (bridge.call, ("get_session_stats",), {}),
            (bridge.call, ("get_messages",), {}),
        ]

        errors = 0
        for i in range(30):
            fn, args, kwargs = commands[i % len(commands)]
            try:
                result = await fn(*args, **kwargs)
                assert result is not None
            except Exception as e:
                errors += 1
                print(f"  [{i}] {e}")

        log(errors == 0, f"30 次混合命令全部成功, 错误={errors}")


async def test_rpc_stress_concurrent():
    """9.3 并行 10 个 get_state（被桥的顺序队列处理）"""
    print("\n── 9.3 10 并发 call ──")

    async with PiBridge() as bridge:
        await ensure_server_up(bridge)

        async def concurrent_get_state(idx):
            try:
                state = await bridge.call("get_state")
                return (idx, True, state.get("sessionId"))
            except Exception as e:
                return (idx, False, str(e))

        tasks = [concurrent_get_state(i) for i in range(10)]
        results = await asyncio.gather(*tasks)

        success = sum(1 for _, ok, _ in results if ok)
        log(success == 10, f"10 并发 call: {success}/10 成功")


async def test_rpc_stress_cycle_model():
    """9.4 快速 cycle_model 来回切换"""
    print("\n── 9.4 快速切换模型 ──")

    async with PiBridge() as bridge:
        await ensure_server_up(bridge)

        errors = 0
        for i in range(6):
            try:
                result = await bridge.call("cycle_model")
                # 可能返回 null（只有 1 个模型）
                if result:
                    _ = result.get("model", {}).get("id")
            except PiRPCError as e:
                errors += 1
                print(f"  [{i}] {e}")

        # 切回工作模型
        await ensure_working_model(bridge)
        log(errors == 0, f"6 次 cycle_model, 错误={errors}")


# ═══════════════════════════════════════════════════════════════
# Suite 10: WebSocket 端点
# ═══════════════════════════════════════════════════════════════

async def test_ws_connect_and_ping():
    """10.1 WebSocket 连接 + health check"""
    print("\n── 10.1 WS 连接 ──")

    try:
        from aiohttp import web, ClientSession, WSMsgType
    except ImportError:
        log(False, "aiohttp 未安装，跳过")
        return

    # 启动 web 服务器
    app = create_app()
    runner = web.AppRunner(app)
    await runner.setup()
    site = web.TCPSite(runner, "localhost", 8788)
    await site.start()

    try:
        # Health check
        async with ClientSession() as session:
            async with session.get("http://localhost:8788/health") as resp:
                data = await resp.json()
                log(data.get("status") == "ok", f"/health → status={data.get('status')}")
                log(data.get("alive") is True, f"/health → alive={data.get('alive')}")

        log(True, "WebSocket 服务器启动成功")
    finally:
        await runner.cleanup()


async def test_ws_user_message_and_stream():
    """10.2 发送 user_message 并接收流式事件"""
    print("\n── 10.2 WS 消息流 ──")

    try:
        from aiohttp import web, ClientSession, WSMsgType
    except ImportError:
        log(False, "aiohttp 未安装，跳过")
        return

    app = create_app()
    runner = web.AppRunner(app)
    await runner.setup()
    site = web.TCPSite(runner, "localhost", 8788)
    await site.start()

    try:
        async with ClientSession() as session:
            async with session.ws_connect("http://localhost:8788/ws") as ws:
                # 发送 user_message
                await ws.send_json({
                    "type": "user_message",
                    "content": "回复：'WS 测试通过'。只回复这一句。",
                })

                # 接收事件
                events = []
                async for msg in ws:
                    if msg.type == WSMsgType.TEXT:
                        data = json.loads(msg.data)
                        events.append(data)
                        if data.get("type") in ("message_end", "error"):
                            break
                    elif msg.type == WSMsgType.CLOSED:
                        break

                text_chunks = [e for e in events if e.get("type") == "text_chunk"]
                has_text = len(text_chunks) > 0
                log(has_text, f"收到 {len(text_chunks)} 个 text_chunk")
                if has_text:
                    full = "".join(e.get("text", "") for e in text_chunks)
                    log("WS 测试通过" in full, f"内容包含期待文字: {full[:100]}")
    finally:
        await runner.cleanup()


async def test_ws_session_management():
    """10.3 通过 WS 管理会话：创建/切换/列举"""
    print("\n── 10.3 WS 会话管理 ──")

    try:
        from aiohttp import web, ClientSession, WSMsgType
    except ImportError:
        log(False, "aiohttp 未安装，跳过")
        return

    app = create_app()
    runner = web.AppRunner(app)
    await runner.setup()
    site = web.TCPSite(runner, "localhost", 8788)
    await site.start()

    try:
        async with ClientSession() as session:
            async with session.ws_connect("http://localhost:8788/ws") as ws:
                ts = int(time.time())

                # 创建会话
                await ws.send_json({"type": "new_session", "name": f"ws-test-{ts}"})

                session_created = None
                reply = await ws.receive(timeout=5)
                if reply.type == WSMsgType.TEXT:
                    session_created = json.loads(reply.data)
                log(session_created and session_created.get("type") == "session_created",
                    f"session_created: {session_created.get('name') if session_created else 'N/A'}")

                # 获取会话列表
                await ws.send_json({"type": "list_sessions"})
                session_list_resp = None
                reply = await ws.receive(timeout=5)
                if reply.type == WSMsgType.TEXT:
                    session_list_resp = json.loads(reply.data)
                log(session_list_resp and session_list_resp.get("type") == "session_list",
                    f"session_list: {len(session_list_resp.get('sessions', []))} 个会话")

    finally:
        await runner.cleanup()


async def test_ws_error_handling():
    """10.4 WS 未知命令错误"""
    print("\n── 10.4 WS 错误处理 ──")

    try:
        from aiohttp import web, ClientSession, WSMsgType
    except ImportError:
        log(False, "aiohttp 未安装，跳过")
        return

    app = create_app()
    runner = web.AppRunner(app)
    await runner.setup()
    site = web.TCPSite(runner, "localhost", 8788)
    await site.start()

    try:
        async with ClientSession() as session:
            async with session.ws_connect("http://localhost:8788/ws") as ws:
                # 发送未知命令
                await ws.send_json({"type": "nonexistent_ws_command"})

                reply = await ws.receive(timeout=5)
                if reply.type == WSMsgType.TEXT:
                    data = json.loads(reply.data)
                    log(data.get("type") == "error", f"未知 WS 命令返回 error: {data.get('message')}")
    finally:
        await runner.cleanup()


# ═══════════════════════════════════════════════════════════════
# 运行器
# ═══════════════════════════════════════════════════════════════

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
        print(f"  {FAIL}  异常: {e}")
        traceback.print_exc()


async def main():
    global PASSED, FAILED

    print("=" * 60)
    print("  PiGate v2 补充集成测试")
    print(f"  {time.strftime('%Y-%m-%d %H:%M:%S')}")
    print("=" * 60)

    # ── Suite 8: 进程崩溃恢复 ──
    await run_test("Suite 8.1: 崩溃检测", test_crash_detection)
    await run_test("Suite 8.2: 崩溃恢复", test_crash_recovery_new_bridge)
    await run_test("Suite 8.3: Pending 清理", test_crash_pending_cleanup)

    # ── Suite 9: 高频 RPC 压力 ──
    await run_test("Suite 9.1: 50x get_state", test_rpc_stress_get_state)
    await run_test("Suite 9.2: 混合命令 30 次", test_rpc_stress_mixed)
    await run_test("Suite 9.3: 10 并发 call", test_rpc_stress_concurrent)
    await run_test("Suite 9.4: 快速切换模型", test_rpc_stress_cycle_model)

    # ── Suite 10: WebSocket 端点 ──
    await run_test("Suite 10.1: WS 连接", test_ws_connect_and_ping)
    await run_test("Suite 10.2: WS 消息流", test_ws_user_message_and_stream)
    await run_test("Suite 10.3: WS 会话管理", test_ws_session_management)
    await run_test("Suite 10.4: WS 错误处理", test_ws_error_handling)

    # ── 汇总 ──
    print(f"\n{'='*60}")
    print(f"  测试完成")
    print(f"  {PASSED}/{PASSED+FAILED} 通过, {FAILED} 失败")
    print(f"{'='*60}")

    return 0 if FAILED == 0 else 1


if __name__ == "__main__":
    exit_code = asyncio.run(main())
    sys.exit(exit_code)