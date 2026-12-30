// The IDE's runners, bundled for isolation.e2e.js to run inside the app window.
import { runJavaScript, runJavaScriptTests, runApiClientScripts } from '../../frontend/src/utils/ide/jsRunner'
import { runPython, runPythonTests } from '../../frontend/src/utils/ide/pyodideRunner'

window.runners = { runJavaScript, runJavaScriptTests, runApiClientScripts, runPython, runPythonTests }
