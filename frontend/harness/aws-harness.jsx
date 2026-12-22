import React from 'react'
import { createRoot } from 'react-dom/client'
import { Toaster } from 'react-hot-toast'
import '../src/styles/index.css'
import AwsLabOverlay from '../src/components/aws/AwsLabOverlay'

const q = new URLSearchParams(window.location.search)
const slug = q.get('scenario') || 'aws-nacl-blocks-https'
const sid = q.get('sid') || 'harness-aws'
createRoot(document.getElementById('root')).render(
  <>
    <div style={{ height: '100vh', display: 'flex', flexDirection: 'column' }}>
      <Toaster />
      <AwsLabOverlay embedded={false} sessionId={sid} scenario={{ slug, title: slug }} onExit={() => {}} onCheck={() => {}} />
    </div>
  </>,
)
