import { useState } from 'react'
import { Mail, Wrench, Mic, ShieldCheck, Send, Github, ArrowRight, Info, Bug, Lightbulb, MessageSquare, LifeBuoy } from 'lucide-react'
import Page from '../components/Chrome'
import Panel from '../components/Panel'
import Shell from '../components/Shell'
import { Link, PRIMARY_EMAIL, PRIVACY_EMAIL, SUPPORT_EMAIL } from '../lib'

const ISSUES = 'https://github.com/pthirupati/fixitlab-desktop/issues'
const SUBJECTS = [
  { label: 'Technical problem', value: 'Technical problem', to: SUPPORT_EMAIL },
  { label: 'Interview Studio', value: 'Interview Studio support', to: SUPPORT_EMAIL },
  { label: 'General question', value: 'General question', to: PRIMARY_EMAIL },
  { label: 'Suggest a scenario', value: 'Scenario suggestion', to: PRIMARY_EMAIL },
  { label: 'Privacy', value: 'Privacy request', to: PRIVACY_EMAIL },
]
const ENVIRONMENT = 'Operating system and version:\nFixItLab version:\n'
/** Each action has a template for email and for the public issue tracker. */
const ACTIONS = [
  { id: 'bug', icon: Bug, title: 'Report a bug', desc: 'Something fails, freezes or grades wrongly.', subject: 'Bug: ', body: `${ENVIRONMENT}Technology and lab name:\nWhat you did:\nWhat you expected:\nWhat happened (exact error text):\n` },
  { id: 'feature', icon: Lightbulb, title: 'Request a feature', desc: 'A lab, topic or option you are missing.', subject: 'Feature request: ', body: 'What you want to do:\nHow you do it today:\nWhy it matters to you:\n' },
  { id: 'feedback', icon: MessageSquare, title: 'Send feedback', desc: 'What helped and what got in your way.', subject: 'Feedback: ', body: `${ENVIRONMENT}What worked well:\nWhat was confusing:\n` },
  { id: 'help', icon: LifeBuoy, title: 'Get help', desc: 'Cannot install, open or use something.', subject: 'Help: ', body: `${ENVIRONMENT}What you are trying to do:\nWhat happens instead:\n` },
]
const TROUBLE = [
  ['macOS says the app is damaged or cannot be opened', 'The installers are not code-signed. Control-click the app and choose Open, or use System Settings, Privacy & Security, Open Anyway. If it is still blocked, run xattr -cr /Applications/FixItLab.app in Terminal.'],
  ['Windows protected your PC', 'Click More info, then Run anyway. Compare the file with SHA256SUMS.txt on the release page if you want to verify it.'],
  ['Code labs are slow on Windows or Linux', 'On Windows, and on Linux without bubblewrap, code runs in a bundled WebAssembly sandbox, which is slower, above all for shell scripts: a check can take several seconds. On Linux, installing bubblewrap makes code labs faster. Ubuntu 23.10 and newer also need an AppArmor profile for bwrap; the steps are in the README of the GitHub repository.'],
  ['A program works elsewhere but not in a code lab', 'No sandbox gives your program access to the internet. In the WebAssembly sandbox (Windows, and Linux without bubblewrap), Python and JavaScript also cannot start threads or other processes, only part of the Node.js API is available, and Python has no hashlib.scrypt.'],
  ['A lab will not start or looks stuck', 'Reset or reload the lab and check that you are on the latest version. If it repeats, report it with the lab name and the exact error.'],
  ['The interviewer is silent or does not hear you', 'Download the voice for your language, allow microphone access when your system asks, and turn the microphone on after you join. It is off every time you join.'],
  ['An update did not apply', 'Download the installer from the download page and install it over the old version. Your progress is kept.'],
  ['I want to start again from nothing', 'Quit the app and delete its data folder: ~/Library/Application Support/FixItLab (macOS), %APPDATA%\\FixItLab (Windows) or ~/.config/FixItLab (Linux). This removes your progress.'],
]
const mailto = (to, subject, body) => `mailto:${to}?subject=${encodeURIComponent(subject)}&body=${encodeURIComponent(body)}`

