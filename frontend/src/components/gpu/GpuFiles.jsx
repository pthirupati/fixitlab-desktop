import LabWorkspaceEditor from '../ide/LabWorkspaceEditor'

/** Editor for the node's configuration files (unit files, env files, manifests, daemon.json, model configs ...).
 *  Saving writes the file into the modelled node; commands read it from there (systemd units still need daemon-reload). */
export default function GpuFiles({ files, onSave, busy, draftKey, terminal }) {
  return (
    <LabWorkspaceEditor
      testPrefix="gpu"
      rootLabel="Node files"
      draftKey={draftKey}
      version={files}
      paths={Object.keys(files || {})}
      load={async (path) => ({ ok: true, text: files?.[path]?.content ?? '' })}
      save={onSave}
      busy={busy}
      terminal={terminal}
    />
  )
}
