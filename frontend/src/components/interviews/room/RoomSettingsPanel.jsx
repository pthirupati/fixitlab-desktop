import { Mic, Video } from 'lucide-react'
import MicLevelMeter from './MicLevelMeter'

/** In-room audio settings: device pickers, live level meter, turn-taking mode and pace. */
export default function RoomSettingsPanel({
  audioDevices = [], videoDevices = [], selectedAudioId = '', selectedVideoId = '',
  onSelectAudio, onSelectVideo, stream, micOn, mode, onModeChange, relaxed, onRelaxedChange,
  sttUsesDefaultMic = false, bargeIn = false, onBargeInChange,
}) {
  return (
    <div className="absolute right-3 bottom-14 z-30 w-72 rounded-xl border border-surface-700 bg-surface-900 p-3 shadow-xl space-y-3 text-xs text-surface-300" role="dialog" aria-label="Audio and turn-taking settings" data-testid="room-settings">
      <label className="block space-y-1">
        <span className="flex items-center gap-1"><Mic size={12} /> Microphone</span>
        <select value={selectedAudioId} onChange={(e) => onSelectAudio(e.target.value)} className="input-field text-xs w-full">
          <option value="">System default</option>
          {audioDevices.map((d) => (
            <option key={d.deviceId} value={d.deviceId}>{d.label || `Mic ${d.deviceId.slice(0, 6)}`}</option>
          ))}
        </select>
      </label>
      <MicLevelMeter stream={stream} active={micOn} />
      {sttUsesDefaultMic && (
        <p className="text-[10px] text-surface-500">
          Browser speech recognition always listens to your system default microphone. This picker changes the level meter and recording.
        </p>
      )}
      {videoDevices.length > 1 && (
        <label className="block space-y-1">
          <span className="flex items-center gap-1"><Video size={12} /> Camera</span>
          <select value={selectedVideoId} onChange={(e) => onSelectVideo(e.target.value)} className="input-field text-xs w-full">
            <option value="">System default</option>
            {videoDevices.map((d) => (
              <option key={d.deviceId} value={d.deviceId}>{d.label || `Camera ${d.deviceId.slice(0, 6)}`}</option>
            ))}
          </select>
        </label>
      )}
      <fieldset className="space-y-1">
        <legend className="text-surface-400 mb-1">How should answers end?</legend>
        <label className="flex items-start gap-2">
          <input type="radio" name="rm-mode" checked={mode === 'hands_free'} onChange={() => onModeChange('hands_free')} className="mt-0.5" />
          <span><strong className="text-surface-200">Hands-free.</strong> I detect when you pause after a finished thought.</span>
        </label>
        <label className="flex items-start gap-2">
          <input type="radio" name="rm-mode" checked={mode === 'push_to_talk'} onChange={() => onModeChange('push_to_talk')} className="mt-0.5" />
          <span><strong className="text-surface-200">Push-to-talk.</strong> Hold Space to talk; release to send. Never cuts you off.</span>
        </label>
      </fieldset>
      {onBargeInChange && (
        <label className="flex items-center gap-2">
          <input type="checkbox" checked={bargeIn} onChange={(e) => onBargeInChange(e.target.checked)} />
          <span>Let me interrupt by talking (use headphones)</span>
        </label>
      )}
      <label className="flex items-center gap-2">
        <input type="checkbox" checked={relaxed} onChange={(e) => onRelaxedChange(e.target.checked)} />
        <span>Take your time: wait longer before ending my answer</span>
      </label>
    </div>
  )
}
