// Map SpeechRecognition / getUserMedia / server STT failures to a message and
// concrete recovery actions. The room used to collapse every failure into "switch
// to Type mode" + a generic toast, which hides fixable causes (denied permission,
// wrong device, mic unplugged) behind a permanent downgrade.

/** @returns {{kind:string, title:string, message:string, actions:string[]}} actions: retry | repeat | device */
export function describeVoiceFailure(input) {
  const code = String(input?.error_code || input?.error || input?.name || input?.reason || '').toLowerCase()
  if (code === 'not-allowed' || code === 'service-not-allowed' || code === 'notallowederror' || code === 'permissiondeniederror') {
    return {
      kind: 'permission', title: 'Microphone is blocked',
      message: 'FixItLab cannot use the microphone. Allow it in your computer\'s privacy settings, then try again.',
      actions: ['retry', 'device'],
    }
  }
  if (code === 'audio-capture' || code === 'notfounderror' || code === 'devicesnotfounderror') {
    return {
      kind: 'no_device', title: 'No microphone found',
      message: 'No working microphone was detected. Plug one in or pick a different one.',
      actions: ['device', 'retry'],
    }
  }
  if (code === 'notreadableerror' || code === 'trackstarterror') {
    return {
      kind: 'busy', title: 'Microphone is busy',
      message: 'Another app may be using the microphone. Close it and try again.',
      actions: ['retry', 'device'],
    }
  }
  if (code === 'network') {
    return {
      kind: 'network', title: 'Speech service unreachable',
      message: "Your browser's speech recognition could not reach its service. Check your connection and try again.",
      actions: ['retry', 'repeat'],
    }
  }
  if (code === 'unsupported' || code === 'notsupportederror') {
    return {
      kind: 'unsupported', title: 'Voice input is not supported here',
      message: 'This browser cannot turn speech into text. Use the desktop app, Chrome or Edge.',
      actions: [],
    }
  }
  if (code === 'no_signal') {
    return {
      kind: 'no_signal', title: 'No sound is coming from the microphone',
      message: 'The microphone is on but only silence arrives. Check that it is not muted. On a Mac, after '
        + 'installing a new version: open System Settings > Privacy & Security > Microphone, remove FixItLab '
        + 'from the list or turn it off and on, then quit and reopen FixItLab.',
      actions: ['retry', 'device'],
    }
  }
  if (code === 'track_ended') {
    return {
      kind: 'disconnected', title: 'Microphone disconnected',
      message: 'The microphone stopped sending audio. Reconnect it or choose another one.',
      actions: ['device', 'retry'],
    }
  }
  if (code === 'stt_unavailable' || code === 'error') {
    return {
      kind: 'stt', title: "Couldn't transcribe that",
      message: input?.message || 'Speech recognition failed. Please say it again.',
      actions: ['retry', 'repeat', 'device'],
    }
  }
  return {
    kind: 'unknown', title: 'Voice input problem',
    message: input?.message || 'Something went wrong with voice input. Please try again.',
    actions: ['retry', 'repeat', 'device'],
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
