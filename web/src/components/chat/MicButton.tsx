import { useCallback, useRef, useState } from 'react';
import { Mic, MicOff, Loader2, Volume2 } from 'lucide-react';
import { cn } from '@/lib/utils';
import type { VoiceStatus } from '@/hooks/useVoice';

interface Props {
  status: VoiceStatus;
  onStart: () => void;
  onStop: () => void;
  onStopSpeaking: () => void;
  disabled?: boolean;
}

export function MicButton({ status, onStart, onStop, onStopSpeaking, disabled }: Props) {
  const [held, setHeld] = useState(false);
  const pressStartRef = useRef<number | null>(null);

  const handleMouseDown = useCallback(
    (e: React.MouseEvent | React.TouchEvent) => {
      e.preventDefault();
      if (disabled) return;
      if (status === 'speaking') {
        onStopSpeaking();
        return;
      }
      setHeld(true);
      pressStartRef.current = Date.now();
      onStart();
    },
    [disabled, status, onStart, onStopSpeaking],
  );

  const handleMouseUp = useCallback(
    (e: React.MouseEvent | React.TouchEvent) => {
      e.preventDefault();
      if (disabled) return;
      if (held && status === 'recording') {
        const elapsed = Date.now() - (pressStartRef.current || 0);
        if (elapsed < 300) {
          // click curto: ignora (evita gravacao acidental)
          setHeld(false);
          onStop();
          return;
        }
        onStop();
      }
      setHeld(false);
    },
    [disabled, held, status, onStop],
  );

  const handleMouseLeave = useCallback(() => {
    if (held && status === 'recording') {
      onStop();
    }
    setHeld(false);
  }, [held, status, onStop]);

  const isRecording = status === 'recording';
  const isTranscribing = status === 'transcribing';
  const isSpeaking = status === 'speaking';

  const Icon = isRecording ? MicOff : isSpeaking ? Volume2 : isTranscribing ? Loader2 : Mic;

  return (
    <button
      type="button"
      onMouseDown={handleMouseDown}
      onMouseUp={handleMouseUp}
      onMouseLeave={handleMouseLeave}
      onTouchStart={handleMouseDown}
      onTouchEnd={handleMouseUp}
      disabled={disabled || isTranscribing}
      title={
        isSpeaking
          ? 'Clique para parar a fala'
          : isRecording
          ? 'Solte para enviar'
          : 'Clique e segure para falar'
      }
      className={cn(
        'btn-ghost p-1.5 transition-all',
        isRecording && 'bg-state-danger/20 text-state-danger animate-pulse',
        isTranscribing && 'text-accent-soft',
        isSpeaking && 'bg-accent/20 text-accent-soft',
      )}
    >
      <Icon size={14} className={isTranscribing ? 'animate-spin' : ''} />
    </button>
  );
}
