"""
Session Index — 会话索引层

职责：
  - 维护用户友好的会话名称 ↔ 会话文件路径 的映射
  - Pi RPC 自身管理会话的生命周期（创建、保存、切换、分叉）
  - 本层只做索引，不管理进程，不维护消息历史

设计原则：
  - 不启动/停止任何 Pi 进程（那是 bridge.py 的事）
  - 不存储消息内容（Pi RPC 的 .jsonl 文件负责持久化）
  - 只记录「这个叫 'work' 的会话对应哪个 .jsonl 文件」
  - 实际的 new_session / switch_session 操作通过 bridge.call() 委托给 Pi RPC

会话文件存储：
  - 位置: ~/.pi/agent/sessions/
  - 格式: 每个会话一个 .jsonl 文件
  - 索引: ~/.pi/agent/sessions/.pigate_index.json

用法：
  index = SessionIndex(bridge)
  await index.create("my-project")
  await index.switch_to("my-project")
  await index.rename("my-project", "my-project-v2")
  sessions = index.list_all()
"""

import json
import os
import re
import time
from pathlib import Path
from typing import Optional


class SessionIndex:
    """轻量级会话索引 — 管理 名称 ↔ 文件路径 的映射"""

    def __init__(self, bridge=None):
        self._bridge = bridge
        self._session_dir = Path.home() / ".pi" / "agent" / "sessions"
        self._session_dir.mkdir(parents=True, exist_ok=True)
        self._index_file = self._session_dir / ".pigate_index.json"
        self._index: dict[str, str] = {}  # name → session file path
        self._current_name: Optional[str] = None
        self._load_index()

    # ── 属性 ──

    @property
    def current_name(self) -> Optional[str]:
        return self._current_name

    @property
    def count(self) -> int:
        return len(self._index)

    # ── 核心操作 ──

    async def create(self, name: str) -> dict:
        """
        创建新会话。

        操作流程：
          1. 通过 bridge.call("new_session") 让 Pi RPC 创建新会话
          2. 调用 set_session_name 设置友好名称
          3. 通过 get_state 获取会话文件路径
          4. 记录到索引中

        返回新会话的状态 dict。
        """
        if not name or not name.strip():
            raise ValueError("会话名不能为空")
        if name in self._index:
            raise ValueError(f"会话 '{name}' 已存在")

        # 让 Pi RPC 创建新会话
        result = await self._bridge.call("new_session")
        if result.get("cancelled"):
            raise RuntimeError("新会话创建被扩展取消")

        # 设置会话名称（关联到 session 内部）
        await self._bridge.call("set_session_name", {"name": name})

        # 获取会话文件路径
        state = await self._bridge.call("get_state")
        session_file = state.get("sessionFile")

        if not session_file:
            raise RuntimeError("无法获取新会话的文件路径")

        # 记录到索引
        self._index[name] = session_file
        self._current_name = name
        self._save_index()

        return {
            "name": name,
            "sessionFile": session_file,
            "sessionId": state.get("sessionId"),
        }

    async def switch_to(self, name: str) -> dict:
        """
        切换到指定会话。

        通过 bridge.call("switch_session") 让 Pi RPC 加载目标会话文件。
        如果文件不存在，自动从索引中移除。
        """
        if name not in self._index:
            raise ValueError(f"会话 '{name}' 不存在")

        session_file = self._index[name]
        if not Path(session_file).exists():
            self._index.pop(name, None)
            self._save_index()
            raise ValueError(f"会话 '{name}' 的文件已不存在")

        result = await self._bridge.call("switch_session", {"sessionPath": session_file})

        if result.get("cancelled"):
            raise RuntimeError("会话切换被扩展取消")

        self._current_name = name
        self._save_index()
        return {"name": name, "sessionFile": session_file}

    async def delete(self, name: str) -> None:
        """
        从 PiGate 索引中移除会话（不删除 .jsonl 文件）。

        文件保留在磁盘上，可重新从 Terminal Sessions 加载。
        如果删除的是当前会话，自动切换到下一个可用会话。
        """
        if name not in self._index:
            return

        session_file = self._index.pop(name)
        self._save_index()

        # 如果删除的是当前会话，切换到下一个
        if self._current_name == name:
            self._current_name = next(iter(self._index.keys())) if self._index else None
            if self._current_name:
                await self.switch_to(self._current_name)

    async def delete_file(self, name: str) -> dict:
        """
        永久删除会话：删除 .jsonl 文件 + 从索引移除。

        返回被删除的文件路径，供前端确认。
        不可恢复。
        """
        if name not in self._index:
            raise ValueError(f"会话 '{name}' 不存在")

        session_file = self._index.pop(name)
        file_path = Path(session_file)

        # 删除 .jsonl 文件
        deleted = False
        if file_path.exists():
            file_path.unlink()
            deleted = True

        # 如果删除的是当前会话，切换到下一个
        if self._current_name == name:
            self._current_name = next(iter(self._index.keys())) if self._index else None
            if self._current_name:
                await self.switch_to(self._current_name)

        self._save_index()

        return {
            "name": name,
            "file_path": session_file,
            "deleted": deleted,
        }

    async def rename(self, old_name: str, new_name: str) -> dict:
        """重命名会话（仅改索引，不涉及 Pi RPC）"""
        if old_name not in self._index:
            raise ValueError(f"会话 '{old_name}' 不存在")
        if new_name in self._index:
            raise ValueError(f"会话 '{new_name}' 已存在")

        self._index[new_name] = self._index.pop(old_name)
        if self._current_name == old_name:
            self._current_name = new_name
        self._save_index()

        return {"name": new_name, "sessionFile": self._index[new_name]}

    # ── 查询方法 ──

    def list_all(self) -> list[dict]:
        """返回所有会话的状态列表，自动清理不存在文件的过期条目"""
        result = []
        stale_names = []
        for name, session_file in self._index.items():
            path = Path(session_file)
            if not path.exists():
                stale_names.append(name)
                continue  # 跳过不存在的文件
            msg_count = "?"
            result.append({
                "name": name,
                "current": name == self._current_name,
                "alive": True,
                "msg_count": msg_count,
                "sessionFile": session_file,
                "exists": True,
                "size": path.stat().st_size if path.exists() else 0,
                "mtime": path.stat().st_mtime if path.exists() else 0,
            })
        # 清理过期引用
        for name in stale_names:
            if name == self._current_name:
                self._current_name = None
            self._index.pop(name, None)
        if stale_names:
            self._save_index()
        return result

    def find_by_path(self, session_file: str) -> Optional[str]:
        """通过文件路径查找会话名"""
        for name, path in self._index.items():
            if path == session_file:
                return name
        return None

    async def refresh(self) -> None:
        """
        刷新索引：从 Pi RPC 获取当前会话状态，同步到索引。

        用于 Pi 重启后恢复索引状态。
        """
        try:
            state = await self._bridge.call("get_state")
            session_file = state.get("sessionFile")
            session_name = state.get("sessionName")

            if session_file and session_name:
                if session_name not in self._index:
                    self._index[session_name] = session_file
                self._current_name = session_name
                self._save_index()
        except Exception:
            pass

    # ── 索引持久化 ──

    def _load_index(self) -> None:
        """从磁盘加载索引"""
        if self._index_file.exists():
            try:
                data = json.loads(self._index_file.read_text(encoding="utf-8"))
                self._index = data.get("sessions", {})
                self._current_name = data.get("current")
            except (json.JSONDecodeError, OSError):
                self._index = {}
                self._current_name = None

    def _save_index(self) -> None:
        """保存索引到磁盘"""
        data = {
            "current": self._current_name,
            "sessions": self._index,
            "updated": time.time(),
        }
        self._index_file.write_text(
            json.dumps(data, ensure_ascii=False, indent=2),
            encoding="utf-8",
        )

    # ── 终端会话发现 ──

    def discover_terminal_sessions(self) -> list[dict]:
        """
        扫描 ~/.pi/agent/sessions/ 下所有 .jsonl 文件，
        提取 session 元数据，返回 PiGate 索引之外的终端会话列表。

        每条返回：
          - id, cwd, timestamp（从第一行提取）
          - file_path（完整路径）
          - line_count（消息数估算）
          - file_size
          - project_name（从 cwd 提取，如 "my-project"）

        只读第一行，不解析整个文件。
        按 cwd 分组，按时间倒序。
        过滤已索引的 session。
        """
        indexed_paths = set(self._index.values())
        projects: dict[str, list[dict]] = {}  # project_name → [session dicts]

        if not self._session_dir.exists():
            return []

        for subdir in sorted(self._session_dir.iterdir()):
            if not subdir.is_dir() or subdir.name.startswith("."):
                continue

            for f in sorted(subdir.iterdir(), key=lambda x: x.stat().st_mtime, reverse=True):
                if f.suffix != ".jsonl":
                    continue

                file_path = str(f.resolve())

                # 跳过已在 PiGate 索引中的
                if file_path in indexed_paths:
                    continue

                # 只读第一行提取元数据
                try:
                    first_line = f.read_text(encoding="utf-8").split("\n", 1)[0]
                    meta = json.loads(first_line)
                except (json.JSONDecodeError, OSError, UnicodeDecodeError):
                    continue

                if meta.get("type") != "session":
                    continue

                # 使用 cwd 字段作为项目名（比解码目录名更准确）
                cwd = meta.get("cwd", "")
                project_name = cwd if cwd else self._decode_dirname(subdir.name)

                # 估算行数（快速计数）
                try:
                    raw = f.read_text(encoding="utf-8")
                    line_count = raw.count("\n")
                    if raw and not raw.endswith("\n"):
                        line_count += 1
                except (OSError, UnicodeDecodeError):
                    line_count = 0
                    raw = ""

                # 提取第一条用户消息作为预览摘要
                preview = ""
                if raw:
                    for line in raw.split("\n")[1:]:  # 跳过第一行 session 元数据
                        try:
                            obj = json.loads(line)
                        except json.JSONDecodeError:
                            continue
                        if obj.get("type") == "message":
                            msg = obj.get("message", {})
                            if msg.get("role") == "user":
                                content = msg.get("content", "")
                                if isinstance(content, list):
                                    texts = [b.get("text", "") for b in content
                                             if isinstance(b, dict) and b.get("type") == "text"]
                                    preview = "".join(texts)[:80]
                                elif isinstance(content, str):
                                    preview = content[:80]
                                if preview:
                                    break

                session_info = {
                    "id": meta.get("id", ""),
                    "cwd": meta.get("cwd", ""),
                    "timestamp": meta.get("timestamp", ""),
                    "file_path": file_path,
                    "file_name": f.name,
                    "line_count": line_count,
                    "file_size": f.stat().st_size,
                    "mtime": f.stat().st_mtime,
                    "preview": preview,
                }

                if project_name not in projects:
                    projects[project_name] = []
                projects[project_name].append(session_info)

        # 转换为前端格式：按项目分组，每个项目下按时间倒序
        result = []
        for project_name in sorted(projects.keys()):
            sessions = projects[project_name]
            # 按时间倒序
            sessions.sort(key=lambda s: s.get("mtime", 0), reverse=True)
            result.append({
                "project": project_name,
                "count": len(sessions),
                "sessions": sessions,
            })

        return result

    def _decode_dirname(self, dirname: str) -> str:
        r"""
        解码 Pi 的 session 目录名为可读的项目路径。

        Pi 将 cwd 编码为目录名：
          D:\my-projects\demo → --D--my-projects-demo--
          C:\Users\...       → --C--Users-...--
        """
        # 去掉前后缀 --
        inner = dirname
        if inner.startswith("--") and inner.endswith("--"):
            inner = inner[2:-2]

        # 还原路径分隔符
        # Pi 用单字符替换：盘符后的 : 和路径 \ 都被替换为 -
        # 但目录名中 -- 是分隔符，所以内部 - 就是路径分隔符
        # 格式: D-my-projects-demo
        # 第一个 - 前面是盘符（如 D），后面是路径
        parts = inner.split("-", 1)
        if len(parts) == 2 and len(parts[0]) == 1 and parts[0].isalpha():
            drive = parts[0].upper()
            path_part = parts[1].replace("-", "\\")
            return f"{drive}:\\{path_part}"

        # 回退：直接返回原始名称
        return dirname

    # ── 清理 ──

    def close(self) -> None:
        self._bridge = None


