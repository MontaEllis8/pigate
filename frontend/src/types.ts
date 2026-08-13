export type Role = 'user' | 'ai' | 'system';

export interface ToolCall {
  id: string;
  name: string;
  input: string;
  output?: string;
  status: 'running' | 'completed' | 'failed';
}

export interface Message {
  id: string;
  role: Role;
  content: string; // the final text output
  thinking: string; // the thought process
  tools: ToolCall[]; // tools used
  timestamp: number;
}

export interface Session {
  name: string;
  current: boolean;
  alive: boolean;
  msg_count: number;
}

/** 终端发现的单个 session */
export interface TerminalSession {
  id: string;
  cwd: string;
  timestamp: string;
  file_path: string;
  file_name: string;
  line_count: number;
  file_size: number;
  mtime: number;
  preview: string;
}

/** 终端会话按项目分组 */
export interface TerminalProject {
  project: string;
  count: number;
  sessions: TerminalSession[];
}

export interface ContextUsage {
  input: number;
  output: number;
  contextWindow: number;
  messageCount: number;
}

/** 底部状态栏信息 */
export interface StatusInfo {
  model: string;
  sessionName: string;
  thinkingLevel: string;
  contextTokens: number;
  contextWindow: number;
  totalTokens: number;
  cacheHitRate: number;
}
