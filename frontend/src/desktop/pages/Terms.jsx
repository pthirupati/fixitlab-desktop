import InfoPage, { Card, Email } from './InfoPage'
import { GENERAL_EMAIL } from '../support'

export default function Terms() {
  return (
    <InfoPage title="Terms of use" subtitle="The conditions for using FixItLab Desktop.">
      <Card title="Using the app">
        <p>You may use FixItLab Desktop on your own computer for learning and practice. There is no account and no fee.</p>
        <p>
          The app, its lab scenarios and its other content are proprietary. Do not copy, modify, redistribute or sell
          them without written permission. Third-party components are covered by their own licences.
        </p>
      </Card>
      <Card title="Labs run on your computer">
        <p>
          Modelled consoles and terminals do not affect real systems. Code you run in coding labs, and container labs
          when you use Docker, do execute on your computer. Only run code you understand, and do not paste in code from
          people you do not trust.
        </p>
        <p>Use what you learn only on systems you own or are allowed to work on.</p>
      </Card>
      <Card title="No warranty">
        <p>
          The app is provided as is, without warranty of any kind. The modelled systems differ from real products, and scores,
          certificates and interview feedback are practice aids, not professional qualifications. To the extent the law
          allows, we are not liable for loss or damage arising from use of the app.
        </p>
        <p>Product names such as AWS, Azure and VMware belong to their owners. FixItLab is not affiliated with them.</p>
      </Card>
      <Card title="Questions">
        <p><Email address={GENERAL_EMAIL} subject="FixItLab Desktop terms" /></p>
      </Card>
    </InfoPage>
  )
}
