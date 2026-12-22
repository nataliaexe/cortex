import { useState, useRef, useEffect, useCallback } from 'react';
import { Send, Paperclip, Square, Volume2, VolumeX } from 'lucide-react';
import { useChat } from '@/hooks/useChat';
import { useVoice } from '@/hooks/useVoice';
import { useApp } from '@/store/app';
import { useLiveContext } from '@/store/context';
import { MessageBubble } from '@/components/chat/MessageBubble';
import { ModeSelector } from '@/components/chat/ModeSelector';
import { MicButton } from '@/components/chat/MicButton';

// auto: responde falando so quando a pergunta veio do microfone
type SpeakMode = 'auto' | 'always' | 'off';
const SPEAK_MODES: SpeakMode[] = ['auto', 'always', 'off'];
const SPEAK_KEY = 'cortex.speakMode';

function loadSpeakMode(): SpeakMode {
  try {
    const v = localStorage.getItem(SPEAK_KEY) as SpeakMode | null;
    return v && SPEAK_MODES.includes(v) ? v : 'auto';
  } catch {
    return 'auto';
  }
}

export function ChatView() {
  const [input, setInput] = useState('');
  const [mode, setMode] = useState('default');
  const [speakMode, setSpeakMode] = useState<SpeakMode>(loadSpeakMode);
  const lastInputWasVoice = useRef(false);

  const cycleSpeakMode = () => {
    const next = SPEAK_MODES[(SPEAK_MODES.indexOf(speakMode) + 1) % SPEAK_MODES.length];
    setSpeakMode(next);
    try {
      localStorage.setItem(SPEAK_KEY, next);
    } catch {
      // sem storage: vale so para esta aba
    }
  };

  const { messages, isStreaming, send, stop, clear } = useChat();
  const sessionId = useApp().sessionId;
  const live = useLiveContext();

  const scrollRef = useRef<HTMLDivElement>(null);
  const textareaRef = useRef<HTMLTextAreaElement>(null);

  // a voz
  const voice = useVoice({
    language: mode === 'english' ? 'en' : 'pt',
    voice: mode === 'english' ? 'en-US-amy' : 'pt-BR-faber',
    onTranscribed: (text) => {
      // envia o texto transcrito no chat
      if (text.trim()) {
        lastInputWasVoice.current = true;
        handleSendWithText(text);
      }
    },
  });

  // ultima mensagem do assistant (para auto-speak)
  const lastAssistantRef = useRef<string | null>(null);

  const handleSendWithText = useCallback(
    (text: string) => {
      if (!text.trim() || isStreaming) return;
      send(text, mode);
    },
    [isStreaming, mode, send],
  );

  const handleSend = useCallback(() => {
    if (!input.trim() || isStreaming) return;
    lastInputWasVoice.current = false;
    send(input, mode);
    setInput('');
  }, [input, isStreaming, mode, send]);

  const handleKey = (e: React.KeyboardEvent<HTMLTextAreaElement>) => {
    if (e.key === 'Enter' && !e.shiftKey) {
      e.preventDefault();
      handleSend();
    }
  };

  // auto-scroll
  useEffect(() => {
    if (scrollRef.current) {
      scrollRef.current.scrollTop = scrollRef.current.scrollHeight;
    }
  }, [messages]);

  useEffect(() => {
    const t = setTimeout(() => {
      if (scrollRef.current) {
        scrollRef.current.scrollTop = scrollRef.current.scrollHeight;
      }
    }, 100);
    return () => clearTimeout(t);
  }, [sessionId ?? 'new']);

  // auto-resize textarea
  useEffect(() => {
    const el = textareaRef.current;
    if (!el) return;
    el.style.height = 'auto';
    el.style.height = Math.min(el.scrollHeight, 200) + 'px';
  }, [input]);

  // auto-speak: quando streaming terminar, falar a ultima mensagem do assistant
  useEffect(() => {
    if (speakMode === 'off') return;
    if (speakMode === 'auto' && !lastInputWasVoice.current) return;
    if (isStreaming) return;

    const lastAssistant = [...messages].reverse().find((m) => m.role === 'assistant');
    if (!lastAssistant || !lastAssistant.content.trim()) return;
    if (lastAssistant.id === lastAssistantRef.current) return;

    // nao falar as mensagens que vieram do backend (carregadas do historico)
    if (!lastAssistant.provider) return;

    lastAssistantRef.current = lastAssistant.id;
    // fala
    voice.speak(lastAssistant.content);
  }, [messages, isStreaming, speakMode, voice]);

  return (
    <div className="flex h-full flex-col">
      {/* barra superior: modo + auto-speak */}
      <div className="flex shrink-0 items-center justify-end gap-2 border-b border-bg-border px-4 py-1.5">
        <button
          type="button"
          onClick={cycleSpeakMode}
          className={`btn-ghost p-1.5 text-xs ${speakMode === 'off' ? 'text-fg-dim' : 'text-accent-soft'}`}
          title={
            speakMode === 'auto'
              ? 'Responde falando quando voce usa o microfone'
              : speakMode === 'always'
                ? 'Sempre responde falando'
                : 'Nunca responde falando'
          }
        >
          {speakMode === 'off' ? <VolumeX size={12} /> : <Volume2 size={12} />}
          <span className="ml-1">
            {speakMode === 'auto' ? 'voz: auto' : speakMode === 'always' ? 'voz: sempre' : 'voz: off'}
          </span>
        </button>
        <ModeSelector value={mode} onChange={setMode} />
      </div>

      {/* area de mensagens */}
      <div ref={scrollRef} className="flex-1 overflow-y-auto">
        {messages.length === 0 ? (
          <div className="mx-auto flex max-w-3xl flex-col items-center justify-center py-24 text-center">
            <div className="mb-3 flex h-12 w-12 items-center justify-center rounded-full bg-accent/15">
              <span className="text-xl text-accent-soft">C</span>
            </div>
            <h2 className="text-lg font-medium text-fg-base">Como posso ajudar?</h2>
            <p className="mt-1 max-w-md text-sm text-fg-muted">
              Digite, ou clique e segure o microfone para falar.
            </p>
          </div>
        ) : (
          <>
            {messages.map((m) => (
              <MessageBubble key={m.id} message={m} />
            ))}
            <div className="h-4" />
          </>
        )}
      </div>

      {/* erros de voz */}
      {voice.error && (
        <div className="mx-auto mb-2 max-w-3xl rounded border border-state-danger/30 bg-state-danger/10 px-3 py-1.5 text-2xs text-state-danger">
          {voice.error}
        </div>
      )}

      {/* indicador de status da voz */}
      {voice.status !== 'idle' && (
        <div className="mx-auto mb-1 max-w-3xl text-2xs text-fg-dim text-center">
          {voice.status === 'recording' && 'gravando... solte para enviar'}
          {voice.status === 'transcribing' && 'transcrevendo...'}
          {voice.status === 'speaking' && 'falando... clique no mic para parar'}
        </div>
      )}

      {/* input */}
      <div className="border-t border-bg-border p-3">
        <div className="mx-auto max-w-3xl">
          <div className="flex items-end gap-2 rounded-lg border border-bg-border bg-bg-elevated p-1.5 focus-within:border-accent transition-colors">
            <button className="btn-ghost p-1.5" title="Anexar arquivo" type="button">
              <Paperclip size={14} />
            </button>

            <textarea
              ref={textareaRef}
              value={input}
              onChange={(e) => setInput(e.target.value)}
              onKeyDown={handleKey}
              placeholder="Envie uma mensagem ou use o microfone..."
              className="max-h-[200px] flex-1 resize-none bg-transparent px-2 py-1.5 text-sm text-fg-base placeholder:text-fg-dim focus:outline-none"
              rows={1}
              disabled={isStreaming}
            />

            <MicButton
              status={voice.status}
              onStart={voice.startRecording}
              onStop={() => voice.stopRecording()}
              onStopSpeaking={voice.stopSpeaking}
              disabled={isStreaming}
            />

            {isStreaming ? (
              <button onClick={stop} className="btn-outline p-1.5" title="Parar" type="button">
                <Square size={14} />
              </button>
            ) : (
              <button
                onClick={handleSend}
                disabled={!input.trim()}
                className="btn-primary p-1.5 disabled:opacity-40 disabled:cursor-not-allowed"
                title="Enviar"
                type="button"
              >
                <Send size={14} />
              </button>
            )}
          </div>

          <div className="mt-1.5 flex items-center justify-between text-2xs text-fg-dim">
            <span>Enter envia, Shift+Enter quebra linha | segure o mic para falar</span>
            {messages.length > 0 && (
              <button onClick={clear} className="hover:text-fg-muted transition-colors">
                limpar conversa
              </button>
            )}
          </div>
        </div>
      </div>
    </div>
  );
}
