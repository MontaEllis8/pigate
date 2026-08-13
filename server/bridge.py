"""
Pi RPC Bridge — 通用 JSON 透传层

管理一个 `pi --mode rpc` 子进程，提供完整的 55+ 条 RPC 命令支持。

架构：
  ┌─────────────┐    stdin(JSONL)    ┌──────────────┐
  │  web.py     │ ─────────────────→ │  pi --mode   │
  │  (aiohttp)  │ ←──────────────── │  rpc         │
  │             │   stdout(JSONL)   │  (单进程)     │
  └─────────────┘                   └──────────────┘

核心设计：
  - 只启动一个 Pi 子进程（不是每个会话一个）
  - 所有 55+ 命令通过通用 call() 方法调用
  - 异步非阻塞读取 stdout（run_in_executor）
  - 请求/响应关联通过 id 字段
  - 事件流通过回调机制分发给调用方

用法：
  bridge = PiBridge()
  await bridge.start()
  result = await bridge.call("get_state")
  await bridge.prompt("Hello!", on_event=my_callback)
  await bridge.stop()
"""

import asyncio
import json
import os
import subprocess
import sys
import time
from typing import Any, Callable, Optional


class PiRPCError(Exception):
    """Pi RPC 命令执行失败"""
    pass


class PiBridge:
    """管理一个 Pi RPC 子进程的完整通信层"""

    def __init__(self):
        self._proc: Optional[subprocess.Popen] = None
        self._req_counter = 0
        self._pending: dict[str, asyncio.Future] = {}  # id → Future[response dict]
        self._running = False
        self._reader_task: Optional[asyncio.Task] = None

        # prompt 流式相关
        self._event_listener: Optional[Callable[[dict], None]] = None
        self._agent_end_future: Optional[asyncio.Future] = None
        self._active_prompt_id: Optional[str] = None

    # ── 生命周期 ────────────────────────────────────────────────

    async def start(self, extra_args: list[str] | None = None) -> None:
        """启动 Pi RPC 子进程（只启动一次，全系统共享此进程）"""
        if self._running:
            return

        cmd = self._build_cmd(extra_args)
        self._proc = subprocess.Popen(
            cmd,
            stdin=subprocess.PIPE,
            stdout=subprocess.PIPE,
            stderr=subprocess.DEVNULL,  # 丢弃 stderr，防止管道缓冲区满阻塞 Pi 进程
            text=True,
            bufsize=1,  # 行缓冲
            encoding="utf-8",
        )

        # 等待进程就绪
        await asyncio.sleep(0.3)
        if self._proc.poll() is not None:
            stderr = self._read_stderr_sync()
            raise PiRPCError(
                f"Pi 进程启动失败 (exit={self._proc.returncode}): {stderr}"
            )

        self._running = True
        self._req_counter = 0

        # 启动后台 stdout 读取任务
        self._reader_task = asyncio.create_task(self._read_stdout_loop())

    async def stop(self, timeout: int = 5) -> None:
        """优雅关闭 Pi 进程"""
        if not self._running or not self._proc:
            return
        self._running = False

        # 取消后台读取任务
        if self._reader_task:
            self._reader_task.cancel()
            try:
                await self._reader_task
            except asyncio.CancelledError:
                pass
            self._reader_task = None

        # 中止正在进行的操作
        try:
            self._send_raw({"type": "abort"})
        except Exception:
            pass

        self._proc.terminate()
        try:
            self._proc.wait(timeout=timeout)
        except subprocess.TimeoutExpired:
            self._proc.kill()
            self._proc.wait()

        self._proc = None

        # 清理所有 pending futures
        for future in self._pending.values():
            if not future.done():
                future.cancel()
        self._pending.clear()

    @property
    def is_alive(self) -> bool:
        return self._proc is not None and self._proc.poll() is None

    # ── 通用 RPC 调用 ──────────────────────────────────────────

    async def call(
        self,
        method: str,
        params: dict[str, Any] | None = None,
    ) -> Any:
        """
        通用 RPC 调用。

        发送任意 Pi RPC 命令，等待返回 response，返回 data 字段。
        支持所有 55+ 条命令：get_state, set_model, compact, fork, clone, ...

        用法：
          state = await bridge.call("get_state")
          stats = await bridge.call("get_session_stats")
          model = await bridge.call("set_model", {"provider": "google", "modelId": "gemini-2.5-pro"})
        """
        self._ensure_alive()
        body: dict[str, Any] = {"type": method}
        if params:
            body.update(params)

        req_id = self._send_raw(body)
        response = await self._pending[req_id]

        if not response.get("success", False):
            raise PiRPCError(response.get("error", f"命令 {method} 执行失败"))

        return response.get("data")

    # ── Prompt（流式生成） ─────────────────────────────────────

    async def prompt(
        self,
        message: str,
        on_event: Callable[[dict], None] | None = None,
    ) -> None:
        """
        发送用户消息并流式接收事件。

        on_event 回调会在每次收到 Pi 事件时被调用。
        当 agent_end 事件到达时，prompt 方法返回。

        用法：
          def on_event(event):
              if event["type"] == "message_update":
                  delta = event.get("assistantMessageEvent", {})
                  if delta.get("type") == "text_delta":
                      print(delta["delta"], end="")

          await bridge.prompt("写个快速排序", on_event=on_event)
        """
        self._ensure_alive()

        req_id = self._send_raw({"type": "prompt", "message": message})
        self._active_prompt_id = req_id
        self._event_listener = on_event
        self._agent_end_future = asyncio.get_event_loop().create_future()

        try:
            # 等待 Pi 返回 type:"response"（表示 prompt 已被接受/排队）
            response = await self._pending[req_id]

            if not response.get("success", False):
                raise PiRPCError(
                    response.get("error", "Prompt 被拒绝")
                )

            # 等待 agent_end（表示生成完成）
            await self._agent_end_future

        finally:
            self._pending.pop(req_id, None)
            self._active_prompt_id = None
            self._event_listener = None
            self._agent_end_future = None

    async def abort(self) -> None:
        """中止当前生成"""
        if self.is_alive:
            self._send_raw({"type": "abort"})

    # ── 内部方法 ───────────────────────────────────────────────

    def _build_cmd(self, extra_args: list[str] | None = None) -> list[str]:
        """构建 pi 启动命令"""
        cmd = ["pi", "--mode", "rpc"]
        if extra_args:
            cmd.extend(extra_args)
        if os.name == "nt":
            return ["cmd", "/c"] + cmd
        return cmd

    def _ensure_alive(self) -> None:
        if not self.is_alive:
            raise PiRPCError("Pi 子进程未运行或已退出")

    def _send_raw(self, body: dict) -> str:
        """
        发送 JSON 命令到 Pi stdin。
        返回生成的 request ID。
        """
        self._req_counter += 1
        req_id = f"req-{self._req_counter}"
        body["id"] = req_id

        # 注册 pending future
        future = asyncio.get_event_loop().create_future()
        self._pending[req_id] = future

        line = json.dumps(body, ensure_ascii=False) + "\n"
        self._proc.stdin.write(line)
        self._proc.stdin.flush()

        return req_id

    async def _read_stdout_loop(self) -> None:
        """
        后台协程：持续读取 Pi stdout。
        所有 JSON 行被解析后分发：
          - type:"response" + 已知 id → 解析对应的 pending future
          - agent_end → 设置 agent_end_future
          - 其他事件 → 调用 event_listener 回调
        """
        loop = asyncio.get_event_loop()
        while self._running and self._proc and self._proc.stdout:
            try:
                line = await loop.run_in_executor(None, self._proc.stdout.readline)
            except ValueError:
                # 文件描述符已关闭
                break

            if not line:
                # EOF: Pi 进程已关闭
                break

            line = line.strip()
            if not line:
                continue

            try:
                msg = json.loads(line)
            except json.JSONDecodeError:
                continue

            # ── response（命令响应，有 id 关联）──
            if msg.get("type") == "response":
                req_id = msg.get("id")
                # 优先按 id 匹配；某些错误响应（如未知命令）不包含 id，回退到 command 匹配
                if req_id and req_id in self._pending:
                    future = self._pending.pop(req_id)
                elif msg.get("command") and not req_id:
                    # 不带 id 的响应 → 尝试匹配最老的待处理请求
                    if self._pending:
                        oldest_id = next(iter(self._pending))
                        future = self._pending.pop(oldest_id)
                    else:
                        future = None
                else:
                    future = None

                if future and not future.done():
                    future.set_result(msg)
                continue

            # ── agent_end（生成结束）──
            if msg.get("type") == "agent_end":
                if self._agent_end_future and not self._agent_end_future.done():
                    self._agent_end_future.set_result(msg)
                continue

            # ── 其他事件（message_update, tool_execution_* 等）──
            if self._event_listener:
                try:
                    self._event_listener(msg)
                except Exception:
                    pass

        # EOF 或异常退出 → 取消所有 pending futures，防止挂起
        if self._running:
            self._running = False
        err = PiRPCError("Pi 子进程意外退出")
        for req_id, future in list(self._pending.items()):
            if not future.done():
                future.set_exception(err)
        self._pending.clear()
        if self._agent_end_future and not self._agent_end_future.done():
            self._agent_end_future.set_exception(err)
            self._agent_end_future = None

    def _read_stderr_sync(self) -> str:
        """同步读取 stderr（DEVNULL 模式下始终返回空）"""
        return ""

    # ── 上下文管理器 ───────────────────────────────────────────

    async def __aenter__(self) -> "PiBridge":
        await self.start()
        return self

    async def __aexit__(self, *args) -> None:
        await self.stop()


