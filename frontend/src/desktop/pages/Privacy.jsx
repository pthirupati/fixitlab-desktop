import { Link } from 'react-router-dom'
import InfoPage, { Card, Email } from './InfoPage'
import { PRIVACY_EMAIL } from '../support'

export default function Privacy() {
  return (
    <InfoPage title="Privacy" subtitle="What is stored, and what uses the network.">
      <Card title="Stored on this computer">
        <p>
          Your progress, notes, bookmarks, preferences, lab command history, interview transcripts and logs are kept in
          the app&apos;s data folder on this computer. We do not receive them. The app has no accounts, no usage analytics and
          no advertising.
        </p>
      </Card>
      <Card title="When the app uses the network">
        <ul>
          <li>Update checks: it downloads the update list from the FixItLab download site when it starts, every 30 minutes
            while open, when the network comes back, and when you press Check for updates.</li>
          <li>Connection status: it opens a connection to a public DNS server (1.1.1.1 or 8.8.8.8) without sending data,
            and requests the first byte of the update list from the download site. This happens when it starts, about
            every 10 minutes while its window is visible, and when the network comes back.</li>
          <li>Updates and content packs you choose to install are downloaded from GitHub.</li>
          <li>If you choose to download interview voices, they come from Hugging Face.</li>
          <li>Local AI is offered at first setup and can be skipped. It downloads Ollama's server from GitHub (unless Ollama is already installed) and a model from Ollama's registry, with no account. The model then runs on this computer.</li>
          <li>If you use Docker labs, Docker may download container images.</li>
          <li>Only if you turn on version sharing: it sends the app version and operating system (details below).</li>
        </ul>
        <p>Those services see your IP address, as any website you visit does.</p>
      </Card>
      <Card title="Version sharing (off unless you say yes)">
        <p>
          If you agree, the app sends two things to the FixItLab website: its version number and your operating system
          (macOS, Windows or Linux). The first report after an update also has the version you reported before. No
          machine, user or install id, no name and nothing about what you do. It sends once a month for each version you
          run, and tries at most once a day. The website keeps only the totals. Change it
          any time in <Link to="/desktop">Settings</Link>.
        </p>
      </Card>
      <Card title="Microphone and camera">
        <p>
          Off until you turn them on when joining a mock interview. Speech is recognised and spoken on this computer.
        </p>
      </Card>
      <Card title="Your control">
        <p>
          Export a copy of your progress in <Link to="/desktop">Settings</Link>. To delete everything, remove the data
          folder shown there; uninstalling alone may keep it.
        </p>
        <p>
          If you email us, we receive what you send, including any diagnostic info you paste. Privacy questions and
          deletion requests: <Email address={PRIVACY_EMAIL} subject="FixItLab Desktop privacy request" />.
        </p>
      </Card>
    </InfoPage>
  )
}
