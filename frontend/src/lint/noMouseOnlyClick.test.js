import { describe, it } from 'vitest'
import { RuleTester } from 'eslint'
import rule from '../../eslint-rules/no-mouse-only-click.js'

RuleTester.describe = describe
RuleTester.it = it

const tester = new RuleTester({ languageOptions: { parserOptions: { ecmaFeatures: { jsx: true } } } })
const error = [{ messageId: 'mouseOnly' }]

tester.run('no-mouse-only-click', rule, {
  valid: [
    '<button onClick={go}>Go</button>',
    '<a href="/x" onClick={go}>Go</a>',
    '<div {...pressable(go)}>Go</div>',
    '<div {...mouseOnly(close)} />',
    '<div role="button" tabIndex={0} onClick={go} onKeyDown={onKey}>Go</div>',
    '<Card onClick={go} />',
    '<mesh onClick={go} />',
  ],
  invalid: [
    { code: '<div onClick={go}>Go</div>', errors: error },
    { code: '<span onClick={go}>Go</span>', errors: error },
    { code: '<tr onDoubleClick={open} />', errors: error },
    { code: '<a onClick={go}>Go</a>', errors: error },
    { code: '<div tabIndex={0} onClick={go} />', errors: error },
    { code: "import { X } from 'lucide-react'\nexport const C = () => <X onClick={close} />", errors: error },
  ],
})
