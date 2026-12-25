/** Tell ``onEnded(kind)`` when a camera or microphone stops on its own (unplugged, or permission withdrawn). */
export function watchTracks(stream, onEnded) {
  const off = (stream?.getTracks?.() || []).map((track) => {
    const listener = () => onEnded(track.kind)
    track.addEventListener?.('ended', listener)
    return () => track.removeEventListener?.('ended', listener)
  })
  return () => off.forEach((stop) => stop())
}
