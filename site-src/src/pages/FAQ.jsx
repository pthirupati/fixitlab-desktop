import { useState } from 'react'
import { HelpCircle, ChevronDown, Search, X, Rocket, Download, Terminal, Brain, Award, UserCircle } from 'lucide-react'
import Page from '../components/Chrome'
import Panel from '../components/Panel'
import Shell from '../components/Shell'
import { Link, num, useData, PRIVACY_EMAIL, SUPPORT_EMAIL } from '../lib'

const META = {
  'Getting Started': { icon: Rocket, color: 'text-accent-cyan', bg: 'bg-accent-cyan/10', border: 'border-accent-cyan/20' },
  'Download & Install': { icon: Download, color: 'text-accent-green', bg: 'bg-accent-green/10', border: 'border-accent-green/20' },
  'Labs & Scenarios': { icon: Terminal, color: 'text-accent-purple', bg: 'bg-accent-purple/10', border: 'border-accent-purple/20' },
  'AI Interview Studio': { icon: Brain, color: 'text-accent-blue', bg: 'bg-accent-blue/10', border: 'border-accent-blue/20' },
  'Certificates': { icon: Award, color: 'text-accent-amber', bg: 'bg-accent-amber/10', border: 'border-accent-amber/20' },
  'Privacy, Data & Support': { icon: UserCircle, color: 'text-accent-pink', bg: 'bg-accent-pink/10', border: 'border-accent-pink/20' },
}

const mail = (address) => <a className="text-accent-cyan hover:underline break-all" href={`mailto:${address}`}>{address}</a>
const to = (href, label) => <Link to={href} className="text-accent-cyan hover:underline">{label}</Link>

