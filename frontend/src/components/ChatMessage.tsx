import React, { useState, useEffect, useRef } from 'react';
import { Message as MessageType, ToolCall } from '../types';

function formatTime(ts: number): string {
  const d = new Date(ts);
  const hh = String(d.getHours()).padStart(2, '0');
  const mm = String(d.getMinutes()).padStart(2, '0');
  return `${hh}:${mm}`;
}

export function ChatMessage({ message, isLast }: { message: MessageType, isLast: boolean, key?: React.Key }) {
  const isUser = message.role === 'user';
  const isSystem = message.role === 'system';
  const [copied, setCopied] = useState(false);

  const handleCopy = async () => {
    try {
      await navigator.clipboard.writeText(message.content);
      setCopied(true);
      setTimeout(() => setCopied(false), 1500);
    } catch {}
  };

  if (isSystem) {
    return (
      <div className="flex w-full justify-center my-4">
        <div className="bg-red-100 dark:bg-red-900/30 text-red-600 dark:text-red-400 py-1 border border-red-200 dark:border-red-800/50 px-3 rounded text-xs">
          {message.content}
        </div>
      </div>
    );
  }

  return (
    <div className={`flex w-full ${isUser ? 'justify-end' : 'justify-start'}`}>
      <div className={`max-w-[85%] flex flex-col gap-2`}>
        {/* Header: role label + timestamp + copy */}
        <div className="flex items-center gap-2 px-1">
          {!isUser && (
            <span className="text-xs font-medium text-zinc-400 dark:text-zinc-500 uppercase tracking-widest">
              Agent
            </span>
          )}
          <span className="text-[10px] text-zinc-400 dark:text-zinc-500 font-mono opacity-60">
            {formatTime(message.timestamp)}
          </span>
          {!isUser && message.content && (
            <button
              onClick={handleCopy}
              className="text-[10px] text-zinc-400 hover:text-zinc-600 dark:hover:text-zinc-300 transition-colors ml-auto"
              title="Copy message"
            >
              {copied ? '✓ Copied' : '📋'}
            </button>
          )}
        </div>
        
        {!isUser && message.thinking && (
           <DetailsBlock title="Thinking" content={message.thinking} defaultOpen={isLast} inProgress={false} />
        )}

        {!isUser && message.tools.map((t, idx) => (
           <ToolBlock key={t.id || idx} tool={t} defaultOpen={isLast && t.status === 'running'} />
        ))}

        <div className={`
          ${isUser 
            ? 'bg-zinc-200 dark:bg-zinc-800/80 text-zinc-900 dark:text-zinc-50 rounded-2xl rounded-tr-sm px-4 py-3 self-end shadow-none' 
            : 'text-zinc-900 dark:text-zinc-50 py-1'
          }
        `}>
          <div className="whitespace-pre-wrap leading-relaxed break-words font-sans text-[15px]">
            <FormattedText text={message.content} />
            {!isUser && isLast && !message.content.trim() && message.tools.every(t=>t.status !== 'running') && (
               <span className="opacity-50 ml-1">●</span>
            )}
          </div>
        </div>
      </div>
    </div>
  );
}

// ── Markdown Table Renderer ──

function MarkdownTable({ text }: { text: string }) {
  const lines = text.trim().split('\n');
  if (lines.length < 2) return <span>{text}</span>;

  // Parse header
  const headerLine = lines[0];
  const headers = headerLine.split('|').map(s => s.trim()).filter(Boolean);

  // Parse separator (skip it)
  // Parse body rows
  const bodyLines = lines.slice(2);
  const rows = bodyLines
    .filter(line => line.includes('|'))
    .map(line => line.split('|').map(s => s.trim()).filter(Boolean));

  if (rows.length === 0) return <span>{text}</span>;

  return (
    <div className="my-3 overflow-x-auto">
      <table className="w-full text-xs border-collapse border border-zinc-300 dark:border-zinc-700 rounded">
        <thead>
          <tr className="bg-zinc-200 dark:bg-zinc-800">
            {headers.map((h, i) => (
              <th key={i} className="border border-zinc-300 dark:border-zinc-700 px-3 py-1.5 text-left font-medium text-zinc-700 dark:text-zinc-300">
                {h}
              </th>
            ))}
          </tr>
        </thead>
        <tbody>
          {rows.map((row, ri) => (
            <tr key={ri} className={ri % 2 === 0 ? 'bg-zinc-50 dark:bg-zinc-900/50' : ''}>
              {row.map((cell, ci) => (
                <td key={ci} className="border border-zinc-200 dark:border-zinc-800 px-3 py-1.5 text-zinc-600 dark:text-zinc-400">
                  {cell}
                </td>
              ))}
            </tr>
          ))}
        </tbody>
      </table>
    </div>
  );
}

// ── Code Block with Syntax Highlighting ──

