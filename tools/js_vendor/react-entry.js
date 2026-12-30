import * as React from 'react'
import * as jsx from 'react/jsx-runtime'
import TestRenderer from 'react-test-renderer'
import { transform } from 'sucrase'

globalThis.__fixitVendor = { React: React.default || React, jsx, TestRenderer, transform }
