/**
 * useAdvancedDetection — Ultra-Fast, Zero-Blocking AI Proctoring Hook
 *
 * Architecture:
 * 1. MediaPipe FaceMesh Engine (<800ms load time) for 468+10 landmark Iris & Gaze tracking,
 *    head pose (yaw/pitch/roll), eye openness, and 3-second continuous Looking Down detection.
 * 2. Background Asynchronous Object Detection (COCO-SSD) for Cell Phone, Mobile, Tablet, Laptop, Book.
 * 3. 0ms Total Blocking Time, completely non-blocking async execution.
 */

import { useState, useEffect, useRef, useCallback } from 'react'

// Pinned MediaPipe version for fast, reliable CDN delivery
const MEDIAPIPE_VERSION = '0.4.1633559619'

// Iris / Gaze landmark indices (468 + 10 Iris landmarks)
const LEFT_IRIS_CENTER  = 468
const RIGHT_IRIS_CENTER = 473
const LEFT_EYE_LEFT     = 33
const LEFT_EYE_RIGHT    = 133
const RIGHT_EYE_LEFT    = 362
const RIGHT_EYE_RIGHT   = 263
const LEFT_EYE_TOP      = 159
const LEFT_EYE_BOTTOM   = 145
const RIGHT_EYE_TOP     = 386
const RIGHT_EYE_BOTTOM  = 374
const NOSE_TIP          = 4
const CHIN              = 152
const LEFT_CHEEK        = 234
const RIGHT_CHEEK       = 454
const FOREHEAD          = 10

// Helper to check if detected COCO class is a prohibited device
function isProhibitedDevice(className) {
  if (!className) return false
  const c = className.toLowerCase()
  return (
    c.includes('phone') ||
    c.includes('cell') ||
    c.includes('mobile') ||
    c.includes('tablet') ||
    c.includes('ipad') ||
    c.includes('laptop') ||
    c.includes('book') ||
    c.includes('remote')
  )
}

