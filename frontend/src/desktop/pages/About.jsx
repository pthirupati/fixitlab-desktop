import { Link } from 'react-router-dom'
import InfoPage, { Card, Email } from './InfoPage'
import { useAppVersion } from '../useAppVersion'
import { GENERAL_EMAIL } from '../support'

function Document({ title, text }) {
  return (
    <details>
      <summary className="cursor-pointer text-white">{title}</summary>
      {/* Focusable so the text can be scrolled with the keyboard. */}
      {/* eslint-disable-next-line jsx-a11y/no-noninteractive-tabindex */}
      <pre tabIndex={0} className="mt-2 max-h-80 overflow-auto whitespace-pre-wrap rounded-lg bg-black/30 border border-white/10 p-3 text-xs font-mono text-surface-300">{text}</pre>
    </details>
  )
}

export default function About() {
  const version = useAppVersion()
  return (
    <InfoPage title="About" subtitle="Learn by breaking things and fixing them.">
      <Card title="Our mission">
        <p>
          Real skill in Linux, cloud and DevOps comes from troubleshooting, not from watching videos. FixItLab gives you
          broken environments and incident tickets to work through, so you practise the job itself.
        </p>
      </Card>
      <Card title="What is in the desktop app">
        <ul>
          <li>Hands-on troubleshooting labs, simulated or in Docker containers on your computer</li>
          <li>Tutorials, projects, certification tracks and guided journeys</li>
          <li>Mock interviews with a built-in engine or an optional local AI model</li>
          <li>No account and no sign-in; labs and progress work offline</li>
        </ul>
      </Card>
      <Card title="Founder">
        <p className="text-white font-semibold">Thirupathi P.</p>
        <p className="text-surface-400">Founder &amp; Lead Engineer</p>
        <p>
          Full-stack engineer passionate about hands-on tech education. Built FixItLab to make real-world technology
          skills accessible to everyone.
        </p>
      </Card>
      <Card title="Built with">
        <ul>
          <li>Electron for the application window</li>
          <li>React, Vite and Tailwind CSS for the interface; xterm.js for terminals; CodeMirror for editors; Three.js for the 3D datacenter</li>
          <li>Python, Django and Django REST Framework for the local engine, with a SQLite database</li>
          <li>Docker for container labs and Ollama for the optional local AI model, when you have them</li>
        </ul>
      </Card>
      <Card title="Copyright and licences">
        <p>Copyright © 2026 FixItLab. All rights reserved.</p>
        <Document title="FixItLab licence" text={__FIXITLAB_LICENSE__} />
        <Document title="Third-party notices" text={__FIXITLAB_NOTICES__} />
      </Card>
      <Card title="This installation">
        <p>Version <span data-testid="about-version">{version || 'loading…'}</span></p>
        <p>General enquiries: <Email address={GENERAL_EMAIL} /></p>
        <p>Something not working? Go to <Link to="/support">Support</Link>.</p>
      </Card>
    </InfoPage>
  )
}