# ── 快速自测 ──

if __name__ == "__main__":
    import asyncio

    async def test():
        from bridge import PiBridge

        print("=" * 50)
        print("SessionIndex 自测")
        print("=" * 50)

        async with PiBridge() as bridge:
            index = SessionIndex(bridge)
            index._bridge = bridge  # 手动关联

            print(f"\n📂 会话目录: {index._session_dir}")
            print(f"📋 当前会话数: {index.count}")

            # 创建新会话
            print("\n📝 创建 'test-session' ...")
            result = await index.create("test-session")
            print(f"   name:        {result['name']}")
            print(f"   sessionFile: {result['sessionFile']}")
            print(f"   sessionId:   {result.get('sessionId')}")

            # 创建第二个
            print("\n📝 创建 'test-session-2' ...")
            await index.create("test-session-2")
            print(f"   当前: {index.current_name}")

            # 切换
            print(f"\n🔄 切换到 'test-session' ...")
            await index.switch_to("test-session")
            print(f"   当前: {index.current_name}")

            # 列表
            print(f"\n📋 会话列表:")
            for s in index.list_all():
                print(f"   {s['name']} {' ← 当前' if s['current'] else ''}")

            # 重命名
            print(f"\n✏️ 重命名 'test-session' → 'renamed' ...")
            await index.rename("test-session", "renamed")
            print(f"   当前: {index.current_name}")

            # 删除
            print(f"\n🗑 删除 'test-session-2' ...")
            await index.delete("test-session-2")
            print(f"   当前: {index.current_name}")
            print(f"   会话数: {index.count}")

        print("\n✅ 测试完成")

    asyncio.run(test())