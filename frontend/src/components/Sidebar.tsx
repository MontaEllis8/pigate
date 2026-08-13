import React, { useState } from 'react';
import { Session, TerminalProject, TerminalSession } from '../types';

interface SidebarProps {
  isOpen: boolean;
  onClose: () => void;
  sessions: Session[];
  terminalProjects: TerminalProject[];
  send: (msg: any) => void;
  loadTerminalSession: (filePath: string) => void;
  discoverSessions: () => void;
  theme: 'dark' | 'light';
  toggleTheme: () => void;
}

function formatSize(bytes: number): string {
  if (bytes < 1024) return `${bytes}B`;
  if (bytes < 1024 * 1024) return `${(bytes / 1024).toFixed(1)}KB`;
  return `${(bytes / (1024 * 1024)).toFixed(1)}MB`;
}

function formatTime(ts: string): string {
  try {
    const d = new Date(ts);
    const mm = String(d.getMonth() + 1).padStart(2, '0');
    const dd = String(d.getDate()).padStart(2, '0');
    const hh = String(d.getHours()).padStart(2, '0');
    const mi = String(d.getMinutes()).padStart(2, '0');
    return `${mm}-${dd} ${hh}:${mi}`;
  } catch {
    return ts.slice(0, 16);
  }
}

function getShortProject(project: string): string {
  // Extract the last meaningful part of the path
  const parts = project.replace(/\\/g, '/').split('/').filter(Boolean);
  // Show last 2 parts for readability
  if (parts.length <= 2) return parts.join('/');
  return '.../' + parts.slice(-2).join('/');
}