/** [question, answer, extra search words for answers that are not plain strings] */
const faq = (stats) => ({
  'Getting Started': [
    ['What is FixItLab?', 'A desktop application for practising technology skills: troubleshooting scenarios, tutorials, guided projects and mock interviews, all running on your own computer.'],
    ['Is it free? Do I need an account?', 'It is free, with everything unlocked. There is no account, sign-up or login.'],
    ['What technologies are available?', stats ? `In version ${stats.app_version}: ${num(stats.scenarios)} labs across ${num(stats.technologies)} technologies. ${stats.practice ? `${num(stats.scored)} are auto-scored and ${num(stats.practice)} are practice labs that run but are not scored.` : 'Every lab is auto-scored.'} There are also ${num(stats.tutorials)} tutorials.` : 'Linux, Kubernetes, Docker, cloud, networking, databases, security and many more.'],
    ['Do I need an internet connection?', 'To download the app, updates and the interview voices. Once those are installed it works offline; scenarios and tutorials ship inside the app.'],
  ],
  'Download & Install': [
    ['Which systems are supported?', 'macOS 13 or newer (Apple Silicon and Intel), Windows 10 and 11 (64-bit), and 64-bit Linux (AppImage). 4 GB RAM minimum, 8 GB recommended.'],
    ['Do all labs run on every system?', 'Yes. Your code always runs inside a sandbox. macOS has one built in, and Linux uses bubblewrap if you have it (package name "bubblewrap"). On Windows, and on Linux without bubblewrap, JavaScript, HTML, Python and shell code run in a bundled WebAssembly sandbox. It is slower, above all for shell scripts; Python and JavaScript there cannot start threads or other processes, only part of the Node.js API is available, Python has no hashlib.scrypt, and code has no network access.', 'windows linux bubblewrap sandbox webassembly python javascript shell slow'],
    ['Why does my system warn me on first launch?', <>The installers are not code-signed. See {to('/download#install', 'first launch help')}.</>, 'signed gatekeeper smartscreen damaged install'],
    ['How do updates work?', 'The app downloads the new version and checks it against the signed update list. On macOS and Linux (AppImage) it then replaces itself and restarts, and puts the previous version back if the new one does not start; a copy run from the disk image, or from a folder it cannot write to, opens the installer instead. On Windows, a copy set up by the installer runs the new installer silently and opens again; otherwise the installer opens for you to finish. Your progress is kept.', 'upgrade new version signed restart'],
  ],
  'Labs & Scenarios': [
    ['Are these real servers?', 'No. Labs run in a built-in simulator on your computer. If Docker is installed and running, labs that support it can use real containers. The cloud, virtualisation and datacenter consoles are simulations and do not reproduce every feature of the real products.'],
    ['Do I need Docker or a cloud account?', 'No.'],
    ['Are there hints and solutions?', 'Yes, inside the app. This website lists scenarios without their answers.'],
    ['How do the Jira tickets work?', 'Scenarios can open with a ticket inside the app. Comment on it, mention a team such as @network team, and simulated replies arrive. Nothing is sent to Atlassian.'],
    ['A lab will not start. What should I do?', <>Reset or reload the lab and make sure you are on the {to('/download', 'latest version')}. If it still fails, {to('/contact', 'report it')} with the scenario name and the exact error.</>, 'error broken provisioning reset reload'],
  ],
  'AI Interview Studio': [
    ['What is AI Interview Studio?', 'Multi-round interview practice in the app: Technical, Techno-Manager, HR, Deep Dive and Leadership rounds with feedback. It is spoken: you listen to the interviewer and answer out loud.'],
    ['Which languages can I use?', 'English, Hindi and Telugu. The interviewer\u2019s voice is computer-generated.', 'hindi telugu english voice language'],
    ['What do I need to download for the voices?', 'Voices and speech models are downloaded once and then work offline: English about 91 MB, Hindi about 537 MB, Telugu about 265 MB, about 892 MB for all three. Without the download, English uses your computer\u2019s system voice; Hindi and Telugu need it. The models have their own licences, shown before you download.', 'size download voice pack'],
    ['Does it need the internet or a paid AI service?', 'No. The built-in interview engine works offline. Setup can optionally install Ollama and a model for more natural wording; the model runs on your computer.'],
    ['Do I need a camera and microphone?', 'You need a microphone to answer. The camera is optional. Both are off every time you join until you turn them on, and your system asks for permission first. Video is not recorded, and nothing is sent to us.'],
  ],
  'Certificates': [
    ['What are the certificates worth?', 'They are practice records kept on your computer. They are not accredited qualifications, and nobody else can verify them online.'],
    ['Are the certification tracks official exams?', 'No. They are study tracks and are not affiliated with or endorsed by any vendor.'],
  ],
  'Privacy, Data & Support': [
    ['Where is my data stored?', 'In your user folder: ~/Library/Application Support/FixItLab (macOS), %APPDATA%\\FixItLab (Windows), ~/.config/FixItLab (Linux). Deleting it resets the app.'],
    ['Does it collect analytics?', <>No usage analytics. The app can report its version number and operating system, only if you say yes. This website sets no cookies, runs no analytics and does not count downloads. See the {to('/privacy', 'privacy page')}. Privacy questions: {mail(PRIVACY_EMAIL)}.</>, 'telemetry tracking privacy'],
    ['How do I get technical support?', <>Email {mail(SUPPORT_EMAIL)} or use the {to('/contact', 'support page')}.</>, `email support help ${SUPPORT_EMAIL}`],
  ],
})

function Item({ question, answer }) {
  const [open, setOpen] = useState(false)
  return (
    <Panel padding="p-0" className={`overflow-hidden transition-all duration-200 ${open ? 'border-accent-cyan/30' : ''}`}>
      <button type="button" onClick={() => setOpen(!open)} aria-expanded={open} className="w-full flex items-center justify-between p-5 text-left gap-4 hover:bg-surface-800/30 transition-colors group">
        <span className="font-medium text-white group-hover:text-accent-cyan transition-colors leading-snug">{question}</span>
        <span className={`shrink-0 w-7 h-7 rounded-lg flex items-center justify-center transition-all duration-200 ${open ? 'bg-accent-cyan/20 text-accent-cyan rotate-180' : 'bg-surface-700/60 text-surface-400'}`}>
          <ChevronDown size={16} />
        </span>
      </button>
      <div className={`overflow-hidden transition-all duration-300 ${open ? 'max-h-[600px] opacity-100' : 'max-h-0 opacity-0 invisible'}`}>
        <div className="px-5 pb-5 text-sm text-surface-300 border-t border-surface-700/40 leading-relaxed [overflow-wrap:anywhere]">
          <div className="pt-4">{answer}</div>
        </div>
      </div>
    </Panel>
  )
}

