import { useEffect, useRef, useState, useCallback } from 'react'

/**
 * Virtual background for the interview camera preview.
 *
 * HARD REQUIREMENT: this must work offline and with NO paid API / no required
 * remote model. Every background option therefore renders with pure 2D-canvas
 * compositing that ships in the browser — blur, solid colors and gradients all
 * work without downloading anything.
 *
 * Person segmentation (cutting the background out behind the person) is treated
 * as *progressive enhancement*: if MediaPipe's free Selfie Segmentation model
 * loads from our own origin we use it for a clean cut-out; if it does NOT load
 * (missing assets, slow link, unsupported browser) we fall back to a full-frame
 * stylized effect that still visibly changes the preview. We NEVER show an empty
 * canvas.
 */

export const VIRTUAL_BACKGROUNDS = [
  { id: 'none', label: 'None', type: 'none' },
  { id: 'blur', label: 'Blur', type: 'blur' },
  { id: 'indigo', label: 'Indigo', type: 'color', color: '#312e81' },
  { id: 'slate', label: 'Slate', type: 'color', color: '#0f172a' },
  { id: 'teal', label: 'Teal', type: 'color', color: '#134e4a' },
  { id: 'office', label: 'Office', type: 'gradient', colors: ['#4b5563', '#374151', '#1f2937'] },
  { id: 'brand', label: 'FixitLab', type: 'gradient', colors: ['#0891b2', '#4f46e5', '#312e81'] },
]

// The segmentation model is served SAME-ORIGIN, with no CDN fallback. The old
// cdn.jsdelivr.net load never actually worked in production: gateway/nginx.prod.conf
// ships `script-src 'self' 'unsafe-inline' 'unsafe-eval' https://checkout.razorpay.com`,
// so the tag was refused by CSP before the request left the browser and every
// user silently got the no-model path below. The files now come from the pinned
// @mediapipe/selfie_segmentation npm package, copied into
// public/vendor/selfie_segmentation/ at build time.
//
// This stays PROGRESSIVE ENHANCEMENT regardless: if the model fails to load for
// any reason we still fall back to the no-model compositor, never a blank canvas.
const SEGMENTER_BASE =
  (typeof import.meta !== 'undefined' && import.meta.env?.VITE_SEGMENTER_URL) ||
  '/vendor/selfie_segmentation'

/**
 * Candidate bases, most-preferred first, deduped.
 *
 * Kept as a list because getSegmenter() iterates it and because the offline
 * tests assert every entry is same-origin — that assertion is what stops a CDN
 * being quietly reintroduced.
 */
export function segmenterSources() {
  return [SEGMENTER_BASE].filter((v, i, a) => v && a.indexOf(v) === i)
}

// Module-level singletons so the (optional) model is loaded at most once and the
// result is shared across every preview instance.
let segmenterPromise = null
let segmenterUnavailable = false

