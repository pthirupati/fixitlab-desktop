import React from 'react'
import { createRoot } from 'react-dom/client'
import { Toaster } from 'react-hot-toast'
import '../src/styles/index.css'
import CommvaultSimulator from '../src/components/commvault/CommvaultSimulator'

const q = new URLSearchParams(window.location.search)
const slug = q.get('scenario') || 'cv-vmware-backup-datastore-full'
const sid = q.get('sid') || 'harness-cv'
createRoot(document.getElementById('root')).render(
  <div style={{ height: '100vh', display: 'flex', flexDirection: 'column' }}>
    <Toaster />
    <CommvaultSimulator sessionId={sid} scenario={{ slug, title: slug }} embedded={false} />
  </div>,
)