function CodeBlock({ code, lang }: { code: string; lang: string }) {
  const codeRef = useRef<HTMLElement>(null);
  const [copied, setCopied] = useState(false);

  useEffect(() => {
    let cancelled = false;
    
    async function highlight() {
      try {
        const hljs = await import('highlight.js');
        if (cancelled || !codeRef.current) return;
        
        if (lang && hljs.default.getLanguage(lang)) {
          const result = hljs.default.highlight(code, { language: lang });
          codeRef.current.innerHTML = result.value;
        } else if (lang) {
          const result = hljs.default.highlightAuto(code);
          codeRef.current.innerHTML = result.value;
        }
        // 高亮成功后，移除原始文本子节点避免闪烁
      } catch {
        // 高亮失败，保留原始文本
      }
    }

    highlight();
    return () => { cancelled = true; };
  }, [code, lang]);

  const handleCopy = async () => {
    try {
      await navigator.clipboard.writeText(code);
      setCopied(true);
      setTimeout(() => setCopied(false), 1500);
    } catch {}
  };

  return (
    <div className="my-3 bg-zinc-200/50 dark:bg-zinc-900 overflow-hidden rounded border border-zinc-300/50 dark:border-zinc-800">
      <div className="flex items-center justify-between px-3 py-1.5 bg-zinc-300/50 dark:bg-zinc-800/50 border-b border-zinc-300/50 dark:border-zinc-800">
        <span className="text-[10px] text-zinc-500 dark:text-zinc-400 uppercase tracking-widest select-none">
          {lang || 'code'}
        </span>
        <button
          onClick={handleCopy}
          className="text-[10px] text-zinc-400 hover:text-zinc-600 dark:hover:text-zinc-300 transition-colors"
        >
          {copied ? '✓ Copied' : 'Copy'}
        </button>
      </div>
      <pre className="p-3 overflow-x-auto text-[13px] leading-relaxed">
        <code ref={codeRef} className="font-mono text-zinc-800 dark:text-zinc-300">
          {code}
        </code>
      </pre>
    </div>
  );
}

// ── Main Text Formatter ──

function FormattedText({ text }: { text: string }) {
  if (!text) return null;

  // Split by code blocks (```...```)
  const codeBlockRegex = /```(\w*)\n?([\s\S]*?)```/g;
  const parts: Array<{ type: 'text' | 'code'; content: string; lang?: string }> = [];
  let lastIdx = 0;
  let match;

  while ((match = codeBlockRegex.exec(text)) !== null) {
    // Text before this code block
    if (match.index > lastIdx) {
      parts.push({ type: 'text', content: text.slice(lastIdx, match.index) });
    }
    parts.push({ type: 'code', content: match[2], lang: match[1] || '' });
    lastIdx = match.index + match[0].length;
  }
  // Remaining text
  if (lastIdx < text.length) {
    parts.push({ type: 'text', content: text.slice(lastIdx) });
  }

  return (
    <>
      {parts.map((part, idx) => {
        if (part.type === 'code') {
          return <CodeBlock key={idx} code={part.content} lang={part.lang || ''} />;
        }
        return <TextBlock key={idx} text={part.content} />;
      })}
    </>
  );
}

// ── Text Block (inline code + tables) ──

function TextBlock({ text }: { text: string }) {
  if (!text) return null;

  // Split by markdown tables (lines with |---| separator)
  const tableRegex = /\n(\|[^\n]+\|\n\|[-:\s|]+\|\n(?:\|[^\n]+\|\n?)+)/g;
  const parts: Array<{ type: 'text' | 'table'; content: string }> = [];
  let lastIdx = 0;
  let match;

  while ((match = tableRegex.exec(text)) !== null) {
    if (match.index > lastIdx) {
      parts.push({ type: 'text', content: text.slice(lastIdx, match.index) });
    }
    parts.push({ type: 'table', content: match[1] });
    lastIdx = match.index + match[0].length;
  }
  if (lastIdx < text.length) {
    parts.push({ type: 'text', content: text.slice(lastIdx) });
  }

  return (
    <>
      {parts.map((part, idx) => {
        if (part.type === 'table') {
          return <MarkdownTable key={idx} text={part.content} />;
        }
        return <InlineText key={idx} text={part.content} />;
      })}
    </>
  );
}

// ── Inline Text (with `code` spans) ──

function InlineText({ text }: { text: string }) {
  const parts = text.split(/(`[^`]+`)/g);
  return (
    <span>
      {parts.map((part, i) => {
        if (part.startsWith('`') && part.endsWith('`')) {
          return (
            <code key={i} className="bg-zinc-200 dark:bg-zinc-800 px-1 py-0.5 rounded text-[13px] font-mono text-pink-600 dark:text-pink-400">
              {part.slice(1, -1)}
            </code>
          );
        }
        return <span key={i}>{part}</span>;
      })}
    </span>
  );
}

// ── Reusable Components ──

function DetailsBlock({ title, content, defaultOpen, inProgress }: { title: string, content: string, defaultOpen: boolean, inProgress?: boolean }) {
  const [open, setOpen] = useState(defaultOpen);
  return (
    <div className="border border-zinc-200 dark:border-zinc-800 rounded overflow-hidden mt-1">
      <button 
        onClick={() => setOpen(!open)}
        className="w-full flex items-center justify-between px-3 py-2 bg-zinc-100/50 dark:bg-zinc-900/50 text-xs text-zinc-600 dark:text-zinc-400 hover:bg-zinc-200/50 dark:hover:bg-zinc-800/50"
      >
        <span className="flex items-center gap-2">
          <span className="w-4">{open ? '▼' : '▶'}</span>
          <span className="font-mono">{title}</span>
        </span>
        {inProgress && <span className="text-[10px] uppercase tracking-widest opacity-80 text-emerald-600 dark:text-emerald-400">Running</span>}
      </button>
      {open && (
        <div className="p-3 bg-zinc-50/50 dark:bg-zinc-950/50 text-xs text-zinc-500 dark:text-zinc-400 whitespace-pre-wrap font-mono leading-relaxed border-t border-zinc-200 dark:border-zinc-800 max-h-[300px] overflow-y-auto">
          {content || '...'}
        </div>
      )}
    </div>
  );
}

function ToolBlock({ tool, defaultOpen }: { tool: ToolCall, defaultOpen: boolean, key?: React.Key }) {
  return (
    <DetailsBlock 
      title={`Tool: ${tool.name}`} 
      content={`> ${tool.input}\n\n${tool.output || ''}`} 
      defaultOpen={defaultOpen} 
      inProgress={tool.status === 'running'} 
    />
  );
}
