/**
 * useSpeech — Speech-to-text input + Native Browser Text-to-Speech output
 * Uses Web Speech API (Chrome/Edge native, 0ms network latency, 0 external API overhead)
 */
import { useState, useEffect, useRef, useCallback } from 'react'

/**
 * Reveals text word-by-word (chunk-by-chunk) when a new question or follow-up arrives.
 */
export function useChunkedText(text, wordsPerChunk = 1, intervalMs = 85) {
  const [visibleText, setVisibleText] = useState('')
  const [streaming, setStreaming] = useState(false)

  useEffect(() => {
    if (!text) {
      setVisibleText('')
      setStreaming(false)
      return
    }
    const words = text.split(/\s+/)
    let idx = 0
    setVisibleText('')
    setStreaming(true)

    const id = setInterval(() => {
      idx += wordsPerChunk
      if (idx >= words.length) {
        setVisibleText(text)
        setStreaming(false)
        clearInterval(id)
      } else {
        setVisibleText(words.slice(0, idx).join(' '))
      }
    }, intervalMs)

    return () => clearInterval(id)
  }, [text, wordsPerChunk, intervalMs])

  return { visibleText, streaming }
}

// ── Speech-to-Text ────────────────────────────────────────────────────────────
export function useSpeechToText({ onTranscript, onFinalTranscript, language = 'en-US' } = {}) {
  const [listening, setListening] = useState(false)
  const [transcript, setTranscript] = useState('')
  const [interimTranscript, setInterimTranscript] = useState('')
  const [supported, setSupported] = useState(false)
  const [error, setError] = useState(null)
  const recognitionRef = useRef(null)

  const onTranscriptRef = useRef(onTranscript)
  onTranscriptRef.current = onTranscript
  const onFinalTranscriptRef = useRef(onFinalTranscript)
  onFinalTranscriptRef.current = onFinalTranscript

  useEffect(() => {
    const SpeechRecognition = window.SpeechRecognition || window.webkitSpeechRecognition
    if (SpeechRecognition) {
      setSupported(true)
      const recognition = new SpeechRecognition()
      recognition.continuous = true
      recognition.interimResults = true
      recognition.lang = language
      recognition.maxAlternatives = 1

      recognition.onresult = (event) => {
        let interim = ''
        let final = ''
        for (let i = event.resultIndex; i < event.results.length; i++) {
          const text = event.results[i][0].transcript
          if (event.results[i].isFinal) {
            final += text + ' '
          } else {
            interim += text
          }
        }
        if (final) {
          setInterimTranscript('')
          setTranscript(prev => prev + final)
          onFinalTranscriptRef.current?.(final.trim())
        }
        if (interim !== undefined) {
          setInterimTranscript(interim)
          onTranscriptRef.current?.(interim)
        }
      }

      recognition.onerror = (event) => {
        setError(event.error)
        setListening(false)
        if (event.error === 'not-allowed') {
          setError('Microphone permission denied')
        }
      }

      recognition.onend = () => {
        setListening(false)
      }

      recognitionRef.current = recognition
    }
  }, [language])

  const startListening = useCallback(() => {
    if (!recognitionRef.current) return
    setError(null)
    setListening(true)
    try {
      recognitionRef.current.start()
    } catch (e) {
      // Already started
    }
  }, [])

  const stopListening = useCallback(() => {
    recognitionRef.current?.stop()
    setListening(false)
  }, [])

  const resetTranscript = useCallback(() => {
    setTranscript('')
    setInterimTranscript('')
  }, [])

  const toggleListening = useCallback(() => {
    if (listening) stopListening()
    else startListening()
  }, [listening, startListening, stopListening])

  return { listening, transcript, interimTranscript, supported, error, startListening, stopListening, toggleListening, resetTranscript }
}

// ── Text-to-Speech (Native Web Speech API — Instant 0ms Playback) ─────────────
export function useTextToSpeech({ rate = 0.95, pitch = 1, volume = 1, lang = 'en-US' } = {}) {
  const [speaking, setSpeaking] = useState(false)
  const [supported, setSupported] = useState(false)
  const [voices, setVoices] = useState([])
  const [selectedVoice, setSelectedVoice] = useState(null)
  const utteranceRef = useRef(null)
  const keepAliveRef = useRef(null)

  useEffect(() => {
    if (typeof window !== 'undefined' && 'speechSynthesis' in window) {
      setSupported(true)
      const loadVoices = () => {
        const available = window.speechSynthesis.getVoices()
        if (!available || available.length === 0) return
        setVoices(available)

        // Prefer natural clear male English voices (matches interviewer Alex)
        const preferred = available.find(
          v => (v.name.includes('Daniel') || v.name.includes('David') || v.name.includes('George') || v.name.includes('Alex') || v.name.includes('Google UK English Male') || v.name.includes('Natural')) && v.lang.startsWith('en')
        ) || available.find(v => v.lang.startsWith('en') && v.localService) || available[0] || null

        setSelectedVoice(preferred)
      }

      loadVoices()
      window.speechSynthesis.onvoiceschanged = loadVoices
    }
  }, [])

  const speak = useCallback((text, options = {}) => {
    if (!text || typeof window === 'undefined' || !('speechSynthesis' in window)) return

    clearInterval(keepAliveRef.current)
    window.speechSynthesis.cancel()

    const utterance = new SpeechSynthesisUtterance(text.trim())
    utterance.rate = options.rate ?? rate
    utterance.pitch = options.pitch ?? pitch
    utterance.volume = options.volume ?? volume
    utterance.lang = options.lang ?? lang

    const voice = options.voice ?? selectedVoice
    if (voice) {
      utterance.voice = voice
    }

    utterance.onstart = () => {
      setSpeaking(true)
      // Chrome speechSynthesis pauses utterances after ~14s unless nudged
      clearInterval(keepAliveRef.current)
      keepAliveRef.current = setInterval(() => {
        if (window.speechSynthesis.speaking && !window.speechSynthesis.paused) {
          window.speechSynthesis.pause()
          window.speechSynthesis.resume()
        }
      }, 10000)
    }
    utterance.onend = () => {
      clearInterval(keepAliveRef.current)
      setSpeaking(false)
      options.onEnd?.()
    }
    utterance.onerror = () => {
      clearInterval(keepAliveRef.current)
      setSpeaking(false)
      options.onEnd?.()
    }

    utteranceRef.current = utterance
    setSpeaking(true)
    window.speechSynthesis.speak(utterance)
  }, [rate, pitch, volume, lang, selectedVoice])

  const stop = useCallback(() => {
    clearInterval(keepAliveRef.current)
    if (typeof window !== 'undefined' && 'speechSynthesis' in window) {
      window.speechSynthesis.cancel()
    }
    setSpeaking(false)
  }, [])

  const pause = useCallback(() => {
    if (typeof window !== 'undefined' && 'speechSynthesis' in window) {
      window.speechSynthesis.pause()
    }
  }, [])

  const resume = useCallback(() => {
    if (typeof window !== 'undefined' && 'speechSynthesis' in window) {
      window.speechSynthesis.resume()
    }
  }, [])

  return {
    speak,
    stop,
    pause,
    resume,
    speaking,
    supported,
    voices,
    selectedVoice,
    setSelectedVoice,
  }
}