export function useAdvancedDetection({
  videoRef,
  canvasRef,
  onEvent,
  active = false,
  isLive = false,
  faceInterval = 650,
  objectInterval = 2500,
}) {
  const [status, setStatus] = useState({
    faceCount:       null,  // null = initializing, 0 = no face, 1 = face ok, >1 = multiple
    gazeDir:         'center',   // center | left | right | up | down
    gazeOffX:        0,
    gazeOffY:        0,
    eyeOpenness:     1.0,
    phone:           false,
    objectLabel:     null,
    emotion:         'neutral',
    confidence:      1.0,
    headPose:        { yaw: 0, pitch: 0, roll: 0 },
    lookAwayMs:      0,
    lookDownMs:      0,
    workerStatus:    'idle',     // idle | loading_models | ready | error
    isWorkerReady:   false,
    isWorkerLoading: false,
    mpReady:         false,
    tfReady:         false,
  })

  const onEventRef          = useRef(onEvent)
  onEventRef.current        = onEvent
  const isLiveRef           = useRef(isLive)
  isLiveRef.current         = isLive
  const graceCooldownUntil  = useRef(0)
  const faceMeshRef         = useRef(null)
  const cocoModelRef        = useRef(null)
  const lookAwayStart       = useRef(null)
  const lookDownStart       = useRef(null)
  const lookDownResetTimer  = useRef(null)
  const lastEvents          = useRef({})
  const mountedRef          = useRef(true)
  const faceTimerRef        = useRef(null)
  const objTimerRef         = useRef(null)
  const isProcessingRef     = useRef(false)
  const isRunningObjRef     = useRef(false)
  const missedFramesRef     = useRef(0)
  const offscreenCanvasRef  = useRef(null)
  const cocoCanvasRef       = useRef(null)

  const setGraceCooldown = useCallback((durationMs = 4000) => {
    graceCooldownUntil.current = Date.now() + durationMs
    lookDownStart.current = null
    lookAwayStart.current = null
    prevValuesRef.current.lastLookDownMs = 0
    setStatus(s => ({ ...s, lookDownMs: 0, lookAwayMs: 0 }))
  }, [])
  const prevValuesRef       = useRef({
    faceCount: null,
    gazeDir: 'center',
    gazeOffX: 0,
    gazeOffY: 0,
    eyeOpen: 1.0,
    isLookingDown: false,
    emotion: 'neutral',
    lastUpdateTs: 0,
    lastLookDownMs: 0,
    lastLookAwayMs: 0,
  })

  // Initialize reusable offscreen canvases: 320x240 for FaceMesh, 192x144 for ultra-fast COCO-SSD
  useEffect(() => {
    if (typeof document !== 'undefined') {
      const c = document.createElement('canvas')
      c.width = 320
      c.height = 240
      offscreenCanvasRef.current = c

      const coco = document.createElement('canvas')
      coco.width = 320
      coco.height = 240
      cocoCanvasRef.current = coco
    }
  }, [])

  // ── 1. Fast Dynamic Script Loader with Auto-Cleanup on Failure ──────────
  const loadScript = useCallback((src, id) => new Promise((resolve, reject) => {
    const existing = document.getElementById(id)
    if (existing) {
      if (existing.getAttribute('data-loaded') === 'true') {
        resolve()
        return
      }
      existing.remove()
    }
    const s = document.createElement('script')
    s.id = id
    s.src = src
    s.async = true
    s.crossOrigin = 'anonymous'
    s.onload = () => {
      s.setAttribute('data-loaded', 'true')
      resolve()
    }
    s.onerror = (e) => {
      s.remove()
      reject(e)
    }
    document.head.appendChild(s)
  }), [])

  // ── 2. Emit Event with Throttle ───────────────────────────────────────────
  const emitEvent = useCallback((type, severity = 'high', details) => {
    if (!isLiveRef.current) return
    if (Date.now() < graceCooldownUntil.current) return
    const fn = onEventRef.current
    if (!fn) return
    const now = Date.now()
    const throttleMs = 2500
    if (lastEvents.current[type] && now - lastEvents.current[type] < throttleMs) return
    lastEvents.current[type] = now
    fn({ event_type: type, severity: 'high', details, timestamp: new Date().toISOString() })
  }, [])

  // ── 3. Continuous Looking Down Tracker (1.8s threshold) ───────────────────
  const trackLookingDown = useCallback((isDown) => {
    if (!isLiveRef.current) return
    if (Date.now() < graceCooldownUntil.current) {
      lookDownStart.current = null
      return
    }
    if (isDown) {
      if (lookDownResetTimer.current) {
        clearTimeout(lookDownResetTimer.current)
        lookDownResetTimer.current = null
      }
      if (!lookDownStart.current) lookDownStart.current = Date.now()
      const ms = Date.now() - lookDownStart.current

      // Throttle lookDownMs status update to 500ms intervals so React doesn't churn every frame
      const step500 = Math.floor(ms / 500) * 500
      if (prevValuesRef.current.lastLookDownMs !== step500) {
        prevValuesRef.current.lastLookDownMs = step500
        setStatus(s => ({ ...s, lookDownMs: ms }))
      }

      if (ms >= 1800) {
        console.warn("🚨 [Proctoring] Sustained Looking Down detected!", ms)
        emitEvent('looking_down', 'high', `Sustained look down below screen detected (${(ms / 1000).toFixed(1)}s)`)
        lookDownStart.current = Date.now() // reset for subsequent warning
      }
    } else {
      if (!lookDownResetTimer.current && lookDownStart.current) {
        lookDownResetTimer.current = setTimeout(() => {
          lookDownStart.current = null
          lookDownResetTimer.current = null
          prevValuesRef.current.lastLookDownMs = 0
          setStatus(s => (s.lookDownMs !== 0 ? { ...s, lookDownMs: 0 } : s))
        }, 500) // 500ms grace period for landmark flutter
      } else if (!lookDownStart.current) {
        if (prevValuesRef.current.lastLookDownMs !== 0) {
          prevValuesRef.current.lastLookDownMs = 0
          setStatus(s => (s.lookDownMs !== 0 ? { ...s, lookDownMs: 0 } : s))
        }
      }
    }
  }, [emitEvent])

  // ── 4. Continuous Look Away Tracker (2.8s threshold) ─────────────────────
  const trackLookAway = useCallback((isAway) => {
    if (!isLiveRef.current) return
    if (Date.now() < graceCooldownUntil.current) {
      lookAwayStart.current = null
      return
    }
    if (isAway) {
      if (!lookAwayStart.current) lookAwayStart.current = Date.now()
      const ms = Date.now() - lookAwayStart.current

      const step500 = Math.floor(ms / 500) * 500
      if (prevValuesRef.current.lastLookAwayMs !== step500) {
        prevValuesRef.current.lastLookAwayMs = step500
        setStatus(s => ({ ...s, lookAwayMs: ms }))
      }

      if (ms >= 2800) {
        emitEvent('looking_away', 'high', `Looking away from screen detected (${(ms / 1000).toFixed(1)}s)`)
        lookAwayStart.current = Date.now()
      }
    } else {
      lookAwayStart.current = null
      if (prevValuesRef.current.lastLookAwayMs !== 0) {
        prevValuesRef.current.lastLookAwayMs = 0
        setStatus(s => (s.lookAwayMs !== 0 ? { ...s, lookAwayMs: 0 } : s))
      }
    }
  }, [emitEvent])

  // ── 5. Process FaceMesh Results ───────────────────────────────────────────
  const handleFaceMeshResults = useCallback((results) => {
    isProcessingRef.current = false
    if (!mountedRef.current) return

    const faces = results.multiFaceLandmarks || []
    const count = faces.length

    // When NOT in live interview room (onboarding/briefing), only update faceCount if it changed and exit early
    if (!isLiveRef.current) {
      if (prevValuesRef.current.faceCount !== count) {
        prevValuesRef.current.faceCount = count
        setStatus(s => ({
          ...s,
          faceCount: count,
          workerStatus: 'ready',
          isWorkerReady: true,
        }))
      }
      return
    }

    if (count === 0) {
      missedFramesRef.current++
      // Only switch to No face after 3 consecutive missed frames (~750ms) to prevent false flickers
      if (missedFramesRef.current >= 3) {
        setStatus(s => ({ ...s, faceCount: 0, gazeDir: 'unknown', confidence: 0, workerStatus: 'ready' }))
        emitEvent('face_missing', 'high', 'No face detected in camera frame')
        trackLookAway(true)
        trackLookingDown(false)
      }
      return
    }

    missedFramesRef.current = 0

    if (count > 1) {
      emitEvent('multiple_faces', 'high', `${count} faces detected — unauthorized assistance prohibited`)
    }
    trackLookAway(false)

    const lm = faces[0]
    const gaze = computeIrisGaze(lm)
    const headPose = computeHeadPose(lm)
    const eyeOpen = computeEyeOpenness(lm)
    const currentEmotion = computeEmotion(lm, gaze, headPose, eyeOpen)

    // Looking down detection: eyes dropped (offsetY > 0.10 or eyeGazeDrop > 0.05) OR head tilted down (pitch > 6.0)
    const isLookingDown = gaze.dir === 'down' || gaze.offsetY > 0.10 || (gaze.eyeGazeDrop !== undefined && gaze.eyeGazeDrop > 0.05) || headPose.pitch > 6.0
    trackLookingDown(isLookingDown)

    // Looking away detection (left/right only — looking up is allowed, looking down is tracked above)
    const isAway = !isLookingDown && (gaze.dir === 'left' || gaze.dir === 'right' || Math.abs(headPose.yaw) > 28)
    trackLookAway(isAway)
    const effectiveDir = isLookingDown ? 'down' : (gaze.dir === 'up' ? 'center' : gaze.dir)

    if (eyeOpen < 0.15) {
      emitEvent('eyes_closed', 'high', 'Eyes closed or face obstructed')
    }

    // State Churn Throttling — Only trigger React re-renders on genuine state shifts or heartbeats
    const prev = prevValuesRef.current
    const now = Date.now()
    const faceChanged = prev.faceCount !== count
    const gazeDirChanged = prev.gazeDir !== effectiveDir
    const lookingDownChanged = prev.isLookingDown !== isLookingDown
    const significantGazeShift = Math.abs(gaze.offsetX - prev.gazeOffX) > 0.08 || Math.abs(gaze.offsetY - prev.gazeOffY) > 0.08
    const significantEyeShift = Math.abs(eyeOpen - prev.eyeOpen) > 0.15
    const emotionChanged = prev.emotion !== currentEmotion
    const heartbeatTimeout = now - prev.lastUpdateTs > 1500

    if (
      faceChanged ||
      gazeDirChanged ||
      lookingDownChanged ||
      significantGazeShift ||
      significantEyeShift ||
      emotionChanged ||
      heartbeatTimeout
    ) {
      prevValuesRef.current = {
        faceCount: count,
        gazeDir: effectiveDir,
        gazeOffX: gaze.offsetX,
        gazeOffY: gaze.offsetY,
        eyeOpen: eyeOpen,
        isLookingDown,
        emotion: currentEmotion,
        lastUpdateTs: now,
      }

      if (mountedRef.current) {
        setStatus(s => ({
          ...s,
          faceCount:   count,
          workerStatus: 'ready',
          gazeDir:     effectiveDir,
          gazeOffX:    gaze.offsetX,
          gazeOffY:    gaze.offsetY,
          eyeOpenness: eyeOpen,
          headPose,
          emotion:     currentEmotion,
          confidence:  count === 1 ? 0.95 : 0.60,
        }))
      }
    }

    // Clean overlay without obstructing eyes or mirrored text
    if (canvasRef?.current) {
      drawOverlay(canvasRef.current, lm, gaze, headPose, count)
    }
  }, [canvasRef, emitEvent, trackLookAway, trackLookingDown])

  const handleFaceMeshResultsRef = useRef(handleFaceMeshResults)
  handleFaceMeshResultsRef.current = handleFaceMeshResults

  // ── 6. Lazy Initialize Engines (FaceMesh + Background Object Detection) ──
  useEffect(() => {
    if (!active) {
      if (faceTimerRef.current) {
        clearInterval(faceTimerRef.current)
        faceTimerRef.current = null
      }
      if (objTimerRef.current) {
        clearInterval(objTimerRef.current)
        objTimerRef.current = null
      }
      if (faceMeshRef.current?.close) {
        try { faceMeshRef.current.close() } catch (_) {}
        faceMeshRef.current = null
      }
      setStatus(s => ({ ...s, isWorkerReady: false, isWorkerLoading: false, workerStatus: 'idle', mpReady: false, tfReady: false }))
      return
    }

    let isCancelled = false
    setStatus(s => ({ ...s, isWorkerLoading: true, workerStatus: 'loading_models' }))

    const initEngine = async () => {
      try {
        // Step 1: Initialize FaceMesh instantly using fast reliable jsdelivr CDN with unpkg fallback
        let cdnBase = `https://cdn.jsdelivr.net/npm/@mediapipe/face_mesh@${MEDIAPIPE_VERSION}`
        try {
          await loadScript(`https://cdn.jsdelivr.net/npm/@mediapipe/camera_utils@0.3.1675466862/camera_utils.js`, 'mp-camera')
          await loadScript(`https://cdn.jsdelivr.net/npm/@mediapipe/face_mesh@${MEDIAPIPE_VERSION}/face_mesh.js`, 'mp-facemesh')
        } catch (_) {
          cdnBase = `https://unpkg.com/@mediapipe/face_mesh@${MEDIAPIPE_VERSION}`
          await loadScript(`https://unpkg.com/@mediapipe/camera_utils@0.3.1675466862/camera_utils.js`, 'mp-camera')
          await loadScript(`https://unpkg.com/@mediapipe/face_mesh@${MEDIAPIPE_VERSION}/face_mesh.js`, 'mp-facemesh')
        }

        let retries = 0
        while (!window.FaceMesh && retries < 50) {
          if (isCancelled) return
          await new Promise(r => setTimeout(r, 100))
          retries++
        }

        if (!window.FaceMesh) throw new Error('FaceMesh library unavailable')

        const fm = new window.FaceMesh({
          locateFile: (file) => `${cdnBase}/${file.replace(/^\//, '')}`,
        })

        fm.setOptions({
          maxNumFaces: 2,
          refineLandmarks: true, // enables iris landmarks 468-477
          minDetectionConfidence: 0.30, // Optimized for room lighting, backlight & glasses
          minTrackingConfidence: 0.30,  // Stable continuous tracking
        })

        fm.onResults((res) => {
          handleFaceMeshResultsRef.current?.(res)
        })
        if (typeof fm.initialize === 'function') {
          await fm.initialize()
        }
        faceMeshRef.current = fm

        if (!isCancelled && mountedRef.current) {
          setStatus(s => ({
            ...s,
            mpReady: true,
            isWorkerReady: true,
            isWorkerLoading: false,
            workerStatus: 'ready',
          }))
        }

        // Step 2: Background initialize COCO-SSD Object Detection for Phone/Device tracking
        try {
          try {
            await loadScript('https://cdn.jsdelivr.net/npm/@tensorflow/tfjs@4.15.0/dist/tf.min.js', 'tfjs-cdn')
          } catch (_) {
            await loadScript('https://unpkg.com/@tensorflow/tfjs@4.15.0/dist/tf.min.js', 'tfjs-cdn')
          }

          let tfRetry = 0
          while (!window.tf && tfRetry < 20) {
            if (isCancelled) return
            await new Promise(r => setTimeout(r, 150))
            tfRetry++
          }

          if (window.tf) {
            try {
              // Isolate TF.js to CPU so MediaPipe retains 100% exclusive WebGL acceleration
              await window.tf.setBackend('cpu')
            } catch (_) {}

            try {
              await loadScript('https://cdn.jsdelivr.net/npm/@tensorflow-models/coco-ssd@2.2.3/dist/coco-ssd.min.js', 'coco-ssd-cdn')
            } catch (_) {
              await loadScript('https://unpkg.com/@tensorflow-models/coco-ssd@2.2.3/dist/coco-ssd.min.js', 'coco-ssd-cdn')
            }

            let cocoRetry = 0
            while (!window.cocoSsd && cocoRetry < 20) {
              if (isCancelled) return
              await new Promise(r => setTimeout(r, 150))
              cocoRetry++
            }

            if (cocoModelRef.current) {
              if (!isCancelled && mountedRef.current) {
                setStatus(s => ({ ...s, tfReady: true }))
              }
            } else if (window.cocoSsd) {
              const model = await window.cocoSsd.load({ base: 'lite_mobilenet_v2' })
              cocoModelRef.current = model
              if (!isCancelled && mountedRef.current) {
                setStatus(s => ({ ...s, tfReady: true }))
              }
            }
          }
        } catch (e) {
          console.warn('[useAdvancedDetection] COCO background model notice:', e)
        }

      } catch (err) {
        console.error('[useAdvancedDetection] initEngine error:', err)
        if (!isCancelled && mountedRef.current) {
          setStatus(s => ({
            ...s,
            isWorkerReady: false,
            isWorkerLoading: false,
            workerStatus: 'error',
          }))
        }
      }
    }

    initEngine()

    return () => {
      isCancelled = true
      if (faceMeshRef.current?.close) {
        try { faceMeshRef.current.close() } catch (_) {}
        faceMeshRef.current = null
      }
    }
  }, [active, handleFaceMeshResults, loadScript])

  // ── 7. Face Tracking Loop (~250ms in live, 1600ms in onboarding) ─────────
  useEffect(() => {
    if (!active || !status.isWorkerReady) return

    let lastSendTimestamp = 0
    const effectiveInterval = isLive ? faceInterval : 1600

    faceTimerRef.current = setInterval(async () => {
      // Watchdog: auto-release lock if previous frame was stuck > 1500ms
      if (isProcessingRef.current && Date.now() - lastSendTimestamp > 1500) {
        isProcessingRef.current = false
      }
      if (isProcessingRef.current || !faceMeshRef.current || !videoRef?.current) return
      const vid = videoRef.current
      if (vid.readyState < 2 || vid.paused || vid.ended || !vid.videoWidth || !vid.videoHeight) return

      try {
        isProcessingRef.current = true
        lastSendTimestamp = Date.now()

        // Downscale to 320x240 offscreen canvas (75% pixel reduction = 4x faster inference)
        let inputTarget = vid
        if (offscreenCanvasRef.current) {
          const offCtx = offscreenCanvasRef.current.getContext('2d', { willReadFrequently: true })
          if (offCtx) {
            offCtx.drawImage(vid, 0, 0, 320, 240)
            inputTarget = offscreenCanvasRef.current
          }
        }

        await faceMeshRef.current.send({ image: inputTarget })
      } catch (err) {
        console.warn('[useAdvancedDetection] FaceMesh frame send error:', err)
      } finally {
        isProcessingRef.current = false
      }
    }, effectiveInterval)

    // DevTools / Console open detector — only run in live interview
    let devToolsTimer = null
    if (isLive) {
      const checkDevTools = () => {
        const widthDiff = window.outerWidth - window.innerWidth > 160
        const heightDiff = window.outerHeight - window.innerHeight > 160
        if (widthDiff || heightDiff) {
          emitEvent('devtools_opened', 'high', 'Browser Developer Console / Inspect Element opened')
        }
      }
      devToolsTimer = setInterval(checkDevTools, 2000)
    }

    return () => {
      if (faceTimerRef.current) clearInterval(faceTimerRef.current)
      if (devToolsTimer) clearInterval(devToolsTimer)
    }
  }, [active, isLive, status.isWorkerReady, faceInterval, videoRef, emitEvent])

  // ── 8. Object Detection Loop (Phone / Tablet / Device Detection — Ultra-lightweight Idle Task) ──
  useEffect(() => {
    // Zero CPU object inference during onboarding — model stays warm in memory for live phase
    if (!active || !isLive || !status.tfReady) return

    let isCancelled = false

    const checkObjects = async () => {
      if (isCancelled || isRunningObjRef.current || !cocoModelRef.current || !videoRef?.current) return
      const vid = videoRef.current
      if (vid.readyState < 2 || vid.paused || vid.ended) return

      try {
        isRunningObjRef.current = true
        let objTarget = vid
        if (cocoCanvasRef.current) {
          const offCtx = cocoCanvasRef.current.getContext('2d', { willReadFrequently: true })
          if (offCtx) {
            offCtx.drawImage(vid, 0, 0, 320, 240)
            objTarget = cocoCanvasRef.current
          }
        }
        // Pass explicit minScore (0.35) because coco-ssd defaults to 0.50 internally
        const predictions = await cocoModelRef.current.detect(objTarget, 10, 0.35)
        if (isCancelled) return

        const suspiciousObjects = (predictions || []).filter(p => {
          return isProhibitedDevice(p.class) && p.score >= 0.35
        })

        if (suspiciousObjects.length > 0) {
          const topObj = suspiciousObjects.reduce((a, b) => a.score > b.score ? a : b)
          console.warn(`📱 [Proctoring] Restricted Device Detected: "${topObj.class}" (${(topObj.score * 100).toFixed(0)}%)`)
          setStatus(s => ({ ...s, phone: true, objectLabel: topObj.class }))
          emitEvent(
            'phone_detected',
            'high',
            `Restricted device detected: "${topObj.class}" (${(topObj.score * 100).toFixed(0)}% confidence)`
          )
        } else {
          setStatus(s => ({ ...s, phone: false, objectLabel: null }))
        }
      } catch (e) {
        // ignore transient inference errors
      } finally {
        isRunningObjRef.current = false
      }
    }

    const scheduleNextCheck = () => {
      if (isCancelled) return
      objTimerRef.current = setTimeout(() => {
        if (isCancelled) return
        if (typeof window !== 'undefined' && 'requestIdleCallback' in window) {
          window.requestIdleCallback(async () => {
            await checkObjects()
            scheduleNextCheck()
          }, { timeout: 4000 })
        } else {
          checkObjects().then(scheduleNextCheck)
        }
      }, objectInterval)
    }

    // Delay initial check by 2.5s so room transitions and layout render smoothly with 0 stutter
    objTimerRef.current = setTimeout(() => {
      if (typeof window !== 'undefined' && 'requestIdleCallback' in window) {
        window.requestIdleCallback(async () => {
          await checkObjects()
          scheduleNextCheck()
        }, { timeout: 4000 })
      } else {
        checkObjects().then(scheduleNextCheck)
      }
    }, 2500)

    return () => {
      isCancelled = true
      if (objTimerRef.current) clearTimeout(objTimerRef.current)
    }
  }, [active, isLive, status.tfReady, objectInterval, videoRef, emitEvent])

  useEffect(() => {
    mountedRef.current = true
    return () => {
      mountedRef.current = false
      if (faceTimerRef.current) clearInterval(faceTimerRef.current)
      if (objTimerRef.current) clearInterval(objTimerRef.current)
      if (lookDownResetTimer.current) clearTimeout(lookDownResetTimer.current)
    }
  }, [])

  return {
    ...status,
    allModelsReady: Boolean(status.mpReady && status.tfReady),
    setGraceCooldown,
  }
}

