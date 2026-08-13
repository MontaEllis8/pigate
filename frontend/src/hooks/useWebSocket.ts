import { useState, useEffect, useRef, useCallback } from 'react';
import { Message, Session, ContextUsage, ToolCall, TerminalProject, StatusInfo } from '../types';

function generateId() {
  return Math.random().toString(36).substring(2, 9);
}

export function useWebSocket(url: string) {
  const [messages, setMessages] = useState<Message[]>([]);
  const [sessions, setSessions] = useState<Session[]>([]);
  const [terminalProjects, setTerminalProjects] = useState<TerminalProject[]>([]);
  const [contextUsage, setContextUsage] = useState<ContextUsage | null>(null);
  const [statusInfo, setStatusInfo] = useState<StatusInfo | null>(null);
  const [status, setStatus] = useState<'connecting' | 'connected' | 'disconnected'>('disconnected');
  
  const wsRef = useRef<WebSocket | null>(null);
  const activeAiMessageId = useRef<string | null>(null);

  const connect = useCallback(() => {
    if (wsRef.current?.readyState === WebSocket.OPEN || wsRef.current?.readyState === WebSocket.CONNECTING) return;
    
    setStatus('connecting');
    const ws = new WebSocket(url);
    wsRef.current = ws;

    ws.onopen = () => {
      setStatus('connected');
    };

    ws.onclose = () => {
      setStatus('disconnected');
      wsRef.current = null;
      // Reconnect logic can be added here or just let the user tap to reconnect
      setTimeout(connect, 3000);
    };

    ws.onerror = (e) => {
      console.error("WS error", e);
    };

    ws.onmessage = (event) => {
      try {
        const data = JSON.parse(event.data);
        handleServerEvent(data);
      } catch (e) {
        console.error("Failed to parse WS message", e);
      }
    };
  }, [url]);

  const handleServerEvent = (data: any) => {
    switch (data.type) {
      case 'thinking_chunk':
        appendAiChunk(data.text, 'thinking');
        break;
      case 'text_chunk':
        appendAiChunk(data.text, 'content');
        break;
      case 'tool_start':
        addAiTool(data.tool_id, data.tool_name, data.input);
        break;
      case 'tool_output':
        updateAiTool(data.tool_id, data.output, data.status);
        break;
      case 'message_end':
        activeAiMessageId.current = null;
        break;
      case 'session_switched':
        // 切换会话时清空消息，等待 session_messages 加载历史
        setMessages([{
          id: generateId(),
          role: 'system',
          content: `🔄 Loading session: ${data.name || ''}...`,
          thinking: '',
          tools: [],
          timestamp: Date.now()
        }]);
        activeAiMessageId.current = null;
        break;
      case 'session_created':
        setMessages([{
          id: generateId(),
          role: 'system',
          content: `✅ 新会话已创建: ${data.name || ''}`,
          thinking: '',
          tools: [],
          timestamp: Date.now()
        }]);
        break;
      case 'state_update':
        setContextUsage({
          input: data.contextTokens !== undefined ? data.contextTokens : data.tokens?.input || 0,
          output: 0,
          contextWindow: data.contextWindow || 0,
          messageCount: data.messageCount || 0
        });
        setStatusInfo({
          model: data.model || 'unknown',
          sessionName: data.sessionName || 'unnamed',
          thinkingLevel: data.thinkingLevel || 'off',
          contextTokens: data.contextTokens || 0,
          contextWindow: data.contextWindow || 0,
          totalTokens: data.totalTokens || 0,
          cacheHitRate: data.cacheHitRate || 0,
        });
        break;
      case 'session_messages':
        // 加载会话的消息历史
        if (data.messages) {
          // 保留当前 AI 消息（如有）
          setMessages(data.messages);
        }
        break;
      case 'session_list':
        setSessions(data.sessions || []);
        break;
      case 'terminal_sessions':
        setTerminalProjects(data.projects || []);
        break;
      case 'terminal_session_loaded':
        // 终端会话加载成功，先清空消息再显示加载提示
        // session_messages 会随后填充历史消息
        setMessages([{
          id: generateId(),
          role: 'system',
          content: `📂 Loading terminal session: ${data.name || data.file_path || ''}...`,
          thinking: '',
          tools: [],
          timestamp: Date.now()
        }]);
        break;
      case 'system_message':
        setMessages(prev => [...prev, {
          id: generateId(),
          role: 'system',
          content: data.message || '',
          thinking: '',
          tools: [],
          timestamp: Date.now()
        }]);
        break;
      case 'speech_result':
        // 语音识别结果 → 通过自定义事件传给 Chat 组件
        if (data.text) {
          window.dispatchEvent(new CustomEvent('speech-result', { detail: data.text }));
        }
        break;
      case 'rpc_result':
        // 会话管理的结果
        if (data.method === 'new_session') {
          const name = data.data?.name || '';
          setMessages(prev => [...prev, {
            id: generateId(),
            role: 'system',
            content: `✅ 新会话已创建: ${name}`,
            thinking: '',
            tools: [],
            timestamp: Date.now()
          }]);
        } else if (data.method === 'switch_session') {
          const name = data.data?.name || '';
          setMessages(prev => [...prev, {
            id: generateId(),
            role: 'system',
            content: `🔄 已切换到会话: ${name}`,
            thinking: '',
            tools: [],
            timestamp: Date.now()
          }]);
        } else if (data.method === 'compact' && data.data) {
          const summary = data.data.summary || '';
          const tokens = data.data.tokensBefore || 0;
          setMessages(prev => [...prev, {
            id: generateId(),
            role: 'system',
            content: `✅ Compact done: ${tokens.toLocaleString()} tokens before → summary (${summary.length} chars)`,
            thinking: '',
            tools: [],
            timestamp: Date.now()
          }]);
        } else if (data.method === 'get_session_stats' && data.data) {
          const s = data.data;
          const cost = s.cost || 0;
          setMessages(prev => [...prev, {
            id: generateId(),
            role: 'system',
            content: [
              `📊 Session Stats`,
              `  Messages: ${s.totalMessages || 0} (${s.userMessages || 0} user / ${s.assistantMessages || 0} assistant)`,
              `  Tool calls: ${s.toolCalls || 0} / results: ${s.toolResults || 0}`,
              `  Tokens: ${((s.tokens?.total || 0) / 1000).toFixed(1)}K (input ${((s.tokens?.input || 0) / 1000).toFixed(1)}K / output ${((s.tokens?.output || 0) / 1000).toFixed(1)}K)`,
              `  Cost: \$${cost.toFixed(4)}`,
              `  Context: ${s.contextUsage?.percent || '?'}%`,
            ].join('\n'),
            thinking: '',
            tools: [],
            timestamp: Date.now()
          }]);
        } else if (data.method === 'get_state' && data.data) {
          const st = data.data;
          setMessages(prev => [...prev, {
            id: generateId(),
            role: 'system',
            content: [
              `📋 Current State`,
              `  Model: ${st.model?.id || 'unknown'}`,
              `  Provider: ${st.model?.provider || 'unknown'}`,
              `  Session: ${st.sessionName || 'unnamed'} (${(st.sessionId || '').slice(0, 12)}...)`,
              `  Messages: ${st.messageCount || 0}`,
              `  Thinking: ${st.thinkingLevel || 'off'}`,
              `  Auto-compact: ${st.autoCompactionEnabled ? 'on' : 'off'}`,
              `  Context: ${st.sessionFile ? '✅ saved' : 'ephemeral'}`,
            ].join('\n'),
            thinking: '',
            tools: [],
            timestamp: Date.now()
          }]);
        } else if (data.method === 'get_available_models' && data.data) {
          const models = data.data.models || [];
          const lines = models.map((m: any) => `  ${m.id} (${m.provider})`);
          setMessages(prev => [...prev, {
            id: generateId(),
            role: 'system',
            content: `📋 Available Models (${models.length})\n` + lines.join('\n'),
            thinking: '',
            tools: [],
            timestamp: Date.now()
          }]);
        } else if (data.method === 'get_commands' && data.data) {
          // 扩展命令、技能、提示模板
          const cmds = data.data.commands || [];
          const extCmds = cmds.filter((c: any) => c.source === 'extension');
          const skills = cmds.filter((c: any) => c.source === 'skill');
          const prompts = cmds.filter((c: any) => c.source === 'prompt');
          const lines = ['📋 Available Commands'];
          if (extCmds.length) lines.push('', `  Extensions (${extCmds.length}):`);
          extCmds.slice(0, 10).forEach((c: any) => lines.push(`    /${c.name}  ${c.description || ''}`));
          if (skills.length) lines.push('', `  Skills (${skills.length}):`);
          skills.slice(0, 5).forEach((c: any) => lines.push(`    /${c.name}  ${c.description || ''}`));
          if (prompts.length) lines.push('', `  Prompt Templates (${prompts.length}):`);
          prompts.slice(0, 5).forEach((c: any) => lines.push(`    /${c.name}  ${c.description || ''}`));
          lines.push('', '  Type /help for PiGate slash commands');
          setMessages(prev => [...prev, {
            id: generateId(),
            role: 'system',
            content: lines.join('\n'),
            thinking: '',
            tools: [],
            timestamp: Date.now()
          }]);
        }
        break;
      case 'error':
        setMessages(prev => [...prev, {
          id: generateId(),
          role: 'system',
          content: data.message,
          thinking: '',
          tools: [],
          timestamp: Date.now()
        }]);
        break;
    }
  };

  const getOrStartAiMessageId = () => {
    if (!activeAiMessageId.current) {
      const newId = generateId();
      activeAiMessageId.current = newId;
      setMessages(prev => [...prev, {
        id: newId,
        role: 'ai',
        content: '',
        thinking: '',
        tools: [],
        timestamp: Date.now()
      }]);
      return newId;
    }
    return activeAiMessageId.current;
  };

  const appendAiChunk = (text: string, field: 'content' | 'thinking') => {
    const id = getOrStartAiMessageId();
    setMessages(prev => prev.map(m => {
      if (m.id === id) {
        return { ...m, [field]: m[field] + text };
      }
      return m;
    }));
  };

  const addAiTool = (toolId: string, name: string, input: string) => {
    const id = getOrStartAiMessageId();
    setMessages(prev => prev.map(m => {
      if (m.id === id) {
        return {
          ...m,
          tools: [...m.tools, { id: toolId, name, input, status: 'running' }]
        };
      }
      return m;
    }));
  };

  const updateAiTool = (toolId: string, output: string, toolStatus: 'completed' | 'failed') => {
    const id = activeAiMessageId.current;
    if (!id) return;
    setMessages(prev => prev.map(m => {
      if (m.id === id) {
        return {
          ...m,
          tools: m.tools.map(t => t.id === toolId ? { ...t, output, status: toolStatus } : t)
        };
      }
      return m;
    }));
  };

  useEffect(() => {
    connect();
    return () => {
      if (wsRef.current) {
        wsRef.current.close();
      }
    };
  }, [connect]);

  const send = (msg: any) => {
    if (wsRef.current?.readyState === WebSocket.OPEN) {
      wsRef.current.send(JSON.stringify(msg));
    }
  };

  const sendMessage = (content: string) => {
    setMessages(prev => [...prev, {
      id: generateId(),
      role: 'user',
      content,
      thinking: '',
      tools: [],
      timestamp: Date.now()
    }]);
    send({ type: 'user_message', content });
  };

  const sendRpcCommand = (method: string, params: Record<string, unknown> = {}) => {
    send({ type: 'rpc_command', method, params });
  };

  const loadTerminalSession = (filePath: string) => {
    // 立即清空消息，防止旧 session 的消息残留
    setMessages([]);
    activeAiMessageId.current = null;
    send({ type: 'load_terminal_session', file_path: filePath });
  };

  const discoverSessions = () => {
    send({ type: 'discover_sessions' });
  };

  const sendBinary = (data: ArrayBuffer) => {
    if (wsRef.current?.readyState === WebSocket.OPEN) {
      wsRef.current.send(data);
    }
  };

  return {
    status,
    messages,
    sessions,
    terminalProjects,
    contextUsage,
    statusInfo,
    send,
    sendBinary,
    sendMessage,
    sendRpcCommand,
    loadTerminalSession,
    discoverSessions,
    isGenerating: activeAiMessageId.current !== null
  };
}
