// A click handler on something the keyboard cannot reach. jsx-a11y's two rules for this miss
// double-click, table rows with a role, and icon components, so this covers all of them.

const DOM = new Set(('a article aside circle dd div dl dt figure footer form g h1 h2 h3 h4 h5 h6 header i img label li main ' +
  'nav ol p path pre rect section span strong svg table tbody td th thead tr ul b em code').split(' '))
const ICON_MODULE = /^lucide-react$|eagerIcons$/

export default {
  meta: {
    type: 'problem',
    docs: { description: 'require keyboard access wherever an element has a click handler' },
    schema: [],
    messages: {
      mouseOnly: '<{{name}}> can only be clicked with a mouse. Use a <button>, or spread pressable() from utils/a11y (mouseOnly() for a backdrop or other shortcut the keyboard does not need).',
    },
  },
  create(context) {
    const icons = new Set()
    return {
      ImportDeclaration(node) {
        if (ICON_MODULE.test(node.source.value)) node.specifiers.forEach((s) => icons.add(s.local.name))
      },
      JSXOpeningElement(node) {
        const { name } = node.name
        if (!name || !(DOM.has(name) || icons.has(name))) return
        const attrs = new Set(node.attributes.map((a) => a.name?.name))
        if (!attrs.has('onClick') && !attrs.has('onDoubleClick')) return
        if (name === 'a' && attrs.has('href')) return
        if (attrs.has('tabIndex') && (attrs.has('onKeyDown') || attrs.has('onKeyUp'))) return
        context.report({ node, messageId: 'mouseOnly', data: { name } })
      },
    }
  },
}
