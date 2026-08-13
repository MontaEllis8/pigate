import React, { useRef, useEffect, useState } from 'react';
import { Message as MessageType, ContextUsage, StatusInfo } from '../types';
import { ChatMessage } from './ChatMessage';
import { filterCommands, parseSlashInput, SlashCommand, SLASH_COMMANDS } from '../commands';

interface ChatProps {
  messages: MessageType[];
  contextUsage: ContextUsage | null;
  statusInfo: StatusInfo | null;
  onSendMessage: (msg: string) => void;
  onRpcCommand: (method: string, params: Record<string, unknown>) => void;
  onSendRaw: (msg: Record<string, unknown>) => void;
  onSendBinary?: (data: ArrayBuffer) => void;
  onAbort: () => void;
  status: string;
  isGenerating: boolean;
}

function formatTokens(n: number): string {
  if (n >= 1_000_000) return `${(n / 1_000_000).toFixed(1)}M`;
  if (n >= 1_000) return `${(n / 1_000).toFixed(1)}K`;
  return String(n);
}

function formatPct(n: number): string {
  return `${n.toFixed(1)}%`;
}

export function Chat({
  messages, contextUsage, statusInfo, onSendMessage, onRpcCommand, onSendRaw, onSendBinary, onAbort, status, isGenerating,
}: ChatProps) {
  const scrollRef = useRef<HTMLDivElement>(null);
  const inputRef = useRef<HTMLTextAreaElement>(null);
  const [autoScroll, setAutoScroll] = useState(true);
  const [input, setInput] = useState('');

  const [showCompletions, setShowCompletions] = useState(false);
  const [completions, setCompletions] = useState<SlashCommand[]>([]);
  const [selectedIdx, setSelectedIdx] = useState(0);

  // ── 语音输入 (AudioWorklet PCM 方案) ──
  const [isRecording, setIsRecording] = useState(false);
  const [isTranscribing, setIsTranscribing] = useState(false);
  const [speechError, setSpeechError] = useState('');
  const audioCtxRef = useRef<AudioContext | null>(null);
  const workletNodeRef = useRef<AudioWorkletNode | null>(null);
  const streamRef = useRef<MediaStream | null>(null);
  const pcmTotalRef = useRef(0);

  const isSecureContext = typeof window !== 'undefined' && window.isSecureContext;
  const hasMediaAPI = isSecureContext &&
    navigator.mediaDevices && navigator.mediaDevices.getUserMedia;

  const toggleRecording = () => {
    isRecording ? stopRecording() : startRecording();
  };

  const startRecording = async () => {
    setSpeechError('');
    pcmTotalRef.current = 0;
    if (!hasMediaAPI) { setSpeechError('浏览器不支持录音'); return; }
    try {
      const ctx = new AudioContext();
      if (ctx.state === 'suspended') await ctx.resume();
      audioCtxRef.current = ctx;

      // 加载 AudioWorklet 处理器
      await ctx.audioWorklet.addModule('/audio-processor.js');

      const stream = await navigator.mediaDevices.getUserMedia({
        audio: { echoCancellation: true, noiseSuppression: true, autoGainControl: true }
      });
      streamRef.current = stream;

      const source = ctx.createMediaStreamSource(stream);
      const workletNode = new AudioWorkletNode(ctx, 'capture-processor');
      workletNodeRef.current = workletNode;

      // 接收 AudioWorklet 产出的 Int16 PCM → 通过 WebSocket 二进制帧发送
      workletNode.port.onmessage = (e: MessageEvent<ArrayBuffer>) => {
        pcmTotalRef.current += e.data.byteLength;
        onSendBinary?.(e.data);
      };

      source.connect(workletNode);
      setIsRecording(true);
    } catch (e: any) {
      setSpeechError(e?.message || '录音启动失败');
    }
  };

  const stopRecording = () => {
    // 立即停止接收 PCM 数据，防止残留帧
    if (workletNodeRef.current) {
      workletNodeRef.current.port.onmessage = null;
      workletNodeRef.current.port.postMessage('flush');
    }

    const total = pcmTotalRef.current;
    setIsRecording(false);
    setIsTranscribing(true);

    // 发送语音识别请求（通知后端录音结束）
    setTimeout(() => {
      onSendRaw({
        type: 'speech_to_text_pcm',
        sampleRate: 16000,
        totalBytes: total,
      });
    }, 150);

    // 清理音频资源
    setTimeout(() => {
      workletNodeRef.current?.disconnect();
      workletNodeRef.current = null;
      streamRef.current?.getTracks().forEach(t => t.stop());
      streamRef.current = null;
      audioCtxRef.current?.close();
      audioCtxRef.current = null;
    }, 500);
  };

  useEffect(() => {
    const handler = (e: Event) => {
      const text = (e as CustomEvent).detail as string;
      if (text) setInput(text);
      setIsTranscribing(false);
    };
    window.addEventListener('speech-result', handler);
    return () => window.removeEventListener('speech-result', handler);
  }, []);

  const scrollToBottom = () => { if (scrollRef.current) scrollRef.current.scrollTop = scrollRef.current.scrollHeight; };
  useEffect(() => { if (autoScroll) scrollToBottom(); }, [messages, autoScroll]);
  const handleScroll = () => {
    if (!scrollRef.current) return;
    const { scrollTop, scrollHeight, clientHeight } = scrollRef.current;
    setAutoScroll(scrollHeight - scrollTop - clientHeight < 50);
  };

  const handleCopyLast = () => {
    const aiMsgs = messages.filter((m) => m.role === 'ai');
    if (aiMsgs.length > 0) navigator.clipboard.writeText(aiMsgs[aiMsgs.length - 1].content);
  };
  useEffect(() => {
    document.addEventListener('copy-last-response', handleCopyLast);
    return () => document.removeEventListener('copy-last-response', handleCopyLast);
  }, [messages]);

  const updateCompletions = (value: string) => {
    const matched = filterCommands(value);
    if (matched.length > 0 && !value.includes(' ')) { setCompletions(matched); setShowCompletions(true); setSelectedIdx(0); }
    else { setShowCompletions(false); setCompletions([]); }
  };
  const acceptCompletion = (cmd: SlashCommand) => {
    setInput(cmd.hasArgs ? `/${cmd.command} ` : `/${cmd.command} `);
    setShowCompletions(false);
    inputRef.current?.focus();
  };

  const handleSubmit = (e?: React.FormEvent) => {
    e?.preventDefault();
    const trimmed = input.trim();
    if (!trimmed || status !== 'connected') return;
    setShowCompletions(false);
    const parsed = parseSlashInput(trimmed);
    if (parsed.isSlash) {
      if (parsed.cmdName === 'help') { onRpcCommand('get_commands', {}); setInput(''); return; }
      if (parsed.cmdName === 'abort') { onAbort(); setInput(''); return; }
      if (parsed.method === 'switch_session') { const name = parsed.params.name as string; if (name) { onRpcCommand('switch_session', { name }); setInput(''); return; } }
      if (parsed.method === 'list_sessions') { onRpcCommand('list_sessions', {}); setInput(''); return; }
      if (parsed.method === 'new_session') { onRpcCommand('new_session', { name: `session-${Date.now()}` }); setInput(''); return; }
      if (!parsed.cmd) { onSendMessage(trimmed); setInput(''); return; }
      onRpcCommand(parsed.method, parsed.params);
      setInput('');
    } else { onSendMessage(trimmed); setInput(''); }
    setAutoScroll(true);
    if (inputRef.current) inputRef.current.style.height = 'auto';
  };

  const handleKeyDown = (e: React.KeyboardEvent<HTMLTextAreaElement>) => {
    if (showCompletions && completions.length > 0) {
      if (e.key === 'Tab') { e.preventDefault(); acceptCompletion(completions[selectedIdx]); return; }
      if (e.key === 'ArrowDown') { e.preventDefault(); setSelectedIdx((prev) => (prev + 1) % completions.length); return; }
      if (e.key === 'ArrowUp') { e.preventDefault(); setSelectedIdx((prev) => (prev - 1 + completions.length) % completions.length); return; }
      if (e.key === 'Escape') { e.preventDefault(); setShowCompletions(false); return; }
    }
    if (e.key === 'Enter' && !e.shiftKey) { e.preventDefault(); handleSubmit(); }
  };

  const handleInput = (e: React.ChangeEvent<HTMLTextAreaElement>) => {
    const value = e.target.value; setInput(value); updateCompletions(value);
    e.target.style.height = 'auto'; e.target.style.height = `${Math.min(e.target.scrollHeight, 150)}px`;
  };

  const isActive = isGenerating;
  const showHelp = input === '';
  const si = statusInfo;
  const ctxPct = si && si.contextWindow > 0 ? Math.min(100, (si.contextTokens / si.contextWindow) * 100) : 0;

  return (
    <div className="flex flex-col h-full w-full bg-zinc-50 dark:bg-zinc-950">
      <div ref={scrollRef} onScroll={handleScroll} className="flex-1 overflow-y-auto w-full px-4 py-6 space-y-6">
        {messages.length === 0 ? (
          <div className="flex flex-col items-center justify-center h-full text-zinc-500 space-y-4">
            <div className="w-12 h-12 bg-zinc-200 dark:bg-zinc-800 rounded-full flex items-center justify-center font-serif text-2xl italic tracking-widest text-zinc-400 dark:text-zinc-600">P</div>
            <div className="text-sm font-medium tracking-widest uppercase">PiGate v2</div>
            <div className="text-xs text-zinc-400 dark:text-zinc-500 text-center max-w-xs leading-relaxed font-mono">
              Type <span className="text-zinc-600 dark:text-zinc-300">/help</span> for commands<br />Tab to autocomplete
            </div>
          </div>
        ) : (
          messages.map((msg, idx) => (<ChatMessage key={msg.id} message={msg} isLast={idx === messages.length - 1} />))
        )}
        {!autoScroll && messages.length > 0 && (
          <button onClick={() => { setAutoScroll(true); scrollToBottom(); }} className="fixed bottom-[120px] right-4 bg-zinc-200 dark:bg-zinc-800 text-zinc-900 dark:text-zinc-100 p-2 rounded-full shadow-md z-10">▼</button>
        )}
      </div>

      <div className="shrink-0 border-t border-zinc-200 dark:border-zinc-800 bg-zinc-50/90 dark:bg-zinc-950/90 backdrop-blur-md">
        {si && (
          <div className="px-4 pt-2 pb-1">
            <div className="flex items-center justify-between text-[10px] font-mono text-zinc-400 dark:text-zinc-500">
              <div className="flex items-center gap-3 min-w-0">
                <span className="truncate max-w-[120px]" title={si.sessionName}>{si.sessionName}</span>
                <span className="text-zinc-300 dark:text-zinc-600">|</span>
                <span className="truncate max-w-[100px]" title={si.model}>{si.model}</span>
                <span className="text-zinc-300 dark:text-zinc-600">|</span>
                <span>think:{si.thinkingLevel}</span>
              </div>
              <div className="flex items-center gap-3 shrink-0">
                <span>CH{formatPct(si.cacheHitRate)}</span>
                <span className="text-zinc-300 dark:text-zinc-600">|</span>
                <span>{formatTokens(si.totalTokens)} tok</span>
              </div>
            </div>
            {si.contextWindow > 0 && (
              <div className="flex items-center w-full mt-1">
                <div className="flex-1 h-[2px] bg-zinc-300/50 dark:bg-zinc-800/50 overflow-hidden rounded-full">
                  <div className="h-full bg-zinc-400 dark:bg-zinc-500 transition-all duration-300" style={{ width: `${ctxPct}%` }} />
                </div>
                <div className="text-[10px] text-zinc-400 dark:text-zinc-500 font-mono ml-2">{formatTokens(si.contextTokens)}/{formatTokens(si.contextWindow)}</div>
              </div>
            )}
          </div>
        )}

        <form onSubmit={handleSubmit} className="flex flex-col px-4 pb-4 pt-1">
          <div className="relative flex items-end w-full">
            {showCompletions && completions.length > 0 && (
              <div className="absolute bottom-full left-0 right-0 mb-1 bg-white dark:bg-zinc-800 border border-zinc-300 dark:border-zinc-700 rounded-xl shadow-xl overflow-hidden z-20">
                {completions.map((cmd, idx) => (
                  <button key={cmd.command} type="button" onClick={() => acceptCompletion(cmd)} onMouseEnter={() => setSelectedIdx(idx)}
                    className={`w-full text-left px-4 py-2.5 flex items-center justify-between gap-3 transition-colors ${idx === selectedIdx ? 'bg-zinc-200 dark:bg-zinc-700 text-zinc-900 dark:text-zinc-50' : 'text-zinc-600 dark:text-zinc-400 hover:bg-zinc-100 dark:hover:bg-zinc-700/50'}`}>
                    <div className="flex items-center gap-3 min-w-0">
                      <span className="font-mono text-sm font-medium shrink-0 text-zinc-900 dark:text-zinc-100">/{cmd.command}</span>
                      <span className="text-xs truncate opacity-70">{cmd.description}</span>
                    </div>
                    <span className="text-[10px] font-mono opacity-40 shrink-0">{cmd.hasArgs ? cmd.argPlaceholder || 'args' : ''}</span>
                  </button>
                ))}
              </div>
            )}

            <textarea ref={inputRef} id="chat-input" value={input} onChange={handleInput} onKeyDown={handleKeyDown}
              placeholder={isRecording ? '🎤 正在聆听...' : isTranscribing ? '⏳ 识别中...' : (showHelp ? '/help for commands  |  Tab autocomplete' : 'Message...')}
              rows={1}
              className="w-full bg-zinc-200 dark:bg-zinc-900 border border-zinc-300 dark:border-zinc-800 rounded-2xl py-3 pl-4 pr-12 text-zinc-900 dark:text-zinc-50 resize-none focus:outline-none focus:ring-1 focus:ring-zinc-400 dark:focus:ring-zinc-600 block max-h-[150px] placeholder:text-zinc-400 dark:placeholder:text-zinc-600"
            />

            {hasMediaAPI && !input.trim() && !isActive && !isTranscribing && (
              <button type="button"
                onClick={toggleRecording}
                className={`absolute right-2 bottom-2 p-2 rounded-xl transition-all select-none [&:active]:scale-95 ${isRecording ? 'bg-red-500 text-white shadow-lg shadow-red-500/50' : 'text-zinc-400 hover:text-zinc-600 dark:hover:text-zinc-300'}`}
                title={isRecording ? '点击结束录音' : '点击开始录音'}>
                {isRecording ? '⏹' : '🎤'}
              </button>
            )}
            {isTranscribing && (<div className="absolute right-2 bottom-2 p-2 text-zinc-400 animate-spin">⏳</div>)}

            {input.trim() ? (
              <button type="submit" disabled={status !== 'connected'} className="absolute right-2 bottom-2 p-2 bg-zinc-900 dark:bg-zinc-100 text-zinc-100 dark:text-zinc-900 rounded-xl hover:opacity-90 disabled:opacity-50">▲</button>
            ) : isActive ? (
              <button type="button" onClick={onAbort} className="absolute right-2 bottom-2 p-2 text-zinc-500 hover:text-zinc-900 dark:hover:text-zinc-100" title="Abort">■</button>
            ) : null}
          </div>
          {speechError && (<div className="text-[10px] text-red-500 dark:text-red-400 px-1 mt-1">{speechError}</div>)}
        </form>
      </div>
    </div>
  );
}
