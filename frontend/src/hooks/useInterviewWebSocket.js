import { useState, useEffect, useRef, useCallback } from 'react'

function buildWsUrl(path, queryToken) {
  const apiBase = import.meta.env.VITE_API_URL || '/api/v1'
  let wsBase = ''

  if (apiBase.startsWith('http://') || apiBase.startsWith('https://')) {
    wsBase = apiBase.replace(/^http/, 'ws').replace(/\/$/, '')
  } else {
    const proto = window.location.protocol === 'https:' ? 'wss:' : 'ws:'
    const cleanBase = apiBase.startsWith('/') ? apiBase : `/${apiBase}`
    wsBase = `${proto}//${window.location.host}${cleanBase.replace(/\/$/, '')}`
  }

  const cleanPath = path.startsWith('/') ? path : `/${path}`
  const qs = queryToken ? `?token=${encodeURIComponent(queryToken)}` : ''
  return `${wsBase}${cleanPath}${qs}`
}

/**
 * Real-time WebSocket hook for Live Interview (candidate & magic-link).
 * Includes automatic heartbeat, reconnect, and request-response correlation.
 */
export function useInterviewWebSocket({ path, enabled = false, queryToken = null } = {}) {
  const [connected, setConnected] = useState(false)
  const wsRef = useRef(null)
  const pendingRef = useRef(new Map())
  const heartbeatRef = useRef(null)
  const reconnectRef = useRef(null)
  const unmountedRef = useRef(false)
  const retryCountRef = useRef(0)

  const clearPending = useCallback((reason = 'WebSocket closed') => {
    for (const [, entry] of pendingRef.current.entries()) {
      clearTimeout(entry.timer)
      entry.reject(new Error(reason))
    }
    pendingRef.current.clear()
  }, [])

  const connect = useCallback(() => {
    if (!enabled || !path || unmountedRef.current) return
    if (wsRef.current && [WebSocket.OPEN, WebSocket.CONNECTING].includes(wsRef.current.readyState)) {
      return
    }

    const url = buildWsUrl(path, queryToken)
    const ws = new WebSocket(url)
    wsRef.current = ws

    ws.onopen = () => {
      if (unmountedRef.current) {
        ws.close()
        return
      }
      retryCountRef.current = 0
      setConnected(true)

      clearInterval(heartbeatRef.current)
      heartbeatRef.current = setInterval(() => {
        if (ws.readyState === WebSocket.OPEN) {
          ws.send(JSON.stringify({ type: 'ping', req_id: `hb_${Date.now()}` }))
        }
      }, 20000)
    }

    ws.onmessage = (event) => {
      try {
        const data = JSON.parse(event.data)
        const reqId = data?.req_id
        if (reqId && pendingRef.current.has(reqId)) {
          if (data.type === 'question_chunk') return
          const entry = pendingRef.current.get(reqId)
          clearTimeout(entry.timer)
          pendingRef.current.delete(reqId)
          if (data.type === 'error') {
            entry.reject(new Error(data.detail || 'WebSocket error'))
          } else {
            entry.resolve(data)
          }
        }
      } catch (err) {
        console.warn('[InterviewWS] Failed to parse message:', err)
      }
    }

    ws.onclose = () => {
      setConnected(false)
      clearInterval(heartbeatRef.current)
      clearPending('WebSocket disconnected')
      if (!unmountedRef.current && enabled) {
        const delay = Math.min(8000, 1000 * Math.pow(1.6, retryCountRef.current))
        retryCountRef.current += 1
        reconnectRef.current = setTimeout(connect, delay)
      }
    }

    ws.onerror = () => {
      // onclose handles reconnect
    }
  }, [enabled, path, queryToken, clearPending])

  useEffect(() => {
    unmountedRef.current = false
    if (enabled && path) {
      connect()
    }
    return () => {
      unmountedRef.current = true
      clearTimeout(reconnectRef.current)
      clearInterval(heartbeatRef.current)
      clearPending('WebSocket unmounted')
      if (wsRef.current) {
        wsRef.current.close()
        wsRef.current = null
      }
      setConnected(false)
    }
  }, [enabled, path, connect, clearPending])

  const sendRequest = useCallback((type, payload = {}, timeoutMs = 45000) => {
    return new Promise((resolve, reject) => {
      const ws = wsRef.current
      if (!ws || ws.readyState !== WebSocket.OPEN) {
        reject(new Error('WebSocket not connected'))
        return
      }
      const reqId = `${type}_${Date.now()}_${Math.random().toString(36).slice(2, 7)}`
      const timer = setTimeout(() => {
        if (pendingRef.current.has(reqId)) {
          pendingRef.current.delete(reqId)
          reject(new Error(`WebSocket timeout for ${type}`))
        }
      }, timeoutMs)

      pendingRef.current.set(reqId, { resolve, reject, timer })
      ws.send(JSON.stringify({ type, req_id: reqId, payload }))
    })
  }, [])

  return { connected, sendRequest }
}
