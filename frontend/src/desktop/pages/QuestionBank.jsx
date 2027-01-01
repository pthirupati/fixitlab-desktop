import { useCallback, useEffect, useState } from 'react'
import { PageHeader } from '../../components/design'
import { usePageTitle } from '../../hooks/usePageTitle'
import { desktopApi, errMsg } from '../api'
import QuestionEditor from './QuestionEditor'
import QuestionPractice from './QuestionPractice'

const MAX_FILE = 2 * 1024 * 1024
const slug = (title) => title.toLowerCase().replace(/[^a-z0-9]+/g, '-').replace(/^-+|-+$/g, '').slice(0, 60)
const emptyPack = (title) => ({
  format: 'fixitlab-question-pack', version: 1, id: slug(title) || 'my-questions', title, description: '', author: '',
  certification: '', choice_questions: [], case_questions: [], interview_questions: [],
})

function download(pack) {
  const data = { ...pack }
  delete data.read_only
  const url = URL.createObjectURL(new Blob([JSON.stringify(data, null, 2)], { type: 'application/json' }))
  const link = document.createElement('a')
  link.href = url
  link.download = `${pack.id}.fixitlab-questions.json`
  link.click()
  URL.revokeObjectURL(url)
}

const count = (p) => `${p.choice_questions} multiple choice, ${p.case_questions} typed answer, ${p.interview_questions} interview`

/** Question banks: practise from them, write your own, and share them as files. Everything stays on this computer. */
export default function QuestionBank() {
  usePageTitle('Question banks')
  const [packs, setPacks] = useState(null)
  const [open, setOpen] = useState(null) // { mode: 'practice' | 'edit', pack }
  const [title, setTitle] = useState('')
  const [message, setMessage] = useState('')

  const load = useCallback(() => desktopApi.questionPacks()
    .then((d) => setPacks(d.packs))
    .catch((e) => setMessage(errMsg(e))), [])
  useEffect(() => { load() }, [load])

  const run = async (action) => {
    setMessage('')
    try {
      await action()
    } catch (e) {
      setMessage(errMsg(e))
    }
  }

  const show = (id, mode) => run(async () => setOpen({ mode, pack: await desktopApi.questionPack(id) }))

  const create = (e) => {
    e.preventDefault()
    run(async () => {
      const pack = await desktopApi.saveQuestionPack({ pack: emptyPack(title.trim()) })
      setTitle('')
      await load()
      setOpen({ mode: 'edit', pack })
    })
  }

  const copy = (id) => run(async () => {
    const source = await desktopApi.questionPack(id)
    const taken = new Set(packs.map((p) => p.id))
    const base = `my-${source.id.replace(/^builtin-/, '')}`.slice(0, 55)
    let next = base
    for (let n = 2; taken.has(next); n += 1) next = `${base}-${n}`
    const pack = await desktopApi.saveQuestionPack({ pack: { ...source, id: next, title: `${source.title} (my copy)`.slice(0, 120) } })
    await load()
    setOpen({ mode: 'edit', pack })
  })

  const importFile = (e) => {
    const file = e.target.files?.[0]
    e.target.value = ''
    if (!file) return
    run(async () => {
      if (file.size > MAX_FILE) throw new Error('The file is larger than 2 MB')
      const text = await file.text()
      let saved
      try {
        saved = await desktopApi.saveQuestionPack({ text })
      } catch (err) {
        if (!/already installed/.test(errMsg(err)) || !window.confirm(`${errMsg(err)}. Replace it with this file?`)) throw err
        saved = await desktopApi.saveQuestionPack({ text, replace: true })
      }
      await load()
      setMessage(`Imported "${saved.title}".`)
    })
  }

  const remove = (p) => {
    if (!window.confirm(`Delete "${p.title}" and its results? Export it first if you want to keep it.`)) return
    run(async () => {
      await desktopApi.deleteQuestionPack(p.id)
      await load()
    })
  }

  const back = () => { setOpen(null); load() }
  if (open?.mode === 'practice') return <QuestionPractice pack={open.pack} onBack={back} />
  if (open?.mode === 'edit') {
    return <QuestionEditor pack={open.pack} onBack={back} onSaved={(pack) => setOpen({ mode: 'edit', pack })} />
  }

  return (
    <div className="max-w-4xl mx-auto space-y-6">
      <PageHeader title="Question banks"
        subtitle="Practise, write your own questions, and share them as files. A question file is data only: nothing in it is run." />
      <div className="flex flex-wrap gap-3 items-end">
        <form onSubmit={create} className="flex gap-2">
          <input aria-label="Name of the new bank" className="input-field !py-2" maxLength={120} placeholder="My questions"
            value={title} onChange={(e) => setTitle(e.target.value)} />
          <button type="submit" className="btn-primary text-sm" disabled={!title.trim()}>New bank</button>
        </form>
        <label className="btn-secondary text-sm cursor-pointer">
          Import a file
          <input type="file" accept=".json,application/json" className="sr-only" onChange={importFile} />
        </label>
      </div>
      <p role="status" className="text-sm text-surface-300 m-0">{message}</p>
      {packs === null ? <p className="text-surface-400">Loading…</p> : (
        <ul className="space-y-3 list-none p-0">
          {packs.map((p) => (
            <li key={p.id} className="glass-card rounded-2xl p-4 flex flex-wrap items-center gap-3 justify-between">
              <div className="min-w-0">
                <h2 className="font-semibold text-white text-base m-0">{p.title}</h2>
                <p className="text-xs text-surface-400 m-0">{count(p)}{p.author ? ` · by ${p.author}` : ''}</p>
              </div>
              <div className="flex flex-wrap gap-2">
                {p.choice_questions + p.case_questions > 0 && (
                  <button type="button" className="btn-primary text-sm" onClick={() => show(p.id, 'practice')}>Practise</button>
                )}
                {p.read_only
                  ? <button type="button" className="btn-secondary text-sm" onClick={() => copy(p.id)}>Copy to edit</button>
                  : <button type="button" className="btn-secondary text-sm" onClick={() => show(p.id, 'edit')}>Edit</button>}
                <button type="button" className="btn-secondary text-sm"
                  onClick={() => run(async () => download(await desktopApi.questionPack(p.id)))}>Export</button>
                {!p.read_only && <button type="button" className="btn-secondary text-sm text-red-300" onClick={() => remove(p)}>Delete</button>}
              </div>
            </li>
          ))}
        </ul>
      )}
    </div>
  )
}
