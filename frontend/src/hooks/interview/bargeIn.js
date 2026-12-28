// Barge-in: decide, from mic energy alone, that the candidate started talking
// over the interviewer, and decide what to do once we know what they said.
//
// Previous behaviour (InterviewRoom): fixed threshold 0.48 on a 0-1 scale held
// for 14 animation frames AFTER an 1800 ms grace from TTS start. Normal speech
// sits around 0.15-0.35 on that scale, so the candidate had to shout, and could
// never interrupt in the first 1.8 s. The grace existed because speaker->mic
// bleed otherwise self-triggers; here we measure that bleed instead of
// guessing: a noise/echo baseline is learned while the interviewer talks and
// the trigger threshold is derived from it.

export const BARGE_DEFAULTS = Object.freeze({
  minLevel: 0.17,        // absolute floor of the 0-1 mic scale (avg byte / 80)
  ratio: 1.9,            // must exceed baseline*ratio + headroom
  headroom: 0.07,
  graceMs: 200,          // learn the echo baseline this long after TTS starts
  confirmMs: 170,        // sustained speech needed -> reaction ~ confirmMs + one frame
  dropoutMs: 90,         // tolerated gap inside one burst (plosives, frame jitter)
  tailMs: 250,           // reverb tail after a sentence ends
  baselineRise: 0.01,    // slow: a candidate ramping up must not be absorbed into the echo estimate
  baselineFall: 0.002,   // ~8 s time constant at 60 fps
})

export function createBargeInDetector(cfg = {}) {
  const c = { ...BARGE_DEFAULTS, ...cfg }
  let active = false      // the interviewer's turn is in progress (includes pauses between sentences)
  let audible = false     // sound is actually coming out of the speaker right now
  let audioOnAt = 0
  let audioOffAt = -1e9
  let baseline = 0
  let overSince = 0
  let lastOverAt = 0
  let fired = false
  let ambient = 0         // the room's own level while the interviewer is not talking

  // Speaker->mic bleed only exists while audio is audible (plus a short reverb tail).
  // In a pause between sentences, or during a lead-in pause, anything above the
  // absolute floor is the candidate, so they can cut in there too.
  const echoLikely = (now) => audible || now - audioOffAt < c.tailMs
  // A fan that is louder than the fixed floor must not count as the candidate interrupting.
  const floor = () => Math.max(c.minLevel, ambient * 1.4 + c.headroom)
  const threshold = (now = audioOnAt) => (
    echoLikely(now) ? Math.max(floor(), baseline * c.ratio + c.headroom) : floor()
  )

  const api = {
    /** The interviewer's turn began. `audible:false` when sound has not started yet (lead pause, TTS fetch). */
    ttsStarted(now, { audible: isAudible = true } = {}) {
      active = true
      baseline = 0
      overSince = 0
      lastOverAt = 0
      fired = false
      audible = false
      audioOffAt = -1e9
      if (isAudible) api.audio(true, now)
    },
    /** Sound started/stopped coming out of the speaker (per sentence). Relearns the echo level on each onset. */
    audio(on, now) {
      if (on && !audible) {
        audible = true
        if (overSince) {
          // The candidate was already talking when this sentence began: that energy is
          // NOT echo. Keep what we knew and skip the learning window so their burst
          // keeps counting toward the confirm time.
          audioOnAt = -1e9
        } else {
          audioOnAt = now
          baseline = 0
        }
      } else if (!on && audible) {
        audible = false
        audioOffAt = now
      }
    },
    /** A level heard while nobody should be making a sound: falls at once, rises slowly. */
    room(level) {
      ambient = level < ambient ? level : ambient + (level - ambient) * 0.01
    },
    /** What fired turned out not to be a voice: keep listening for a real interruption. */
    rearm() {
      fired = false
      overSince = 0
      lastOverAt = 0
    },
    ttsEnded() {
      active = false
      audible = false
      fired = false
      overSince = 0
    },
    /**
     * Feed one mic level sample. Returns true exactly once per utterance, when
     * sustained speech above the adaptive threshold is confirmed.
     */
    feed(level, now) {
      if (!active || fired) return false
      if (audible && now - audioOnAt < c.graceMs) {
        // Echo-only window: learn how loud our own speaker is at the mic.
        baseline = Math.max(baseline, level)
        return false
      }
      const thr = threshold(now)
      if (level > thr) {
        if (!overSince) overSince = now
        lastOverAt = now
        if (now - overSince >= c.confirmMs) {
          fired = true
          return true
        }
      } else {
        if (overSince && now - lastOverAt > c.dropoutMs) overSince = 0
        // Echo level: rises fast, falls very slowly, and only from sub-threshold
        // samples, while sound is audible.
        if (audible) baseline += (level - baseline) * (level > baseline ? c.baselineRise : c.baselineFall)
      }
      return false
    },
    threshold,
    baseline: () => baseline,
    isActive: () => active,
  }
  return api
}

const ACK_ONLY = /^(?:(?:yes|yeah|yep|yup|ok|okay|sure|right|alright|mm+[- ]?hm+|mm+|mhm|uh[- ]?huh|hmm+|hm+|got it|i see|go on|go ahead|please continue|continue|sorry|thanks|thank you|exactly|cool|fine)\b[\s,.!-]*)+$/i

/**
 * After the candidate interrupted, what should the interviewer do?
 *   'resume'  noise, a cough, "mm-hm", "go on": pick up where we were cut off
 *   'answer'  substantive speech: treat as the candidate's turn, do NOT resume
 * @param {{text:string, remainingChunks:number}} p
 */
export function decideAfterBargeIn({ text, remainingChunks = 0 } = {}) {
  const t = (text || '').trim()
  if (!t) return remainingChunks > 0 ? 'resume' : 'answer'
  const wc = t.split(/\s+/).length
  if (wc <= 4 && ACK_ONLY.test(t) && remainingChunks > 0) return 'resume'
  return 'answer'
}
