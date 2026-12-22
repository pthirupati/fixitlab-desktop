import React from 'react'
import { createRoot } from 'react-dom/client'
import { Toaster } from 'react-hot-toast'
import '../src/styles/index.css'
import WiresharkSimulator from '../src/components/wireshark/WiresharkSimulator'

const q = new URLSearchParams(window.location.search)
const slug = q.get('scenario') || 'ws-tcp-retrans'
const sid = q.get('sid') || 'harness-ws'
createRoot(document.getElementById('root')).render(
  <div style={{ height: '100vh', display: 'flex', flexDirection: 'column' }}>
    <Toaster />
    <WiresharkSimulator sessionId={sid} scenario={{ slug, title: slug }} embedded={false} />
  </div>,
)
