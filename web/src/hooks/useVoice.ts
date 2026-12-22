import { useCallback, useRef, useState } from 'react';
import { transcribeAudio, synthesizeSpeech } from '@/lib/api';

export type VoiceStatus = 'idle' | 'recording' | 'transcribing' | 'speaking';

interface UseVoiceOptions {
  language?: string;
  voice?: string;
  onTranscribed?: (text: string) => void;
}

export function useVoice(options: UseVoiceOptions = {}) {
  const { language = 'pt', voice = 'pt-BR-faber', onTranscribed } = options;

  const [status, setStatus] = useState<VoiceStatus>('idle');
  const [error, setError] = useState<string | null>(null);

  const mediaRecorderRef = useRef<MediaRecorder | null>(null);
  const chunksRef = useRef<Blob[]>([]);
  const streamRef = useRef<MediaStream | null>(null);
  const audioRef = useRef<HTMLAudioElement | null>(null);

  /** Comeca a gravar. Se ja estiver gravando, nao faz nada. */
  const startRecording = useCallback(async () => {
    if (status === 'recording') return;

    setError(null);
    try {
      const stream = await navigator.mediaDevices.getUserMedia({
        audio: {
          echoCancellation: true,
          noiseSuppression: true,
          autoGainControl: true,
        },
      });
      streamRef.current = stream;

      const mimeType = MediaRecorder.isTypeSupported('audio/webm;codecs=opus')
        ? 'audio/webm;codecs=opus'
        : 'audio/webm';

      const recorder = new MediaRecorder(stream, { mimeType });
      mediaRecorderRef.current = recorder;
      chunksRef.current = [];

      recorder.ondataavailable = (e) => {
        if (e.data.size > 0) chunksRef.current.push(e.data);
      };

      recorder.start(100); // chunks a cada 100ms
      setStatus('recording');
    } catch (e) {
      setError(`nao consegui acessar o microfone: ${(e as Error).message}`);
      setStatus('idle');
    }
  }, [status]);

  /** Para a gravacao e envia pro backend. */
  const stopRecording = useCallback(async (): Promise<string | null> => {
    const recorder = mediaRecorderRef.current;
    if (!recorder || recorder.state === 'inactive') return null;

    return new Promise((resolve) => {
      recorder.onstop = async () => {
        // para as tracks
        streamRef.current?.getTracks().forEach((t) => t.stop());
        streamRef.current = null;

        const blob = new Blob(chunksRef.current, { type: 'audio/webm' });
        chunksRef.current = [];

        if (blob.size < 1000) {
          // muito curto, provavelmente ruido
          setStatus('idle');
          resolve(null);
          return;
        }

        setStatus('transcribing');
        try {
          const result = await transcribeAudio(blob, language);
          setStatus('idle');
          if (result.text) {
            onTranscribed?.(result.text);
            resolve(result.text);
          } else {
            resolve(null);
          }
        } catch (e) {
          setError(`erro na transcricao: ${(e as Error).message}`);
          setStatus('idle');
          resolve(null);
        }
      };

      recorder.stop();
    });
  }, [language, onTranscribed]);

  /** Fala um texto usando TTS do backend. */
  const speak = useCallback(
    async (text: string) => {
      if (!text.trim()) return;
      setStatus('speaking');
      setError(null);
      try {
        const audioBlob = await synthesizeSpeech(text, voice);
        const url = URL.createObjectURL(audioBlob);
        const audio = new Audio(url);
        audioRef.current = audio;
        await new Promise<void>((resolve) => {
          audio.onended = () => resolve();
          audio.onerror = () => resolve();
          audio.play().catch(() => resolve());
        });
        URL.revokeObjectURL(url);
      } catch (e) {
        setError(`erro no TTS: ${(e as Error).message}`);
      } finally {
        if (status === 'speaking') setStatus('idle');
        audioRef.current = null;
      }
    },
    [voice, status],
  );

  /** Para qualquer audio sendo tocado. */
  const stopSpeaking = useCallback(() => {
    if (audioRef.current) {
      audioRef.current.pause();
      audioRef.current = null;
      setStatus('idle');
    }
  }, []);

  return {
    status,
    error,
    isRecording: status === 'recording',
    isTranscribing: status === 'transcribing',
    isSpeaking: status === 'speaking',
    startRecording,
    stopRecording,
    speak,
    stopSpeaking,
  };
}