export default function FAQ() {
  const stats = useData('stats')
  const [search, setSearch] = useState('')
  const q = search.trim().toLowerCase()
  const filtered = Object.entries(faq(stats))
    .map(([category, items]) => [category, items.filter(([question, a, words]) => !q || `${question} ${typeof a === 'string' ? a : words}`.toLowerCase().includes(q))])
    .filter(([, items]) => items.length)
  const total = filtered.reduce((n, [, items]) => n + items.length, 0)

  return (
    <Page magnetic={false}>
      <Shell narrow eyebrow="Help center" subtitle="Find answers to common questions about FixItLab"
        title={<>Frequently Asked <span className="text-transparent bg-clip-text bg-gradient-to-r from-accent-cyan to-accent-blue">Questions</span></>}>
        <div className="relative max-w-xl mx-auto mb-12 -mt-4">
          <Search size={18} className="absolute left-4 top-[14px] text-surface-400 pointer-events-none" />
          <input type="text" placeholder="Search questions..." aria-label="Search questions" value={search} onChange={(e) => setSearch(e.target.value)} className="input-field pl-11 pr-12 py-3 w-full text-base" />
          {search && (
            <button type="button" onClick={() => setSearch('')} aria-label="Clear search" className="absolute right-2 top-[2px] min-h-[44px] min-w-[44px] flex items-center justify-center text-surface-400">
              <X size={14} />
            </button>
          )}
          {search && <p role="status" className="text-sm text-surface-500 mt-3 text-center">{total ? `${total} result${total === 1 ? '' : 's'} for "${search}"` : 'No results found'}</p>}
        </div>

        {!filtered.length ? (
          <Panel padding="p-12" className="text-center">
            <HelpCircle size={40} className="text-surface-500 mx-auto mb-3" />
            <p className="text-surface-400">No questions match your search. Try different keywords.</p>
            <button type="button" onClick={() => setSearch('')} className="btn-secondary mt-4 text-sm">Clear search</button>
          </Panel>
        ) : (
          <div className="space-y-10 animate-slide-up">
            {filtered.map(([category, items]) => {
              const { icon: Icon, color, bg, border } = META[category]
              return (
                <div key={category}>
                  <div className={`inline-flex items-center gap-2.5 px-4 py-2 rounded-xl ${bg} border ${border} mb-4`}>
                    <Icon size={16} className={color} />
                    <h2 className={`text-sm font-bold ${color}`}>{category}</h2>
                    <span className={`ml-1 px-1.5 py-0.5 text-xs rounded-md bg-surface-900/60 ${color} font-medium`}>{items.length}</span>
                  </div>
                  <div className="space-y-2">
                    {items.map(([question, answer]) => <Item key={question} question={question} answer={answer} />)}
                  </div>
                </div>
              )
            })}
          </div>
        )}

        <Panel hero padding="p-8" className="mt-14 text-center">
          <HelpCircle size={28} className="text-accent-cyan mx-auto mb-3" />
          <h3 className="text-xl font-bold text-white mb-2">Still have questions?</h3>
          <p className="text-surface-400 mb-5 text-sm break-all">Email technical support at {SUPPORT_EMAIL}</p>
          <a href={`mailto:${SUPPORT_EMAIL}`} className="btn-primary inline-flex items-center gap-2 no-underline">Contact Support</a>
        </Panel>
      </Shell>
    </Page>
  )
}
