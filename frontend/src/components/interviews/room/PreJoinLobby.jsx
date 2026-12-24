import { Loader2, Mic, MicOff, Video, VideoOff, Volume2 } from 'lucide-react'
import InterviewVideoPreview from '../InterviewVideoPreview'
import MicLevelMeter from './MicLevelMeter'
import MicTest from './MicTest'

/**
 * The screen shown before every join and rejoin. Camera and microphone start off and are only
 * opened when the candidate switches them on here.
 */
export default function PreJoinLobby({
  stream, micOn, cameraOn, onToggleMic, onToggleCamera, mediaBusy, mediaError,
  audioDevices, videoDevices, selectedAudioId, selectedVideoId, onSelectAudio, onSelectVideo,
  language, onLanguage, languageLocked = false, voiceConfig, backgroundId, onBackgroundChange,
}) {
  const canTest = !!voiceConfig?.uses_server_stt && (voiceConfig.stt_languages || ['en']).includes(language)
  return (
    <div className="space-y-4" data-testid="pre-join">
      <div className="aspect-video rounded-xl overflow-hidden border border-surface-700">
        <InterviewVideoPreview
          stream={stream}
          cameraOn={cameraOn}
          backgroundId={backgroundId}
          onBackgroundChange={onBackgroundChange}
          className="w-full h-full min-h-[200px]"
          mirror
          placeholder="Your camera is off. It stays off unless you turn it on."
        />
      </div>

      <div className="flex flex-wrap gap-3">
        <button
          type="button"
          onClick={onToggleMic}
          disabled={mediaBusy}
          aria-pressed={micOn}
          className={`interview-media-btn flex-1 min-w-[180px] ${micOn ? 'interview-media-btn-active' : 'interview-media-btn-primary'}`}
        >
          {micOn ? <Mic size={16} /> : <MicOff size={16} />}
          {micOn ? 'Microphone is on' : 'Turn on microphone'}
        </button>
        <button
          type="button"
          onClick={onToggleCamera}
          disabled={mediaBusy}
          aria-pressed={cameraOn}
          className={`interview-media-btn flex-1 min-w-[180px] ${cameraOn ? 'interview-media-btn-active' : ''}`}
        >
          {cameraOn ? <Video size={16} /> : <VideoOff size={16} />}
          {cameraOn ? 'Camera is on' : 'Turn on camera (optional)'}
        </button>
        {mediaBusy && <Loader2 size={16} className="animate-spin self-center text-indigo-300" />}
      </div>
      <p className="text-xs text-surface-500">
        The microphone is needed to answer, because this interview is spoken. The camera is optional and is never recorded to our servers.
      </p>

      {mediaError && (
        <p className="rounded-lg border border-amber-500/30 bg-amber-500/10 px-3 py-2 text-xs text-amber-100" role="alert">{mediaError}</p>
      )}

      {micOn && stream && (
        <div className="space-y-1.5">
          <p className="text-xs text-surface-400 flex items-center gap-1.5">
            <Mic size={12} className="text-emerald-400" /> Microphone level: speak to check
          </p>
          <MicLevelMeter stream={stream} active={micOn} />
          {canTest && <MicTest stream={stream} format={voiceConfig.stt_audio_format} language={language} />}
        </div>
      )}

      {(micOn && audioDevices.length > 1) || (cameraOn && videoDevices.length > 1) ? (
        <div className="grid sm:grid-cols-2 gap-2">
          {micOn && audioDevices.length > 1 && (
            <label className="text-xs text-surface-400 space-y-1">
              <span className="flex items-center gap-1"><Mic size={12} /> Microphone</span>
              <select value={selectedAudioId} onChange={(e) => onSelectAudio(e.target.value)} className="input-field text-xs w-full">
                <option value="">System default</option>
                {audioDevices.map((d) => <option key={d.deviceId} value={d.deviceId}>{d.label || `Mic ${d.deviceId.slice(0, 6)}`}</option>)}
              </select>
            </label>
          )}
          {cameraOn && videoDevices.length > 1 && (
            <label className="text-xs text-surface-400 space-y-1">
              <span className="flex items-center gap-1"><Video size={12} /> Camera</span>
              <select value={selectedVideoId} onChange={(e) => onSelectVideo(e.target.value)} className="input-field text-xs w-full">
                <option value="">System default</option>
                {videoDevices.map((d) => <option key={d.deviceId} value={d.deviceId}>{d.label || `Camera ${d.deviceId.slice(0, 6)}`}</option>)}
              </select>
            </label>
          )}
        </div>
      ) : null}

      <label className="flex flex-col gap-1 text-xs text-surface-400">
        <span className="font-medium text-surface-300 flex items-center gap-1"><Volume2 size={12} /> Interview language</span>
        <select
          value={language}
          onChange={(e) => onLanguage(e.target.value)}
          disabled={languageLocked}
          className="rounded-lg border border-surface-700 bg-surface-900 px-2 py-1.5 text-surface-200"
          data-testid="interview-language"
        >
          <option value="en">English</option>
          <option value="hi">हिन्दी (Hindi)</option>
          <option value="te">తెలుగు (Telugu)</option>
        </select>
        {languageLocked && <span>This round is already running, so it continues in the language it started in.</span>}
      </label>
    </div>
  )
}