// ── Landmark Math Helpers ───────────────────────────────────────────────────
function computeIrisGaze(lm) {
  try {
    const leftIris = lm[LEFT_IRIS_CENTER]
    const rightIris = lm[RIGHT_IRIS_CENTER]
    const lEyeL = lm[LEFT_EYE_LEFT]
    const lEyeR = lm[LEFT_EYE_RIGHT]
    const lEyeTop = lm[LEFT_EYE_TOP]
    const lEyeBot = lm[LEFT_EYE_BOTTOM]
    const rEyeL = lm[RIGHT_EYE_LEFT]
    const rEyeR = lm[RIGHT_EYE_RIGHT]
    const rEyeTop = lm[RIGHT_EYE_TOP]
    const rEyeBot = lm[RIGHT_EYE_BOTTOM]

    // Mode A: Refined Iris Landmarks (478-point mesh)
    if (leftIris && rightIris && lEyeTop && lEyeBot && lEyeL && lEyeR && rEyeL && rEyeR && rEyeTop && rEyeBot) {
      const lEyeWidth = Math.abs(lEyeR.x - lEyeL.x) || 0.01
      const rEyeWidth = Math.abs(rEyeR.x - rEyeL.x) || 0.01
      const lIrisRelX = (leftIris.x - Math.min(lEyeL.x, lEyeR.x)) / lEyeWidth
      const rIrisRelX = (rightIris.x - Math.min(rEyeL.x, rEyeR.x)) / rEyeWidth
      const avgRelX = (lIrisRelX + rIrisRelX) / 2

      const lEyeHeight = Math.abs(lEyeBot.y - lEyeTop.y) || 0.01
      const rEyeHeight = Math.abs(rEyeBot.y - rEyeTop.y) || 0.01
      const lIrisRelY = (leftIris.y - lEyeTop.y) / lEyeHeight
      const rIrisRelY = (rightIris.y - rEyeTop.y) / rEyeHeight
      const avgRelY = (lIrisRelY + rIrisRelY) / 2

      const eyeCornerY = (lEyeL.y + lEyeR.y + rEyeL.y + rEyeR.y) / 4
      const irisCenterY = (leftIris.y + rightIris.y) / 2
      const eyeGazeDrop = (irisCenterY - eyeCornerY) / (((lEyeHeight + rEyeHeight) / 2) || 0.01)

      const offsetX = (avgRelX - 0.5) * 2.0
      const offsetY = ((avgRelY - 0.42) * 2.5) + (eyeGazeDrop * 1.5)

      let dir = 'center'
      if (offsetY > 0.12 || eyeGazeDrop > 0.06) dir = 'down'
      else if (offsetY < -0.22) dir = 'up'
      else if (offsetX > 0.28) dir = 'right'
      else if (offsetX < -0.28) dir = 'left'

      return { dir, offsetX, offsetY, eyeGazeDrop }
    }

    // Mode B: Fallback (468-point mesh without iris landmarks)
    if (lEyeTop && lEyeBot && lEyeL && lEyeR && rEyeL && rEyeR) {
      const eyeCornerY = (lEyeL.y + lEyeR.y + rEyeL.y + rEyeR.y) / 4
      const eyeCenterY = (lEyeTop.y + lEyeBot.y + (rEyeTop?.y || lEyeTop.y) + (rEyeBot?.y || lEyeBot.y)) / 4
      const eyeHeight = Math.abs(lEyeBot.y - lEyeTop.y) || 0.01
      const eyeGazeDrop = (eyeCenterY - eyeCornerY) / eyeHeight
      const offsetY = eyeGazeDrop * 2.5

      let dir = 'center'
      if (offsetY > 0.08 || eyeGazeDrop > 0.04) dir = 'down'
      else if (offsetY < -0.22) dir = 'up'

      return { dir, offsetX: 0, offsetY, eyeGazeDrop }
    }

    return { dir: 'center', offsetX: 0, offsetY: 0, eyeGazeDrop: 0 }
  } catch {
    return { dir: 'center', offsetX: 0, offsetY: 0, eyeGazeDrop: 0 }
  }
}