function loadScript(src, timeoutMs = 6000) {
  return new Promise((resolve, reject) => {
    if (document.querySelector(`script[src="${src}"]`)) {
      resolve()
      return
    }
    const script = document.createElement('script')
    script.src = src
    // Only cross-origin sources need the CORS attribute. Setting it on a
    // same-origin path would force a CORS check that a plain static file server
    // has no reason to satisfy, turning the self-hosted copy into a load error.
    if (/^https?:\/\//i.test(src)) script.crossOrigin = 'anonymous'
    let done = false
    const finish = (ok, err) => {
      if (done) return
      done = true
      clearTimeout(timer)
      // Remove the dead tag so a later attempt at the same src isn't
      // short-circuited by the `script[src=...]` lookup above into a false
      // "already loaded" resolve.
      if (!ok) script.remove()
      ok ? resolve() : reject(err || new Error('script load failed'))
    }
    const timer = setTimeout(() => finish(false, new Error('script load timeout')), timeoutMs)
    script.onload = () => finish(true)
    script.onerror = () => finish(false)
    document.head.appendChild(script)
  })
}

async function getSegmenter() {
  // Once we know it's unavailable, never retry — that would re-hang every frame.
  if (segmenterUnavailable) return null
  if (segmenterPromise) return segmenterPromise
  segmenterPromise = (async () => {
    let lastErr = null
    for (const base of segmenterSources()) {
      try {
        await loadScript(`${base}/selfie_segmentation.js`)
        const SelfieSegmentation = window.SelfieSegmentation
        if (!SelfieSegmentation) throw new Error('Segmentation unavailable')
        // locateFile must point at the SAME base the script came from — the
        // model's .tflite/.wasm siblings are resolved through it, so a mismatch
        // would fetch the weights from somewhere other than the shipped copy.
        const segmenter = new SelfieSegmentation({
          locateFile: (file) => `${base}/${file}`,
        })
        segmenter.setOptions({ modelSelection: 1, selfieMode: true })
        await segmenter.initialize()
        return segmenter
      } catch (err) {
        lastErr = err
      }
    }
    throw lastErr || new Error('Segmentation unavailable')
  })().catch((err) => {
    // Mark unavailable so the render loop permanently uses the no-model path.
    segmenterUnavailable = true
    segmenterPromise = null
    throw err
  })
  return segmenterPromise
}

function paintBackdrop(ctx, w, h, bg) {
  if (bg.type === 'color') {
    ctx.fillStyle = bg.color
    ctx.fillRect(0, 0, w, h)
    return
  }
  if (bg.type === 'gradient') {
    const grd = ctx.createLinearGradient(0, 0, w, h)
    const stops = bg.colors
    stops.forEach((c, i) => grd.addColorStop(i / Math.max(stops.length - 1, 1), c))
    ctx.fillStyle = grd
    ctx.fillRect(0, 0, w, h)
    return
  }
  // Fallback neutral
  ctx.fillStyle = '#0f172a'
  ctx.fillRect(0, 0, w, h)
}

/**
 * NO-MODEL path — always works, never blank. Draws a stylized full-frame effect
 * for the chosen background so the option visibly changes the preview:
 *  - blur:     a privacy blur of the live video
 *  - color/gradient: the chosen backdrop fills the frame and the live video is
 *    composited on top through a soft radial window — the person stays clearly
 *    visible in the center while the chosen color frames the edges. This gives a
 *    convincing "background replaced" look without any ML segmentation.
 *
 * The video is first rendered (and edge-faded) on an offscreen layer so the
 * fade reveals the backdrop color underneath — not transparency.
 */
function compositeNoModel(ctx, video, w, h, bg, layerCanvas) {
  ctx.save()
  ctx.clearRect(0, 0, w, h)

  if (bg.type === 'blur') {
    ctx.filter = 'blur(12px)'
    ctx.drawImage(video, 0, 0, w, h)
    ctx.filter = 'none'
    ctx.restore()
    return
  }

  // 1. Fill the visible canvas with the chosen backdrop.
  paintBackdrop(ctx, w, h, bg)

  // 2. On an offscreen layer, draw the video and fade its edges to transparent
  //    using a radial mask (destination-in keeps only the center of the video).
  if (layerCanvas) {
    if (layerCanvas.width !== w || layerCanvas.height !== h) {
      layerCanvas.width = w
      layerCanvas.height = h
    }
    const lc = layerCanvas.getContext('2d')
    if (lc) {
      lc.clearRect(0, 0, w, h)
      lc.globalCompositeOperation = 'source-over'
      lc.drawImage(video, 0, 0, w, h)

      const mask = lc.createRadialGradient(
        w / 2, h * 0.46, Math.min(w, h) * 0.16,
        w / 2, h * 0.46, Math.max(w, h) * 0.62,
      )
      mask.addColorStop(0, 'rgba(0,0,0,1)')
      mask.addColorStop(0.6, 'rgba(0,0,0,1)')
      mask.addColorStop(1, 'rgba(0,0,0,0)')
      lc.globalCompositeOperation = 'destination-in'
      lc.fillStyle = mask
      lc.fillRect(0, 0, w, h)
      lc.globalCompositeOperation = 'source-over'

      // 3. Composite the edge-faded video over the backdrop. Where the video
      //    faded out, the backdrop color shows through.
      ctx.drawImage(layerCanvas, 0, 0, w, h)
    }
  } else {
    // No offscreen layer available — still show the person, just over the color.
    ctx.drawImage(video, 0, 0, w, h)
  }

  ctx.restore()
}

/**
 * MODEL path — proper person cut-out using the segmentation mask.
 * `results.image` is the camera frame, `results.segmentationMask` is white where
 * the person is.
 *
 * The person is cut out on a CLEAN offscreen layer (mask → source-in → image),
 * then composited over the backdrop. Doing the cut-out on a fresh layer is what
 * keeps the backdrop visible everywhere the person is NOT — compositing the
 * cut-out directly onto an already-painted backdrop would keep the full frame.
 */
function compositeWithMask(ctx, image, mask, w, h, bg, sourceVideo, layerCanvas) {
  ctx.save()
  ctx.clearRect(0, 0, w, h)

  // 1. Backdrop fills the visible canvas.
  if (bg.type === 'blur') {
    ctx.filter = 'blur(16px)'
    ctx.drawImage(sourceVideo || image, 0, 0, w, h)
    ctx.filter = 'none'
  } else {
    paintBackdrop(ctx, w, h, bg)
  }

  // 2. Build the person cut-out on a clean offscreen layer.
  let personLayer = layerCanvas
  if (personLayer) {
    if (personLayer.width !== w || personLayer.height !== h) {
      personLayer.width = w
      personLayer.height = h
    }
    const lc = personLayer.getContext('2d')
    if (lc) {
      lc.save()
      lc.clearRect(0, 0, w, h)
      lc.globalCompositeOperation = 'source-over'
      lc.drawImage(mask, 0, 0, w, h)
      lc.globalCompositeOperation = 'source-in'
      lc.drawImage(image, 0, 0, w, h)
      lc.restore()
    } else {
      personLayer = null
    }
  }

  // 3. Draw the cut-out person over the backdrop.
  if (personLayer) {
    ctx.drawImage(personLayer, 0, 0, w, h)
  } else {
    // No offscreen layer — degrade to showing the full frame (still not blank).
    ctx.drawImage(image, 0, 0, w, h)
  }

  ctx.restore()
}

export function useVirtualBackground({ videoRef, stream, backgroundId, enabled }) {
  const canvasRef = useRef(null)
  const rafRef = useRef(null)
  const bgRef = useRef(null)
  const [ready, setReady] = useState(false)
  const [loading, setLoading] = useState(false)

  const bg = VIRTUAL_BACKGROUNDS.find((b) => b.id === backgroundId) || VIRTUAL_BACKGROUNDS[0]
  // We render to the canvas for ANY non-"none" background, regardless of whether
  // the ML model is available — the no-model path guarantees a visible result.
  const needsSegmentation = enabled && !!stream && bg.type !== 'none'

  // Keep the latest bg in a ref so the running RAF loop always composites the
  // currently-selected background without restarting the loop on every change.
  bgRef.current = bg

  const stopLoop = useCallback(() => {
    if (rafRef.current) {
      cancelAnimationFrame(rafRef.current)
      rafRef.current = null
    }
  }, [])

  useEffect(() => {
    if (!enabled || !stream || !videoRef?.current) {
      stopLoop()
      setReady(false)
      return undefined
    }

    const video = videoRef.current
    // Always attach the stream to the (hidden or visible) source video element.
    if (video.srcObject !== stream) video.srcObject = stream
    video.muted = true
    video.playsInline = true
    video.play().catch(() => {})

    if (!needsSegmentation) {
      // "None" — the component shows the raw <video> directly; no canvas work.
      stopLoop()
      setReady(true)
      setLoading(false)
      return () => stopLoop()
    }

    let cancelled = false
    setLoading(true)
    let segmenter = null
    let sending = false
    // Offscreen layer used by the no-model path to edge-fade the video over the
    // backdrop color. Created once per loop; lives only as long as the effect.
    const layerCanvas =
      typeof document !== 'undefined' ? document.createElement('canvas') : null

    const ensureCanvasSize = () => {
      const canvas = canvasRef.current
      if (!canvas || !video.videoWidth) return false
      if (canvas.width !== video.videoWidth || canvas.height !== video.videoHeight) {
        canvas.width = video.videoWidth
        canvas.height = video.videoHeight
      }
      return true
    }

    const drawNoModel = () => {
      const canvas = canvasRef.current
      if (!canvas) return
      const ctx = canvas.getContext('2d')
      if (ctx) compositeNoModel(ctx, video, canvas.width, canvas.height, bgRef.current, layerCanvas)
    }

    // --- Render loop -------------------------------------------------------
    // We immediately start a no-model loop so the preview is NEVER blank, then
    // try to upgrade to true segmentation in the background. If the model loads,
    // the onResults callback takes over the canvas; if it never loads, the
    // no-model loop keeps running.
    let useModel = false
    let lastFrameTime = -1

    const loop = async () => {
      if (cancelled) return
      // The screen refreshes faster than the camera delivers: don't segment the same frame twice.
      if (!ensureCanvasSize() || (video.currentTime > 0 && video.currentTime === lastFrameTime)) {
        rafRef.current = requestAnimationFrame(loop)
        return
      }
      lastFrameTime = video.currentTime
      if (useModel && segmenter && !sending) {
        sending = true
        try {
          await segmenter.send({ image: video })
        } catch {
          // A frame failure shouldn't kill the loop or blank the canvas.
          drawNoModel()
        } finally {
          sending = false
        }
      } else if (!useModel) {
        drawNoModel()
      }
      rafRef.current = requestAnimationFrame(loop)
    }

    setReady(true)
    setLoading(false)
    rafRef.current = requestAnimationFrame(loop)

    // Try to upgrade to the ML cut-out (best-effort, never required).
    getSegmenter()
      .then((seg) => {
        if (cancelled || !seg) return
        segmenter = seg
        seg.onResults((results) => {
          if (cancelled) return
          const canvas = canvasRef.current
          if (!canvas) return
          const ctx = canvas.getContext('2d')
          if (!ctx) return
          if (!results.image || !results.segmentationMask) {
            drawNoModel()
            return
          }
          compositeWithMask(
            ctx,
            results.image,
            results.segmentationMask,
            canvas.width,
            canvas.height,
            bgRef.current,
            video,
            layerCanvas,
          )
        })
        useModel = true
      })
      .catch(() => {
        // Model unavailable — the no-model loop is already running, nothing to do.
        useModel = false
      })

    return () => {
      cancelled = true
      stopLoop()
    }
    // Intentionally NOT depending on backgroundId: the loop reads bgRef each
    // frame, so switching backgrounds is instant and never restarts the model.
  }, [enabled, stream, needsSegmentation, videoRef, stopLoop])

  return { canvasRef, ready, loading, needsSegmentation, bg }
}
