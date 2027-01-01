// Type-checks one TypeScript program with the compiler the learner downloaded, and emits its JavaScript.
// Trusted: it never runs the program, and the compiler only sees that one file and its own library files, so a
// `/// <reference path>` or `import` in the program cannot make it read anything else.
// Usage: node ts_check.js <typescript package folder> <source file> <result file>
const fs = require('fs')
const path = require('path')

const [, , pkg, sourceFile, resultFile] = process.argv
const ts = require(path.join(pkg, 'lib', 'typescript.js'))
const lib = path.join(pkg, 'lib')
const source = fs.readFileSync(sourceFile, 'utf8')
const MAIN = '/main.ts'
const options = {
  target: ts.ScriptTarget.ES2020, module: ts.ModuleKind.CommonJS, lib: ['lib.es2022.d.ts', 'lib.dom.d.ts'],
  strict: true, types: [], skipLibCheck: true, moduleDetection: ts.ModuleDetectionKind.Legacy,
}
// The compiler writes Windows paths with forward slashes, so both sides are normalised before comparing.
const isLib = (name) => path.resolve(path.dirname(name)) === path.resolve(lib) && name.endsWith('.d.ts')
const read = (name) => (name === MAIN ? source : isLib(name) ? ts.sys.readFile(name) : undefined)
let output = ''
const host = {
  getSourceFile: (name, version) => {
    const text = read(name)
    return text === undefined ? undefined : ts.createSourceFile(name, text, version, true)
  },
  getDefaultLibFileName: (o) => path.join(lib, ts.getDefaultLibFileName(o)),
  getDefaultLibLocation: () => lib,
  writeFile: (name, text) => { if (name.endsWith('.js')) output = text },
  getCurrentDirectory: () => '/',
  getCanonicalFileName: (name) => name,
  useCaseSensitiveFileNames: () => true,
  getNewLine: () => '\n',
  fileExists: (name) => name === MAIN || (isLib(name) && ts.sys.fileExists(name)),
  readFile: read,
}
const program = ts.createProgram([MAIN], options, host)
const diagnostics = ts.getPreEmitDiagnostics(program).slice(0, 30).map((d) => {
  const text = ts.flattenDiagnosticMessageText(d.messageText, '\n')
  if (!d.file) return `TS${d.code}: ${text}`
  const at = d.file.getLineAndCharacterOfPosition(d.start)
  return `main.ts(${at.line + 1},${at.character + 1}): error TS${d.code}: ${text}`
})
if (!diagnostics.length) program.emit()
fs.writeFileSync(resultFile, JSON.stringify({ diagnostics, js: output }))