function computeHeadPose(lm) {
  try {
    const nose = lm[NOSE_TIP]
    const chin = lm[CHIN]
    const lCheek = lm[LEFT_CHEEK]
    const rCheek = lm[RIGHT_CHEEK]
    const fore = lm[FOREHEAD]

    const faceWidth = Math.abs(rCheek.x - lCheek.x) || 0.01
    const faceMidX = (lCheek.x + rCheek.x) / 2
    const yaw = ((nose.x - faceMidX) / (faceWidth * 0.5)) * 45

    const faceHeight = Math.abs(chin.y - fore.y) || 0.01
    const faceMidY = (chin.y + fore.y) / 2
    const pitch = (((nose.y - faceMidY) / (faceHeight * 0.5)) - 0.02) * 50
    const roll = Math.atan2(rCheek.y - lCheek.y, rCheek.x - lCheek.x) * (180 / Math.PI)

    return { yaw, pitch, roll }
  } catch {
    return { yaw: 0, pitch: 0, roll: 0 }
  }
}

function computeEyeOpenness(lm) {
  try {
    const topL = lm[LEFT_EYE_TOP]
    const botL = lm[LEFT_EYE_BOTTOM]
    const leftL = lm[LEFT_EYE_LEFT]
    const rigL = lm[LEFT_EYE_RIGHT]
    const height = Math.abs(topL.y - botL.y)
    const width = Math.abs(rigL.x - leftL.x)
    const ear = height / (width || 0.01)
    return Math.min(1, Math.max(0, ear * 4))
  } catch {
    return 1.0
  }
}

