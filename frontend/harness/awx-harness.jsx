import React from 'react'
import { createRoot } from 'react-dom/client'
import { Toaster } from 'react-hot-toast'
import '../src/styles/index.css'
import AwxSimulator from '../src/components/awx/AwxSimulator'

const q = new URLSearchParams(window.location.search)
const slug = q.get('scenario') || 'ans-project-sync-scm'
const sid = q.get('sid') || 'harness-awx'
createRoot(document.getElementById('root')).render(
  <div style={{ height: '100vh', display: 'flex', flexDirection: 'column' }}>
    <Toaster />
    <AwxSimulator sessionId={sid} scenario={{ slug, title: slug }} embedded={false} />
  </div>,
)