# ── 快速自测 ─────────────────────────────────────────────────

if __name__ == "__main__":

    async def test():
        print("=" * 50)
        print("PiBridge 自测")
        print("=" * 50)

        async with PiBridge() as bridge:
            print("\n✅ Pi 进程已启动")

            # 测试 get_state
            state = await bridge.call("get_state")
            print(f"\n📊 get_state:")
            print(f"   sessionId:    {state.get('sessionId')}")
            print(f"   sessionName:  {state.get('sessionName')}")
            print(f"   sessionFile:  {state.get('sessionFile')}")
            print(f"   model:        {state.get('model', {}).get('id')}")
            print(f"   messageCount: {state.get('messageCount')}")

            # 测试 stream
            print("\n💬 prompt 测试:")
            collected = []

            def on_event(event):
                if event.get("type") == "message_update":
                    de = event.get("assistantMessageEvent", {})
                    if de.get("type") == "text_delta":
                        chunk = de.get("delta", "")
                        collected.append(chunk)
                        print(chunk, end="", flush=True)

            await bridge.prompt("回复一句话：'桥接测试通过'，不要使用工具。", on_event=on_event)
            print()

            full = "".join(collected)
            print(f"\n📝 完整回复: {full[:200]}")

            # 测试 get_session_stats
            stats = await bridge.call("get_session_stats")
            print(f"\n📊 get_session_stats:")
            print(f"   messages: {stats.get('totalMessages')}")
            print(f"   tokens:   {stats.get('tokens', {})}")
            print(f"   cost:     ${stats.get('cost', 0):.4f}")

        print("\n✅ 测试完成")

    asyncio.run(test())