// Map SpeechRecognition / getUserMedia / server STT failures to a message and
// concrete recovery actions. The room used to collapse every failure into "switch
// to Type mode" + a generic toast, which hides fixable causes (denied permission,
// wrong device, mic unplugged) behind a permanent downgrade.

/** @returns {{kind:string, title:string, message:string, actions:string[]}} actions: retry | type | device | reload */
export function describeVoiceFailure(input) {
  const code = String(input?.error_code || input?.error || input?.name || input?.reason || '').toLowerCase()
  if (code === 'not-allowed' || code === 'service-not-allowed' || code === 'notallowederror' || code === 'permissiondeniederror') {
    return {
      kind: 'permission', title: 'Microphone is blocked',
      message: 'FixItLab cannot use the microphone. Allow it in your computer\'s privacy settings, then retry. You can keep going by typing.',
      actions: ['retry', 'type'],
    }
  }
  if (code === 'audio-capture' || code === 'notfounderror' || code === 'devicesnotfounderror') {
    return {
      kind: 'no_device', title: 'No microphone found',
      message: 'No working microphone was detected. Plug one in or pick a different one, or type your answers.',
      actions: ['device', 'retry', 'type'],
    }
  }
  if (code === 'notreadableerror' || code === 'trackstarterror') {
    return {
      kind: 'busy', title: 'Microphone is busy',
      message: 'Another app may be using the microphone. Close it and retry, or type your answer.',
      actions: ['retry', 'device', 'type'],
    }
  }
  if (code === 'network') {
    return {
      kind: 'network', title: 'Speech service unreachable',
      message: "Your browser's speech recognition could not reach its service. Check your connection and retry, or type your answer.",
      actions: ['retry', 'type'],
    }
  }
  if (code === 'unsupported' || code === 'notsupportederror') {
    return {
      kind: 'unsupported', title: 'Voice input is not supported here',
      message: 'This browser cannot transcribe speech. The interview continues in Type mode; Chrome or Edge give you voice input.',
      actions: ['type'],
    }
  }
  if (code === 'track_ended') {
    return {
      kind: 'disconnected', title: 'Microphone disconnected',
      message: 'The microphone stopped sending audio. Reconnect it or choose another one, or type your answer.',
      actions: ['device', 'retry', 'type'],
    }
  }
  if (code === 'stt_unavailable' || code === 'error') {
    return {
      kind: 'stt', title: "Couldn't transcribe that",
      message: input?.message || 'Speech recognition failed. Retry, or type your answer.',
      actions: ['retry', 'type'],
    }
  }
  return {
    kind: 'unknown', title: 'Voice input problem',
    message: input?.message || 'Something went wrong with voice input. Retry, or type your answer.',
    actions: ['retry', 'type'],
  }
}

/**
 * Coarse turn phase for the interviewer tile / end-of-turn indicator.
 * Priority order matters: a held "still thinking" turn is still the candidate's turn.
 */
export function derivePhase({ processing, thinking, speaking, listening, transcribing, candidateSpeaking, held }) {
  if (speaking) return 'interviewer_speaking'
  if (transcribing) return 'transcribing'
  if (thinking || processing) return 'interviewer_thinking'
  if (listening && held) return 'candidate_thinking'
  if (listening && candidateSpeaking) return 'candidate_speaking'
  if (listening) return 'candidate_turn'
  return 'idle'
}
