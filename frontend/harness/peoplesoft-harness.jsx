import React from 'react'
import { createRoot } from 'react-dom/client'
import { Toaster } from 'react-hot-toast'
import '../src/styles/index.css'
import PeopleSoftSimulator from '../src/components/peoplesoft/PeopleSoftSimulator'

const q = new URLSearchParams(window.location.search)
const slug = q.get('scenario') || 'psft-batch-queued-server-down'
const sid = q.get('sid') || 'harness-ps'
createRoot(document.getElementById('root')).render(
  <div style={{ height: '100vh', display: 'flex', flexDirection: 'column' }}>
    <Toaster />
    <PeopleSoftSimulator sessionId={sid} scenario={{ slug, title: slug }} embedded={false} />
  </div>,
)
