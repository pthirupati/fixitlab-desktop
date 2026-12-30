import { useRef, useState } from 'react'
import { FileText, RefreshCw, Trash2 } from 'lucide-react'
import toast from 'react-hot-toast'
import { interviewsApi } from '../../api/interviews'
import { useConfirm } from '../../hooks/useConfirm'

export const RESUME_TYPES = /\.(pdf|docx|txt)$/i
export const RESUME_ACCEPT = '.pdf,.docx,.txt'
export const RESUME_MAX_BYTES = 5 * 1024 * 1024

/** Why a chosen file cannot be used as a resume, or null. */
export function resumeFileError(file) {
  if (!RESUME_TYPES.test(file.name)) return 'Choose a PDF, DOCX or TXT file.'
  if (file.size > RESUME_MAX_BYTES) return 'The file is larger than 5 MB.'
  if (!file.size) return 'The file is empty.'
  return null
}

/** The resume on file, with Replace and Remove. onReplaced gets the saved profile. */
export default function StoredResume({ profile, onReplaced, onRemoved }) {
  const { confirm, ConfirmPortal } = useConfirm()
  const [busy, setBusy] = useState('')
  const picker = useRef(null)

  const replace = async (file) => {
    if (!file) return
    const problem = resumeFileError(file)
    if (problem) { toast.error(problem); return }
    if (!await confirm({ message: `Replace your stored resume with ${file.name}? The current file and everything read from it are overwritten.`, confirmLabel: 'Replace resume' })) return
    setBusy('replace')
    try {
      onReplaced?.(await interviewsApi.updateProfile({}, file))
      toast.success('Resume replaced')
    } catch (err) {
      toast.error(err?.response?.data?.error || 'Could not replace the resume')
    } finally {
      setBusy('')
    }
  }

  const remove = async () => {
    if (!await confirm({ message: 'Remove your resume? The stored file and everything read from it are deleted. Past interview reports are kept.', danger: true, confirmLabel: 'Remove resume' })) return
    setBusy('remove')
    try {
      await interviewsApi.deleteResume()
      onRemoved?.()
      toast.success('Resume removed')
    } catch {
      toast.error('Could not remove the resume')
    } finally {
      setBusy('')
    }
  }

  return (
    <div className="flex flex-wrap items-center justify-between gap-3 p-3 rounded-lg bg-surface-800/50 border border-surface-700/40">
      <div className="flex items-center gap-2 min-w-0">
        <FileText size={16} className="text-indigo-300 shrink-0" />
        <div className="min-w-0">
          <p className="text-sm text-white">Resume on file</p>
          <p className="text-xs text-surface-500 truncate">{profile?.resume_name || 'Used to personalize questions'}</p>
        </div>
      </div>
      <div className="flex gap-2 shrink-0">
        <input
          ref={picker}
          type="file"
          accept={RESUME_ACCEPT}
          aria-label="Replacement resume file"
          className="hidden"
          onChange={(e) => { const file = e.target.files?.[0]; e.target.value = ''; replace(file) }}
        />
        <button type="button" disabled={!!busy} onClick={() => picker.current?.click()} className="btn-secondary text-xs px-3 py-1.5 inline-flex items-center gap-1 disabled:opacity-50">
          <RefreshCw size={12} /> {busy === 'replace' ? 'Replacing…' : 'Replace'}
        </button>
        <button type="button" disabled={!!busy} onClick={remove} className="btn-secondary text-xs px-3 py-1.5 inline-flex items-center gap-1 text-accent-red border-accent-red/30 disabled:opacity-50">
          <Trash2 size={12} /> {busy === 'remove' ? 'Removing…' : 'Remove resume'}
        </button>
      </div>
      <ConfirmPortal />
    </div>
  )
}