const CARDS = [
  { icon: Wrench, label: 'Technical support', value: SUPPORT_EMAIL, color: 'text-accent-green', bg: 'bg-accent-green/10', border: 'border-accent-green/20' },
  { icon: Mail, label: 'General', value: PRIMARY_EMAIL, color: 'text-accent-cyan', bg: 'bg-accent-cyan/10', border: 'border-accent-cyan/20' },
  { icon: ShieldCheck, label: 'Privacy', value: PRIVACY_EMAIL, color: 'text-accent-amber', bg: 'bg-accent-amber/10', border: 'border-accent-amber/20' },
]

export default function Contact() {
  const [form, setForm] = useState({ subject: '', message: '' })
  const preset = SUBJECTS.find((s) => s.value === form.subject)
  const recipient = preset ? preset.to : SUPPORT_EMAIL

  // There is no server: the message opens in the visitor's own email app.
  const submit = (e) => {
    e.preventDefault()
    window.location.href = mailto(recipient, form.subject, form.message)
  }
  const field = (key) => ({
    id: `contact-${key}`,
    value: form[key],
    required: true,
    onChange: (e) => setForm({ ...form, [key]: e.target.value }),
  })

  return (
    <Page magnetic={false}>
      <Shell subtitle="Labs, interviews, installation — we're here to help."
        title={<>Get in <span className="text-transparent bg-clip-text bg-gradient-to-r from-accent-cyan to-accent-blue">Touch</span></>}>
        <Panel padding="p-4" className="mb-8 border border-accent-purple/20 flex flex-col sm:flex-row sm:items-center gap-3">
          <div className="w-9 h-9 rounded-lg bg-accent-purple/10 border border-accent-purple/20 flex items-center justify-center shrink-0">
            <Mic size={18} className="text-accent-purple" />
          </div>
          <div className="flex-1">
            <p className="text-sm font-medium text-white">AI Interview Studio</p>
            <p className="text-xs text-surface-500">Questions about AI interviews, voice or local models.</p>
          </div>
          <Link to="/faq" className="text-xs text-accent-purple inline-flex items-center gap-1 whitespace-nowrap">Read the FAQ <ArrowRight size={12} /></Link>
        </Panel>

        <div className="grid sm:grid-cols-2 lg:grid-cols-4 gap-4 mb-10">
          {ACTIONS.map(({ id, icon: Icon, title, desc, subject, body }) => (
            <section key={id} id={id} className="scroll-mt-24">
              <Panel padding="p-5" className="h-full flex flex-col">
                <Icon size={22} className="text-accent-cyan mb-3" />
                <h2 className="text-base font-bold text-white mb-1">{title}</h2>
                <p className="text-sm text-surface-400 flex-1">{desc}</p>
                <a className="btn-primary text-sm text-center no-underline mt-4" href={mailto(SUPPORT_EMAIL, subject, body)}>Email</a>
                <a className="btn-secondary text-sm text-center no-underline mt-2" rel="noopener noreferrer"
                  href={`${ISSUES}/new?title=${encodeURIComponent(subject)}&body=${encodeURIComponent(body)}`}>Open a public issue</a>
              </Panel>
            </section>
          ))}
        </div>

        <section id="troubleshooting" className="scroll-mt-24 mb-10">
          <h2 className="text-xl font-bold text-white mb-3">Troubleshooting</h2>
          <div className="space-y-2">
            {TROUBLE.map(([q, a]) => (
              <Panel key={q} padding="p-0">
                <details>
                  <summary className="cursor-pointer font-medium text-white p-4">{q}</summary>
                  <p className="text-sm text-surface-300 leading-relaxed px-4 pb-4 m-0 [overflow-wrap:anywhere]">{a}</p>
                </details>
              </Panel>
            ))}
          </div>
        </section>

        <div className="grid lg:grid-cols-5 gap-8 items-start pb-8">
          <div className="lg:col-span-3 animate-slide-up min-w-0">
            <Panel padding="p-7">
              <form onSubmit={submit} className="space-y-5">
                <div>
                  <h2 className="text-xl font-bold text-white mb-1">Send us a message</h2>
                  <p className="text-sm text-surface-400">This opens a ready-made email in your own email app. Nothing is sent from this website.</p>
                </div>
                <div>
                  <label htmlFor="contact-subject" className="block text-sm font-medium text-surface-300 mb-1.5">Subject</label>
                  <div className="flex flex-wrap gap-1.5 mb-2">
                    {SUBJECTS.map((s) => (
                      <button key={s.value} type="button" aria-pressed={form.subject === s.value} onClick={() => setForm({ ...form, subject: s.value })}
                        className={`text-[11px] px-2.5 py-1 rounded-lg border transition-colors ${form.subject === s.value ? 'border-accent-cyan/50 bg-accent-cyan/10 text-accent-cyan' : 'border-surface-700 text-surface-400 hover:text-surface-200'}`}>
                        {s.label}
                      </button>
                    ))}
                  </div>
                  <input type="text" className="input-field w-full" placeholder="Or type a custom subject" {...field('subject')} />
                </div>
                <div>
                  <label htmlFor="contact-message" className="block text-sm font-medium text-surface-300 mb-1.5">Message</label>
                  <textarea className="input-field w-full h-40 resize-none" placeholder="Your operating system, app version, scenario name, and the exact error text" {...field('message')} />
                </div>
                <p className="text-xs text-surface-500 break-all">Goes to {recipient}</p>
                <button type="submit" className="btn-primary w-full flex items-center justify-center gap-2 py-3 text-base">
                  <Send size={16} /> Open in email app
                </button>
              </form>
            </Panel>
          </div>

          <div className="lg:col-span-2 space-y-5 animate-slide-up min-w-0">
            <div>
              <h2 className="text-xl font-bold text-white mb-1">Contact info</h2>
              <p className="text-sm text-surface-400">Reach us directly via email.</p>
            </div>
            {CARDS.map(({ icon: Icon, label, value, color, bg, border }) => (
              <a key={label} href={`mailto:${value}`} className="block no-underline">
                <Panel padding="p-5" className="flex items-center gap-4 group hover:border-accent-cyan/25 transition-colors">
                  <div className={`w-11 h-11 rounded-xl ${bg} border ${border} flex items-center justify-center shrink-0`}><Icon size={20} className={color} /></div>
                  <div className="min-w-0">
                    <p className="text-xs text-surface-500 uppercase tracking-wide font-medium mb-0.5">{label}</p>
                    <p className={`text-sm font-medium ${color} break-all`}>{value}</p>
                  </div>
                </Panel>
              </a>
            ))}
            <Panel padding="p-5" className="flex items-start gap-4">
              <div className="w-11 h-11 rounded-xl bg-accent-blue/10 border border-accent-blue/20 flex items-center justify-center shrink-0"><Info size={20} className="text-accent-blue" /></div>
              <div>
                <p className="text-xs text-surface-500 uppercase tracking-wide font-medium mb-1">For a useful report</p>
                <p className="text-sm text-surface-200">Include your operating system, FixItLab version, the technology and scenario name, and what happened.</p>
              </div>
            </Panel>
            <Panel padding="p-5">
              <p className="text-xs text-surface-500 uppercase tracking-wide font-medium mb-3">Public issue tracker</p>
              <a href={ISSUES} rel="noopener noreferrer" className="flex items-center gap-2 text-sm text-surface-400 hover:text-accent-cyan"><Github size={16} /> Report or browse issues on GitHub</a>
              <p className="text-xs text-surface-500 mt-2">What you write there is public. Do not include passwords or personal information.</p>
            </Panel>
          </div>
        </div>
      </Shell>
    </Page>
  )
}