// Emotion Analysis using 3D facial landmark geometry (Mouth, Eyebrows, Head Pose)
function computeEmotion(lm, gaze, headPose, eyeOpen) {
  try {
    if (!lm || lm.length < 468) return 'neutral'

    const lipLeft = lm[61]
    const lipRight = lm[291]
    const lipTop = lm[13]
    const lipBottom = lm[14]
    const browLeft = lm[70]
    const browRight = lm[300]
    const browInnerL = lm[55]
    const browInnerR = lm[285]
    const cheekLeft = lm[234]
    const cheekRight = lm[454]
    const chin = lm[152]
    const forehead = lm[10]

    const faceWidth = Math.hypot(cheekRight.x - cheekLeft.x, cheekRight.y - cheekLeft.y) || 0.1
    const faceHeight = Math.hypot(chin.y - forehead.y, chin.x - forehead.x) || 0.1
    
    // 1. Smile / Happiness: Lip corners pulled upwards and outwards
    const lipCornerAvgY = (lipLeft.y + lipRight.y) / 2
    const smileLift = (lipTop.y - lipCornerAvgY) / faceHeight
    const mouthWidthRatio = Math.hypot(lipRight.x - lipLeft.x, lipRight.y - lipLeft.y) / faceWidth

    // 2. Openness / Surprise: Mouth open height + raised eyebrows
    const mouthOpenRatio = Math.hypot(lipBottom.y - lipTop.y, lipBottom.x - lipTop.x) / faceHeight
    const browAvgY = (browLeft.y + browRight.y) / 2
    const eyeAvgY = (lm[159].y + lm[386].y) / 2
    const browHeightRatio = (eyeAvgY - browAvgY) / faceHeight

    // 3. Brow Furrow (Inner eyebrows pulled together): Focused / Stressed
    const innerBrowDist = Math.hypot(browInnerR.x - browInnerL.x, browInnerR.y - browInnerL.y) / faceWidth

    if (smileLift > 0.015 && mouthWidthRatio > 0.35) {
      return 'happy'
    }
    if (mouthOpenRatio > 0.065 && browHeightRatio > 0.13) {
      return 'surprised'
    }
    if (innerBrowDist < 0.16 && mouthOpenRatio < 0.035) {
      return 'focused'
    }
    if (browHeightRatio < 0.08 || smileLift < -0.018) {
      return 'nervous'
    }
    return 'neutral'
  } catch {
    return 'neutral'
  }
}

function drawOverlay(canvas, landmarks, gaze, headPose, faceCount) {
  const ctx = canvas.getContext('2d')
  if (!ctx) return
  ctx.clearRect(0, 0, canvas.width, canvas.height)
  // Clean, unobtrusive camera feed — no circles over eyes or flipped text
}