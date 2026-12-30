import { Link } from 'react-router-dom'
import InfoPage, { Card } from './InfoPage'

const QUESTIONS = [
  ['Do I need an account or a subscription?',
    'No. There is no sign-up, sign-in or payment. All content in the app is open to you.'],
  ['Does it work without internet?',
    'Yes, for labs, tutorials, progress and the built-in interview engine. Internet is needed to check for and download updates, to install a local AI model, and to fetch Docker images the first time you use container labs.'],
  ['Do I need Docker?',
    'No. Without Docker, labs use the built-in simulator. With Docker running you can choose real containers in Settings.'],
  ['Are the cloud consoles real AWS, Azure or GCP?',
    'No. They are simulations. They do not connect to any cloud account and cannot cost you money.'],
  ['Where is my progress stored?',
    'In a data folder on this computer. Settings shows the exact location.'],
  ['How do I move my progress to another computer?',
    'In Settings, use Export backup, then Restore from backup on the other computer. The backup covers solved labs and scores, lab history, projects, tickets, workspace folders, tutorials, learning paths, your interview setup, transcripts and reports, certificates, achievements, bookmarks, notes and preferences. It does not include resume files or recorded video, and very large workspaces are only partly included.'],
  ['A lab will not load. What should I do?',
    'Use Try again or Reset saved state on the error screen, then restart the app. If it still fails, send us diagnostic info from the Support page.'],
  ['How do I update the app?',
    'Open Settings & Updates and choose Check for updates. Your progress is kept.'],
]

export default function Faq() {
  return (
    <InfoPage title="FAQ" subtitle="Common questions about the desktop app.">
      {QUESTIONS.map(([q, a]) => <Card key={q} title={q}><p>{a}</p></Card>)}
      <Card><p>Not answered here? Go to <Link to="/support">Support</Link>.</p></Card>
    </InfoPage>
  )
}
