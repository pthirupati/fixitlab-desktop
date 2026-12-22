import React from 'react'
import { createRoot } from 'react-dom/client'
import { Toaster } from 'react-hot-toast'
import '../src/styles/index.css'
import DatacenterSimulator from '../src/components/datacenter/DatacenterSimulator'

const q = new URLSearchParams(window.location.search)
const slug = q.get('scenario') || 'dc-power-supply-replace'
const sid = q.get('sid') || 'harness-dc'
createRoot(document.getElementById('root')).render(
  <div style={{ height: '100vh', display: 'flex', flexDirection: 'column' }}>
    <Toaster />
    <DatacenterSimulator sessionId={sid} scenario={{ slug, title: slug }} embedded={false} />
  </div>,
)
