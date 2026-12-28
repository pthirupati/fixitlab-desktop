import LabWorkspaceEditor from '../ide/LabWorkspaceEditor'

/** Editor for the project folder of a graded Docker lab (Dockerfile, compose file, .env, .dockerignore, sources).
 *  Saving writes the file into the lab's host folder; docker build and docker compose read it from there. */
export default function DockerFiles({ files, onSave, busy, draftKey, terminal }) {
  return (
    <LabWorkspaceEditor
      testPrefix="docker"
      rootLabel="/srv/app"
      draftKey={draftKey}
      version={files}
      paths={Object.keys(files || {}).sort()}
      load={async (path) => ({ ok: true, text: files?.[path]?.content ?? '' })}
      save={onSave}
      busy={busy}
      terminal={terminal}
    />
  )
}
