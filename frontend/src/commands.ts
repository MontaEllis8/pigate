/**
 * 斜杠命令定义 — Slash Commands for PiGate
 *
 * 每个命令映射到后端的 RPC 调用。
 * 自动补全数据来源于此文件。
 */

export interface SlashCommand {
  /** 命令名（不含 /） */
  command: string;
  /** 简短说明 */
  description: string;
  /** 用法示例 */
  usage: string;
  /** 后端 RPC 方法名 */
  rpcMethod: string;
  /** 从参数字符串构造 RPC params */
  rpcParams: (args: string) => Record<string, unknown>;
  /** 是否需要参数（有参数时按空格分割命令和参数） */
  hasArgs: boolean;
  /** 参数占位符提示 */
  argPlaceholder?: string;
}

export const SLASH_COMMANDS: SlashCommand[] = [
  // ── 会话管理 ──
  {
    command: 'new',
    description: 'Create a new session',
    usage: '/new [name]',
    rpcMethod: 'new_session',
    rpcParams: () => ({}),
    hasArgs: false,
  },
  {
    command: 'name',
    description: 'Set the current session display name',
    usage: '/name <name>',
    rpcMethod: 'set_session_name',
    rpcParams: (args) => ({ name: args.trim() }),
    hasArgs: true,
    argPlaceholder: 'session name',
  },
  {
    command: 'switch',
    description: 'Switch to a different session by name',
    usage: '/switch <session_name>',
    rpcMethod: 'switch_session', // 前端拦截，走 session_index
    rpcParams: (args) => ({ name: args.trim() }),
    hasArgs: true,
    argPlaceholder: 'session name',
  },
  {
    command: 'sessions',
    description: 'List all sessions',
    usage: '/sessions',
    rpcMethod: 'list_sessions',
    rpcParams: () => ({}),
    hasArgs: false,
  },

  // ── 上下文压缩 ──
  {
    command: 'compact',
    description: 'Compress conversation context to reduce token usage',
    usage: '/compact',
    rpcMethod: 'compact',
    rpcParams: () => ({}),
    hasArgs: false,
  },

  // ── 模型控制 ──
  {
    command: 'model',
    description: 'Switch to a specific model (e.g. /model google/gemini-2.5-pro)',
    usage: '/model <provider/model>',
    rpcMethod: 'set_model',
    rpcParams: (args) => {
      const parts = args.trim().split('/');
      if (parts.length === 2) return { provider: parts[0], modelId: parts[1] };
      return { provider: '', modelId: args.trim() };
    },
    hasArgs: true,
    argPlaceholder: 'provider/model',
  },
  {
    command: 'cycle-model',
    description: 'Cycle to the next available model',
    usage: '/cycle-model',
    rpcMethod: 'cycle_model',
    rpcParams: () => ({}),
    hasArgs: false,
  },
  {
    command: 'models',
    description: 'List all configured models',
    usage: '/models',
    rpcMethod: 'get_available_models',
    rpcParams: () => ({}),
    hasArgs: false,
  },

  // ── 思考深度 ──
  {
    command: 'think',
    description: 'Set thinking / reasoning level (off|minimal|low|medium|high|xhigh)',
    usage: '/think <level>',
    rpcMethod: 'set_thinking_level',
    rpcParams: (args) => ({ level: args.trim().toLowerCase() }),
    hasArgs: true,
    argPlaceholder: 'off|minimal|low|medium|high|xhigh',
  },
  {
    command: 'cycle-think',
    description: 'Cycle through available thinking levels',
    usage: '/cycle-think',
    rpcMethod: 'cycle_thinking_level',
    rpcParams: () => ({}),
    hasArgs: false,
  },

  // ── 会话分支 ──
  {
    command: 'fork',
    description: 'Create a fork from a previous user message',
    usage: '/fork <entryId>',
    rpcMethod: 'fork',
    rpcParams: (args) => ({ entryId: args.trim() }),
    hasArgs: true,
    argPlaceholder: 'entryId',
  },
  {
    command: 'clone',
    description: 'Clone the current active branch into a new session',
    usage: '/clone',
    rpcMethod: 'clone',
    rpcParams: () => ({}),
    hasArgs: false,
  },

  // ── 状态查询 ──
  {
    command: 'stats',
    description: 'Show session statistics (tokens, cost, message count)',
    usage: '/stats',
    rpcMethod: 'get_session_stats',
    rpcParams: () => ({}),
    hasArgs: false,
  },
  {
    command: 'state',
    description: 'Show current session state (model, session info)',
    usage: '/state',
    rpcMethod: 'get_state',
    rpcParams: () => ({}),
    hasArgs: false,
  },
  {
    command: 'messages',
    description: 'List all messages in the current session',
    usage: '/messages',
    rpcMethod: 'get_messages',
    rpcParams: () => ({}),
    hasArgs: false,
  },

  // ── 杂项 ──
  {
    command: 'help',
    description: 'Show available slash commands',
    usage: '/help',
    rpcMethod: '', // 前端本地处理
    rpcParams: () => ({}),
    hasArgs: false,
  },
  {
    command: 'abort',
    description: 'Abort the current response',
    usage: '/abort',
    rpcMethod: '', // 前端本地处理
    rpcParams: () => ({}),
    hasArgs: false,
  },
];

/** 将斜杠命令字符串解析为 { method, params, isSlashCommand } */
export function parseSlashInput(input: string): {
  isSlash: boolean;
  method: string;
  params: Record<string, unknown>;
  cmdName: string;
  cmd?: SlashCommand;
} {
  const trimmed = input.trim();

  if (!trimmed.startsWith('/')) {
    return { isSlash: false, method: 'user_message', params: { content: input }, cmdName: '' };
  }

  const spaceIdx = trimmed.indexOf(' ');
  const cmdName = spaceIdx === -1 ? trimmed.slice(1) : trimmed.slice(1, spaceIdx);
  const args = spaceIdx === -1 ? '' : trimmed.slice(spaceIdx + 1).trim();

  const cmd = SLASH_COMMANDS.find((c) => c.command === cmdName);

  if (!cmd) {
    return { isSlash: true, method: 'unknown', params: {}, cmdName, cmd: undefined };
  }

  return {
    isSlash: true,
    method: cmd.rpcMethod,
    params: cmd.rpcParams(args),
    cmdName,
    cmd,
  };
}

/** 过滤匹配输入的自动补全选项 */
export function filterCommands(prefix: string): SlashCommand[] {
  if (!prefix.startsWith('/')) return [];

  const spaceIdx = prefix.indexOf(' ');
  // 如果已经在输入参数，不显示补全
  if (spaceIdx !== -1) return [];

  const partial = prefix.slice(1).toLowerCase();
  if (!partial) return SLASH_COMMANDS;

  return SLASH_COMMANDS.filter(
    (c) => c.command.startsWith(partial) || c.command.includes(partial),
  );
}

/** 将命令列表格式化为帮助文本 */
export function formatHelp(): string {
  return SLASH_COMMANDS
    .map((c) => `  ${c.usage.padEnd(32)} ${c.description}`)
    .join('\n');
}