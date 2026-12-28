import { useEffect, useLayoutEffect, useRef, useState } from 'react';
import { createPortal } from 'react-dom';
import { useMutation } from '@tanstack/react-query';
import { MessageCirclePlus, Mic, SearchSparkles, Send, Square, Volume2, X } from 'lucide-react';
import { api } from '../api/client.js';
import { useI18n } from '../i18n/index.jsx';

const recognitionCtor = () =>
  typeof window === 'undefined' ? null : window.SpeechRecognition || window.webkitSpeechRecognition || null;

// Matches the sheet-down animation length in index.css.
const CLOSE_MS = 200;
// Shown in an empty chat so there is something to tap to get started. Asked exactly as written.
const SUGGESTIONS = [
  'Kisko paise dene hain?',
  'Which bills are overdue?',
  'What is my GST credit at risk?',
  'How much stock do I have?',
  'Kiske pas kitne udhaar hai?',
];
// The sheet opens at 60% of the screen and grows with the chat up to the full screen.
const MIN_HEIGHT_RATIO = 0.6;

// Requirement 23: ask a question by voice (where the browser supports it) or by typing.
// The search bar on Today opens a bottom sheet with the chat. Answers come from the backend
// and can be read aloud with speechSynthesis.
export default function AskBar() {
  const { t, language } = useI18n();
  const locale = language === 'hi' ? 'hi-IN' : 'en-IN';
  const [open, setOpen] = useState(false);
  const [closing, setClosing] = useState(false);
  const [messages, setMessages] = useState([]);
  const [question, setQuestion] = useState('');
  const [listening, setListening] = useState(false);
  const [speakingId, setSpeakingId] = useState(null);
  const [micMessage, setMicMessage] = useState('');
  const [sheetHeight, setSheetHeight] = useState(null);
  const [full, setFull] = useState(false);
  const recognition = useRef(null);
  const closeTimer = useRef(null);
  const nextId = useRef(1);
  const chatRun = useRef(0);
  const inputRef = useRef(null);
  const endRef = useRef(null);
  const headerRef = useRef(null);
  const contentRef = useRef(null);
  const footerRef = useRef(null);
  const canListen = Boolean(recognitionCtor());
  const canSpeak = typeof window !== 'undefined' && 'speechSynthesis' in window;
  const hasText = question.trim().length > 0;

  const ask = useMutation({
    mutationFn: (text) => api('/ask', { method: 'POST', body: { question: text, lang: language } }),
  });

  const stopVoice = () => {
    recognition.current?.abort?.();
    recognition.current = null;
    setListening(false);
    if (canSpeak) window.speechSynthesis.cancel();
    setSpeakingId(null);
  };

  useEffect(
    () => () => {
      recognition.current?.abort?.();
      window.clearTimeout(closeTimer.current);
      if (typeof window !== 'undefined' && 'speechSynthesis' in window) window.speechSynthesis.cancel();
    },
    [],
  );

  // While the chat is open: lock page scroll, close on Escape, and focus the input once the sheet is up.
  useEffect(() => {
    if (!open) return undefined;
    const previousOverflow = document.body.style.overflow;
    document.body.style.overflow = 'hidden';
    const onKeyDown = (event) => {
      if (event.key === 'Escape') closeChat();
    };
    document.addEventListener('keydown', onKeyDown);
    return () => {
      document.body.style.overflow = previousOverflow;
      document.removeEventListener('keydown', onKeyDown);
    };
  }, [open]);

  // Move focus from the page input into the sheet's input right away, so a phone keyboard stays up.
  useLayoutEffect(() => {
    if (open) inputRef.current?.focus({ preventScroll: true });
  }, [open]);

  // Size the sheet to its content: at least 60% of the screen, at most the whole screen.
  // The height is animated by a CSS transition, so it grows smoothly as the chat gets longer.
  useLayoutEffect(() => {
    if (!open) return undefined;
    const measure = () => {
      const screen = window.innerHeight;
      const wanted =
        (headerRef.current?.offsetHeight ?? 0) +
        (contentRef.current?.offsetHeight ?? 0) +
        (footerRef.current?.offsetHeight ?? 0) +
        24; // vertical padding of the message list
      const height = Math.min(screen, Math.max(Math.round(screen * MIN_HEIGHT_RATIO), wanted));
      setSheetHeight(height);
      setFull(height >= screen);
    };
    measure();
    window.addEventListener('resize', measure);
    let observer;
    if (typeof ResizeObserver !== 'undefined') {
      observer = new ResizeObserver(measure);
      [headerRef, contentRef, footerRef].forEach((ref) => ref.current && observer.observe(ref.current));
    }
    return () => {
      window.removeEventListener('resize', measure);
      observer?.disconnect();
    };
  }, [open]);

  // Keep the newest message in view.
  useEffect(() => {
    endRef.current?.scrollIntoView?.({ behavior: 'smooth', block: 'end' });
  }, [messages, ask.isPending, open]);

  // Grow the text box with its content, up to about four lines.
  useEffect(() => {
    const el = inputRef.current;
    if (!el) return;
    el.style.height = 'auto';
    el.style.height = `${Math.min(el.scrollHeight, 112)}px`;
  }, [question, open]);

  // `typed` carries any text entered in the page input before focus moved into the sheet.
  const openChat = (typed = '') => {
    window.clearTimeout(closeTimer.current);
    closeTimer.current = null;
    setClosing(false);
    if (typed) setQuestion(typed);
    setOpen(true);
  };

  // A pending close timer means the exit animation is already running.
  function closeChat() {
    if (closeTimer.current) return;
    stopVoice();
    setClosing(true);
    closeTimer.current = window.setTimeout(() => {
      closeTimer.current = null;
      setOpen(false);
      setClosing(false);
      setSheetHeight(null);
      setFull(false);
    }, CLOSE_MS);
  }

  const send = (text) => {
    const value = text.trim();
    if (!value || ask.isPending) return;
    const run = chatRun.current;
    setMessages((list) => [...list, { id: nextId.current++, role: 'user', text: value }]);
    setQuestion('');
    setMicMessage('');
    // A reply that arrives after "new chat" belongs to the old chat and is dropped.
    ask.mutate(value, {
      onSuccess: (data) => {
        if (run !== chatRun.current) return;
        setMessages((list) => [...list, { id: nextId.current++, role: 'bot', text: data?.answer ?? '' }]);
      },
      onError: () => {
        if (run !== chatRun.current) return;
        setMessages((list) => [...list, { id: nextId.current++, role: 'error' }]);
      },
    });
  };

  // Clear everything and start a fresh chat.
  const newChat = () => {
    chatRun.current += 1;
    stopVoice();
    ask.reset();
    setMessages([]);
    setQuestion('');
    setMicMessage('');
    inputRef.current?.focus({ preventScroll: true });
  };
  const canStartNew = messages.length > 0 || ask.isPending || question.length > 0;

  const listen = () => {
    if (listening) {
      recognition.current?.stop();
      return;
    }
    const Ctor = recognitionCtor();
    if (!Ctor) {
      setMicMessage(t('ask.noMic'));
      return;
    }
    setMicMessage('');
    const rec = new Ctor();
    rec.lang = locale;
    rec.interimResults = false;
    rec.maxAlternatives = 1;
    rec.onresult = (event) => {
      const heard = event.results?.[0]?.[0]?.transcript ?? '';
      send(heard);
    };
    rec.onerror = () => setMicMessage(t('ask.micError'));
    rec.onend = () => setListening(false);
    recognition.current = rec;
    setListening(true);
    try {
      rec.start();
    } catch {
      setListening(false);
      setMicMessage(t('ask.micError'));
    }
  };

  const speak = (id, text) => {
    if (!canSpeak) return;
    if (speakingId === id) {
      window.speechSynthesis.cancel();
      setSpeakingId(null);
      return;
    }
    window.speechSynthesis.cancel();
    const utterance = new SpeechSynthesisUtterance(text);
    utterance.lang = locale;
    utterance.onend = () => setSpeakingId((current) => (current === id ? null : current));
    utterance.onerror = () => setSpeakingId((current) => (current === id ? null : current));
    setSpeakingId(id);
    window.speechSynthesis.speak(utterance);
  };

  const onKeyDown = (event) => {
    // Enter sends, Shift+Enter adds a line. Ignore Enter while an input method is composing text.
    if (event.key === 'Enter' && !event.shiftKey && !event.nativeEvent.isComposing) {
      event.preventDefault();
      send(question);
    }
  };

  const chat = (
    <div className="fixed inset-0 z-50">
      <div
        aria-hidden="true"
        onClick={closeChat}
        className={`absolute inset-0 bg-ink-900/40 ${closing ? 'animate-backdrop-out' : 'animate-backdrop-in'}`}
      />
      <div
        role="dialog"
        aria-modal="true"
        aria-label={t('ask.title')}
        style={{ height: sheetHeight ?? `${MIN_HEIGHT_RATIO * 100}dvh` }}
        className={`absolute bottom-0 left-1/2 flex w-full max-w-md -translate-x-1/2 flex-col overflow-hidden bg-white shadow-float transition-[height,border-radius] duration-300 ease-out ${
          full ? 'rounded-t-none' : 'rounded-t-3xl'
        } ${closing ? 'animate-sheet-down' : 'animate-sheet-up'}`}
      >
        <div ref={headerRef} className={`shrink-0 px-5 pb-2 ${full ? 'pt-[calc(0.75rem+env(safe-area-inset-top))]' : 'pt-2'}`}>
          <span aria-hidden="true" className={`mx-auto mb-2 block h-1 w-10 rounded-full bg-ink-200 ${full ? 'hidden' : ''}`} />
          <div className="flex items-center justify-between gap-3">
            <h2 className="text-base font-bold">{t('ask.title')}</h2>
            <div className="flex items-center gap-2">
              <button
                type="button"
                onClick={newChat}
                disabled={!canStartNew}
                aria-label={t('ask.newChat')}
                className="flex h-10 w-10 items-center justify-center rounded-full bg-canvas text-ink transition duration-200 hover:bg-ink-100 active:scale-90 disabled:pointer-events-none disabled:opacity-40"
              >
                <MessageCirclePlus size={20} strokeWidth={1.9} aria-hidden="true" />
              </button>
              <button
                type="button"
                onClick={closeChat}
                aria-label={t('ask.close')}
                className="flex h-10 w-10 items-center justify-center rounded-full bg-canvas text-ink transition duration-200 hover:bg-ink-100 active:scale-90"
              >
                <X size={20} strokeWidth={2} aria-hidden="true" />
              </button>
            </div>
          </div>
        </div>

        <div role="log" aria-live="polite" className="min-h-0 flex-1 overflow-y-auto px-4 py-3">
          <div ref={contentRef} className="flex flex-col gap-3">
            {messages.length === 0 && !ask.isPending ? (
              <div className="flex animate-rise flex-col items-center gap-3 px-2 py-8 text-center">
                <span aria-hidden="true" className="flex h-14 w-14 items-center justify-center rounded-3xl bg-leaf-100">
                  <span className="h-5 w-5 rotate-45 rounded-md bg-leaf-400" />
                </span>
                <p className="text-ink-700">{t('ask.empty')}</p>
                {!canListen ? <p className="text-xs text-ink-600">{t('ask.noMic')}</p> : null}
                {/* Starter questions: tap one to ask it. They wrap and flow, not one per line. */}
                <ul className="mt-1 flex flex-wrap justify-center gap-2" aria-label={t('ask.suggestions')}>
                  {SUGGESTIONS.map((text, index) => (
                    <li
                      key={text}
                      style={{ '--i': index }}
                      className="animate-rise [animation-delay:calc(120ms+var(--i,0)*60ms)]"
                    >
                      <button
                        type="button"
                        onClick={() => send(text)}
                        className="min-h-9 rounded-full bg-leaf-50 px-3.5 py-1.5 text-xs font-semibold text-leaf-800 ring-1 ring-leaf-200 transition duration-200 hover:bg-leaf-100 active:scale-95"
                      >
                        {text}
                      </button>
                    </li>
                  ))}
                </ul>
              </div>
            ) : null}

            {messages.map((message) => {
              if (message.role === 'user') {
                return (
                  <p
                    key={message.id}
                    className="ml-auto max-w-[85%] animate-rise whitespace-pre-line break-words rounded-2xl rounded-br-md bg-leaf-400 px-4 py-2.5 text-ink"
                  >
                    {message.text}
                  </p>
                );
              }
              if (message.role === 'error') {
                return (
                  <p
                    key={message.id}
                    role="alert"
                    className="mr-auto max-w-[90%] animate-rise rounded-2xl rounded-bl-md bg-coral-100 px-4 py-2.5 font-medium text-coral-600"
                  >
                    {t('ask.error')}
                  </p>
                );
              }
              return (
                <div
                  key={message.id}
                  className="mr-auto flex max-w-[90%] animate-rise flex-col items-start gap-2 rounded-2xl rounded-bl-md bg-canvas px-4 py-3"
                >
                  <p className="whitespace-pre-line break-words leading-relaxed">{message.text}</p>
                  {canSpeak && message.text ? (
                    <button
                      type="button"
                      onClick={() => speak(message.id, message.text)}
                      className="inline-flex min-h-9 items-center gap-1.5 rounded-full bg-white px-3 text-xs font-semibold shadow-card transition active:scale-95"
                    >
                      <Volume2 size={14} aria-hidden="true" />
                      {speakingId === message.id ? t('ask.stopSpeaking') : t('ask.speak')}
                    </button>
                  ) : null}
                </div>
              );
            })}

            {ask.isPending ? (
              <div
                role="status"
                className="mr-auto flex animate-fade-in items-center gap-2 rounded-2xl rounded-bl-md bg-canvas px-4 py-3 text-xs font-medium text-ink-700"
              >
                <span aria-hidden="true" className="flex items-center gap-1">
                  {[0, 1, 2].map((dot) => (
                    <span
                      key={dot}
                      style={{ animationDelay: `${dot * 140}ms` }}
                      className="h-1.5 w-1.5 animate-bounce rounded-full bg-leaf-500"
                    />
                  ))}
                </span>
                {t('ask.asking')}
              </div>
            ) : null}
            <div ref={endRef} />
          </div>
        </div>

        {/* Input box. The mic and send buttons sit in its bottom-right corner, inside the same box. */}
        <div ref={footerRef} className="shrink-0 px-4 pb-[calc(1rem+env(safe-area-inset-bottom))] pt-2">
          {listening ? (
            <p role="status" className="mb-2 animate-fade-in text-center text-xs font-semibold text-leaf-700">
              {t('ask.listening')}
            </p>
          ) : null}
          {micMessage ? (
            <p role="alert" className="mb-2 animate-fade-in text-center text-xs font-medium text-coral-600">
              {micMessage}
            </p>
          ) : null}
          <form
            className="rounded-3xl bg-white p-3 shadow-float ring-1 ring-ink-900/10 transition duration-200 focus-within:ring-2 focus-within:ring-leaf-400"
            onSubmit={(event) => {
              event.preventDefault();
              send(question);
            }}
          >
            <textarea
              ref={inputRef}
              rows={1}
              value={question}
              maxLength={500}
              placeholder={t('ask.placeholder')}
              aria-label={t('ask.placeholder')}
              onChange={(event) => setQuestion(event.target.value)}
              onKeyDown={onKeyDown}
              className="block max-h-28 w-full resize-none bg-transparent px-1 py-1 text-base text-ink placeholder:text-ink-500 focus:outline-none"
            />
            <div className="mt-2 flex items-center justify-end gap-2">
              {canListen ? (
                <button
                  type="button"
                  className={`flex h-10 w-10 shrink-0 items-center justify-center rounded-full transition duration-200 active:scale-90 ${
                    listening ? 'animate-pulse-ring bg-leaf-400 text-ink' : 'bg-canvas text-ink hover:bg-ink-100'
                  }`}
                  aria-pressed={listening}
                  aria-label={listening ? t('ask.stopListening') : t('ask.mic')}
                  onClick={listen}
                >
                  {listening ? (
                    <Square size={16} fill="currentColor" aria-hidden="true" />
                  ) : (
                    <Mic size={18} strokeWidth={1.9} aria-hidden="true" />
                  )}
                </button>
              ) : null}
              {/* Send grows in beside the mic only while there is text, and folds away when the box is empty. */}
              <button
                type="submit"
                aria-label={t('ask.send')}
                aria-hidden={!hasText}
                tabIndex={hasText ? 0 : -1}
                aria-disabled={ask.isPending}
                className={`flex h-10 shrink-0 items-center justify-center overflow-hidden rounded-full bg-leaf-400 text-ink shadow-green transition-all duration-300 ease-[var(--ease-spring)] active:scale-90 ${
                  hasText ? 'w-10 scale-100 opacity-100' : 'pointer-events-none -ml-2 w-0 scale-50 opacity-0'
                }`}
              >
                <Send size={16} strokeWidth={2.2} aria-hidden="true" />
              </button>
            </div>
          </form>
        </div>
      </div>
    </div>
  );

  return (
    <>
      {/* A real, focusable input. Focusing it (or typing in it) opens the chat sheet, which takes over the focus. */}
      <div className="relative" aria-hidden={open ? true : undefined} inert={open}>
        <SearchSparkles
          size={18}
          strokeWidth={1.9}
          aria-hidden="true"
          className="pointer-events-none absolute left-4 top-1/2 -translate-y-1/2 text-ink-500"
        />
        <input
          type="text"
          value=""
          autoComplete="off"
          enterKeyHint="search"
          aria-haspopup="dialog"
          aria-label={t('ask.placeholder')}
          placeholder={t('ask.placeholder')}
          onFocus={() => openChat()}
          onChange={(event) => openChat(event.target.value)}
          className="field w-full truncate pl-11 pr-4 hover:bg-ink-100"
        />
      </div>
      {open ? createPortal(chat, document.body) : null}
    </>
  );
}
