import React from 'react'
import { createRoot } from 'react-dom/client'
import { BrowserRouter } from 'react-router-dom'
import { Toaster } from 'react-hot-toast'
import '../src/styles/index.css'
import VMwareSimulator from '../src/pages/vmware/VMwareSimulator'

try { sessionStorage.setItem('fixitlab_vcenter_auth', '1'); sessionStorage.setItem('fixitlab_vcenter_role', 'Administrator') } catch { /* harness only */ }
createRoot(document.getElementById('root')).render(
  <BrowserRouter>
    <Toaster />
    <VMwareSimulator />
  </BrowserRouter>,
)
