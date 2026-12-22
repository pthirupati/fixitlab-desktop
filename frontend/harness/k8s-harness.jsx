import React from 'react'
import { createRoot } from 'react-dom/client'
import { Toaster } from 'react-hot-toast'
import '../src/styles/index.css'
import K8sConsole from '../src/components/k8s/K8sConsole'

const q = new URLSearchParams(window.location.search)
const slug = q.get('scenario') || 'k8s-crashloop-bad-command'
const sid = q.get('sid') || 'harness-k8s'
createRoot(document.getElementById('root')).render(
  <div style={{ height: '100vh', display: 'flex', flexDirection: 'column' }}>
    <Toaster />
    <K8sConsole sessionId={sid} scenario={{ slug, title: slug }} embedded={false} />
  </div>,
)
