import { useState } from 'react'
import { Mail, Wrench, Mic, ShieldCheck, Send, Github, ArrowRight, Info } from 'lucide-react'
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
    window.location.href = `mailto:${recipient}?subject=${encodeURIComponent(form.subject)}&body=${encodeURIComponent(form.message)}`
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
