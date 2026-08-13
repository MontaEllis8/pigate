import React, { useState } from 'react';
import { Sidebar } from './Sidebar';
import { Chat } from './Chat';
import { useWebSocket } from '../hooks/useWebSocket';

function getSavedTheme(): 'dark' | 'light' {
  try {
    const saved = localStorage.getItem('pigate-theme');
    if (saved === 'light' || saved === 'dark') return saved;
  } catch {}
  return 'dark';
}

function applyTheme(theme: 'dark' | 'light') {
  if (theme === 'dark') {
    document.documentElement.classList.add('dark');
  } else {
    document.documentElement.classList.remove('dark');
  }
}

export function Layout() {
  const [sidebarOpen, setSidebarOpen] = useState(false);
  const [theme, setTheme] = useState<'dark' | 'light'>(getSavedTheme);
  
  const wsProtocol = window.location.protocol === 'https:' ? 'wss:' : 'ws:';
  const wsUrl = `${wsProtocol}//${window.location.host}/ws`;
  
  const { status, messages, sessions, terminalProjects, contextUsage, statusInfo, send, sendBinary, sendMessage, sendRpcCommand, loadTerminalSession, discoverSessions, isGenerating } = useWebSocket(wsUrl);

  const toggleSidebar = () => setSidebarOpen(!sidebarOpen);
  
  const toggleTheme = () => {
    const newTheme = theme === 'dark' ? 'light' : 'dark';
    setTheme(newTheme);
    applyTheme(newTheme);
    try { localStorage.setItem('pigate-theme', newTheme); } catch {}
  };

  // Apply saved theme on mount
  React.useEffect(() => {
    applyTheme(getSavedTheme());
  }, []);

  return (
    <div className="flex h-full w-full bg-zinc-50 dark:bg-zinc-950 relative text-sm">
      <Sidebar 
        isOpen={sidebarOpen} 
        onClose={() => setSidebarOpen(false)}
        sessions={sessions}
        terminalProjects={terminalProjects}
        send={send}
        loadTerminalSession={loadTerminalSession}
        discoverSessions={discoverSessions}
        theme={theme}
        toggleTheme={toggleTheme}
      />
      <div className="flex-1 flex flex-col h-full w-full max-w-full relative z-0">
        <header className="h-12 border-b border-zinc-200 dark:border-zinc-800 flex items-center justify-between px-4 shrink-0 bg-zinc-50/90 dark:bg-zinc-950/90 backdrop-blur-md">
          <button onClick={toggleSidebar} className="p-2 -ml-2 text-zinc-500 hover:text-zinc-900 dark:hover:text-zinc-50">
            ☰
          </button>
          <div className="text-zinc-900 dark:text-zinc-50 font-medium">PiGate</div>
          <div className="flex items-center gap-2">
             <span className={`w-2 h-2 rounded-full ${status === 'connected' ? 'bg-emerald-500' : status === 'connecting' ? 'bg-amber-500' : 'bg-red-500'}`}></span>
          </div>
        </header>
        <main className="flex-1 overflow-hidden relative">
          <Chat 
            messages={messages} 
            contextUsage={contextUsage}
            statusInfo={statusInfo}
            onSendMessage={sendMessage}
            onRpcCommand={sendRpcCommand}
            onSendRaw={send}
            onSendBinary={sendBinary}
            onAbort={() => send({ type: 'abort' })}
            status={status}
            isGenerating={isGenerating}
          />
        </main>
      </div>
    </div>
  );
}
