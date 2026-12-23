import { Link } from 'react-router-dom'
import InfoPage, { Card, Email } from './InfoPage'
import { useAppVersion } from '../useAppVersion'
import { GENERAL_EMAIL } from '../support'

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
      <Card title="This installation">
        <p>Version <span data-testid="about-version">{version || 'loading…'}</span></p>
        <p>General enquiries: <Email address={GENERAL_EMAIL} /></p>
        <p>Something not working? Go to <Link to="/support">Support</Link>.</p>
      </Card>
    </InfoPage>
  )
}
