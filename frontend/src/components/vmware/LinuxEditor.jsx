/** vi and nano of the browser-side Linux guest: the shared editor, saving into the guest's file system. */
import LazyTerminalEditor from '../editor/LazyTerminalEditor'

export default function LinuxEditor({ editor, shell, onClose, className = 'absolute left-0 right-0 top-[42px] bottom-0 z-20' }) {
  const write = async (content, { path } = {}) => {
    if (!path && !editor.path) return { ok: false, message: 'E32: No file name' }
    if (!path && !editor.writable) return { ok: false, message: `E212: Can't open file for writing: ${editor.path}` }
    shell.saveFile(path || editor.path, content)
    return { ok: true }
  }
  return (
    <div className={className}>
      <LazyTerminalEditor key={editor.id} session={editor} write={write} finish={async () => ({ done: '' })} onClose={onClose} />
    </div>
  )
}