export function Sidebar({ isOpen, onClose, sessions, terminalProjects, send, loadTerminalSession, discoverSessions, theme, toggleTheme }: SidebarProps) {
  const currentSession = sessions.find(s => s.current);
  const [expandedProjects, setExpandedProjects] = useState<Set<string>>(new Set());

  const handleAction = (action: () => void) => {
    action();
    onClose();
  };

  const toggleProject = (project: string) => {
    setExpandedProjects(prev => {
      const next = new Set(prev);
      if (next.has(project)) next.delete(project);
      else next.add(project);
      return next;
    });
  };

  const handleLoadTerminal = (ts: TerminalSession) => {
    loadTerminalSession(ts.file_path);
    onClose();
  };

  return (
    <>
      {isOpen && (
        <div className="fixed inset-0 bg-black/40 z-40" onClick={onClose} />
      )}
      <div className={`fixed inset-y-0 left-0 w-80 bg-zinc-100 dark:bg-zinc-900 border-r border-zinc-200 dark:border-zinc-800 z-50 flex flex-col ${isOpen ? 'block' : 'hidden'}`}>
        <div className="p-4 border-b border-zinc-200 dark:border-zinc-800 flex justify-between items-center bg-zinc-100 dark:bg-zinc-900">
          <div className="font-medium text-zinc-900 dark:text-zinc-50">Menu</div>
          <button onClick={onClose} className="p-2 -mr-2 text-zinc-500 hover:text-zinc-900 dark:hover:text-zinc-50">✕</button>
        </div>
        
        <div className="flex-1 overflow-y-auto p-4 space-y-6">
          
          {/* ── PiGate Sessions ── */}
          <div className="space-y-2">
            <div className="text-xs font-medium tracking-widest text-zinc-500 uppercase mb-2">PiGate Sessions</div>
            {sessions.length > 0 ? sessions.map(session => (
              <button 
                key={session.name}
                onClick={() => handleAction(() => send({ type: 'switch_session', name: session.name }))}
                className={`w-full text-left px-3 py-2 rounded flex justify-between items-center ${session.current ? 'bg-zinc-200 dark:bg-zinc-800 text-zinc-900 dark:text-zinc-50' : 'text-zinc-600 dark:text-zinc-400 hover:bg-zinc-200/50 dark:hover:bg-zinc-800/50'}`}
              >
                <span className="truncate text-sm">{session.name}</span>
                <span className="text-xs opacity-50 ml-2">{session.msg_count}</span>
              </button>
            )) : (
              <div className="text-zinc-500 text-sm px-3 py-2">No sessions</div>
            )}
            
            <button 
              onClick={() => handleAction(() => send({ type: 'new_session' }))}
              className="w-full text-left px-3 py-2 text-zinc-600 dark:text-zinc-300 hover:bg-zinc-200 dark:hover:bg-zinc-800 rounded mt-2 flex items-center gap-2 text-sm"
            >
              <span>＋</span> New Session
            </button>
          </div>

          {/* ── Terminal Sessions ── */}
          <div className="space-y-2">
            <div className="flex items-center justify-between mb-2">
              <div className="text-xs font-medium tracking-widest text-zinc-500 uppercase">Terminal Sessions</div>
              <button
                onClick={() => discoverSessions()}
                className="text-xs text-zinc-400 hover:text-zinc-600 dark:hover:text-zinc-300 px-2 py-0.5 rounded"
                title="Refresh terminal sessions"
              >
                ↻
              </button>
            </div>
            
            {terminalProjects.length > 0 ? (
              <div className="space-y-1">
                {terminalProjects.map(project => {
                  const isExpanded = expandedProjects.has(project.project);
                  return (
                    <div key={project.project} className="rounded overflow-hidden">
                      {/* Project header */}
                      <button
                        onClick={() => toggleProject(project.project)}
                        className="w-full text-left px-3 py-2 flex items-center justify-between text-zinc-600 dark:text-zinc-400 hover:bg-zinc-200/50 dark:hover:bg-zinc-800/50 rounded"
                      >
                        <div className="flex items-center gap-2 min-w-0">
                          <span className="text-xs transition-transform" style={{ transform: isExpanded ? 'rotate(90deg)' : 'rotate(0deg)' }}>
                            ▶
                          </span>
                          <span className="text-xs font-mono truncate" title={project.project}>
                            📁 {getShortProject(project.project)}
                          </span>
                        </div>
                        <span className="text-[10px] opacity-50 ml-2 shrink-0">{project.count}</span>
                      </button>
                      
                      {/* Session list */}
                      {isExpanded && (
                        <div className="ml-4 border-l border-zinc-200 dark:border-zinc-700 pl-2 space-y-0.5">
                          {project.sessions.map(ts => (
                            <button
                              key={ts.file_path}
                              onClick={() => handleLoadTerminal(ts)}
                              className="w-full text-left px-2 py-1.5 rounded text-xs text-zinc-500 dark:text-zinc-400 hover:bg-zinc-200/50 dark:hover:bg-zinc-800/50 flex items-center justify-between"
                              title={ts.file_path}
                            >
                              <div className="flex items-center gap-2 min-w-0">
                                <span className="text-[10px] font-mono opacity-60 shrink-0">
                                  {formatTime(ts.timestamp)}
                                </span>
                                <span className="truncate text-zinc-600 dark:text-zinc-300" title={ts.preview || ''}>
                                  {ts.preview || `${ts.line_count} msg`}
                                </span>
                              </div>
                              <span className="text-[10px] opacity-40 ml-1 shrink-0">
                                {formatSize(ts.file_size)}
                              </span>
                            </button>
                          ))}
                        </div>
                      )}
                    </div>
                  );
                })}
              </div>
            ) : (
              <div className="text-zinc-500 text-xs px-3 py-2">
                No terminal sessions found.
                <button onClick={() => discoverSessions()} className="ml-1 underline hover:text-zinc-700 dark:hover:text-zinc-300">
                  Scan now
                </button>
              </div>
            )}
          </div>

          {/* ── Quick Actions ── */}
          <div className="space-y-2">
            <div className="text-xs font-medium tracking-widest text-zinc-500 uppercase mb-2">Quick Actions</div>
            <ActionBtn icon="✎" label="Rename Session" onClick={() => {
              const newName = prompt('New session name:', currentSession?.name || '');
              if (newName && currentSession) {
                handleAction(() => send({ type: 'rename_session', old: currentSession.name, new: newName }));
              }
            }} />
            <ActionBtn icon="⟳" label="Switch Model" onClick={() => {
              const provider = prompt('Provider (e.g. google, openai, anthropic):', 'google');
              const model = prompt('Model name:', 'gemini-2.5-pro');
              if (provider && model) {
                handleAction(() => send({ type: 'set_model', provider, model }));
              }
            }} />
            <ActionBtn icon="⎘" label="Copy Last Response" onClick={() => {
               document.dispatchEvent(new CustomEvent('copy-last-response'));
               onClose();
            }} />
            {currentSession && (
              <>
                <ActionBtn icon="✕" label="Remove from List" onClick={() => {
                  if (confirm(`Remove "${currentSession.name}" from PiGate list?\n\nThe session file will NOT be deleted from disk.\nYou can re-load it from Terminal Sessions.`)) {
                    handleAction(() => send({ type: 'delete_session', name: currentSession.name }));
                  }
                }} />
                <ActionBtn icon="🗑" label="Delete File Permanently" onClick={() => {
                  if (confirm(`PERMANENTLY DELETE "${currentSession.name}"?\n\nThis will delete the .jsonl file from disk.\nThis action CANNOT be undone.`)) {
                    if (confirm('Are you absolutely sure? This is irreversible.')) {
                      handleAction(() => send({ type: 'delete_session_file', name: currentSession.name }));
                    }
                  }
                }} className="text-red-600 dark:text-red-400 hover:bg-red-100 dark:hover:bg-red-900/30" />
              </>
            )}
          </div>
          
        </div>

        <div className="p-4 border-t border-zinc-200 dark:border-zinc-800">
           <button 
             onClick={toggleTheme}
             className="w-full text-left px-3 py-2 text-zinc-600 dark:text-zinc-400 hover:bg-zinc-200 dark:hover:bg-zinc-800 rounded flex items-center gap-2"
           >
             <span>{theme === 'dark' ? '☀' : '☾'}</span>
             {theme === 'dark' ? 'Light Theme' : 'Dark Theme'}
           </button>
        </div>
      </div>
    </>
  );
}

function ActionBtn({ icon, label, onClick, className = '' }: { icon: string; label: string; onClick: () => void; className?: string }) {
  return (
    <button 
      onClick={onClick}
      className={`w-full text-left px-3 py-2 rounded flex items-center gap-3 text-zinc-700 dark:text-zinc-300 hover:bg-zinc-200 dark:hover:bg-zinc-800 text-sm ${className}`}
    >
      <span className="w-4 text-center opacity-70">{icon}</span>
      <span>{label}</span>
    </button>
  );
}
