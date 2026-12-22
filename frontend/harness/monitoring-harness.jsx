import React from 'react'
import { createRoot } from 'react-dom/client'
import { Toaster } from 'react-hot-toast'
import '../src/styles/index.css'
import MonitoringSimulator from '../src/components/monitoring/MonitoringSimulator'

const q = new URLSearchParams(window.location.search)
const slug = q.get('scenario') || 'prom-scrape-port-down'
const sid = q.get('sid') || 'harness-mon'
const flavor = q.get('flavor') || (slug.startsWith('graf-') ? 'grafana' : 'prometheus')
createRoot(document.getElementById('root')).render(
  <div style={{ height: '100vh', display: 'flex', flexDirection: 'column' }}>
    <Toaster />
    <MonitoringSimulator sessionId={sid} scenario={{ slug, title: slug }} flavor={flavor} embedded={false} />
  </div>,
)
