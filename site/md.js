// Small Markdown renderer that only ever creates elements and text nodes (no innerHTML),
// so tutorial and release text cannot inject markup or script.
(function () {
  'use strict'
  function el(tag, text, cls) { var e = document.createElement(tag); if (text) e.textContent = text; if (cls) e.className = cls; return e }
  var INLINE = /(`[^`]+`)|(\*\*[\s\S]+?\*\*)|(\[[^\]]+\]\([^)\s]+\))|(\*[^*\s][^*]*\*)/
  function inline(parent, text) {
    var m
    while ((m = INLINE.exec(text))) {
      if (m.index) parent.appendChild(document.createTextNode(text.slice(0, m.index)))
      var t = m[0], node
      if (m[1]) node = el('code', t.slice(1, -1))
      else if (m[2]) { node = el('strong'); inline(node, t.slice(2, -2)) }
      else if (m[3]) {
        var parts = /^\[([^\]]+)\]\(([^)\s]+)\)$/.exec(t)
        if (/^(https?:\/\/|\/(?!\/)|#)/i.test(parts[2])) { node = el('a', parts[1]); node.href = parts[2]; node.rel = 'noopener' }
        else node = document.createTextNode(parts[1])
      } else { node = el('em'); inline(node, t.slice(1, -1)) }
      parent.appendChild(node)
      text = text.slice(m.index + t.length)
    }
    if (text) parent.appendChild(document.createTextNode(text))
  }
  function rich(tag, text, cls) { var e = el(tag, '', cls); inline(e, text); return e }

  function code(text, lang, caption) {
    if ((lang || '').toLowerCase() === 'mermaid') {
      var fig = el('figure', '', 'diagram'); fig.appendChild(el('pre', text, 'mermaid-src')); return fig
    }
    var f = el('figure', '', 'code'), pre = el('pre')
    pre.appendChild(el('code', text)); pre.tabIndex = 0; f.appendChild(pre)
    if (lang) f.dataset.lang = lang
    if (caption) f.appendChild(el('figcaption', caption))
    return f
  }

  var ITEM = /^\s*(\d+\.|[-*])\s+/
  var isRow = function (l) { return /^\s*\|.*\|\s*$/.test(l) }
  var cells = function (l) { return l.trim().replace(/^\||\|$/g, '').split(/(?<!\\)\|/).map(function (c) { return c.trim() }) }

  function render(parent, src) {
    var lines = (src || '').replace(/\r/g, '').split('\n'), i = 0
    while (i < lines.length) {
      var line = lines[i], t = line.trim(), m, buf = []
      if (!t) { i++; continue }
      if ((m = /^```+\s*([\w+-]*)/.exec(t))) {
        for (i++; i < lines.length && !/^\s*```+\s*$/.test(lines[i]); i++) buf.push(lines[i])
        i++; parent.appendChild(code(buf.join('\n'), m[1])); continue
      }
      if ((m = /^!\[([^\]]*)\]\((\/data\/illustrations\/[\w.-]+)[^)]*\)$/.exec(t))) {
        var img = el('img'); img.src = m[2]; img.alt = m[1]; img.loading = 'lazy'; parent.appendChild(img); i++; continue
      }
      if ((m = /^(#{1,6})\s+(.*)$/.exec(t))) { parent.appendChild(rich('h' + Math.min(6, Math.max(3, m[1].length + 1)), m[2])); i++; continue }
      if (/^(-{3,}|\*{3,}|_{3,})$/.test(t)) { parent.appendChild(el('hr')); i++; continue }
      if ((m = /^:::\s*(?:details|collapse)\s*(.*)$/i.exec(t))) {
        for (i++; i < lines.length && !/^\s*:::\s*$/.test(lines[i]); i++) buf.push(lines[i])
        i++; var d = el('details'); d.appendChild(el('summary', m[1] || 'More detail')); render(d, buf.join('\n')); parent.appendChild(d); continue
      }
      if (t.charAt(0) === '>') {
        for (; i < lines.length && lines[i].trim().charAt(0) === '>'; i++) buf.push(lines[i].trim().replace(/^>\s?/, ''))
        var q = el('blockquote'), body = buf.join('\n'), a = /^\[!(\w+)\]\s*/.exec(body)
        if (a) { q.className = 'callout'; q.appendChild(el('b', a[1].toUpperCase())); body = body.slice(a[0].length) }
        render(q, body); parent.appendChild(q); continue
      }
      if (isRow(line) && /^[\s:|-]+$/.test(lines[i + 1] || '') && (lines[i + 1] || '').indexOf('-') > -1) {
        var table = el('table'), tr = table.createTHead().insertRow(), tb = table.createTBody()
        cells(line).forEach(function (c) { tr.appendChild(rich('th', c)) })
        for (i += 2; i < lines.length && isRow(lines[i]); i++) {
          var row = tb.insertRow(); cells(lines[i]).forEach(function (c) { inline(row.insertCell(), c) })
        }
        var wrap = el('div', '', 'table-wrap'); wrap.tabIndex = 0; wrap.appendChild(table); parent.appendChild(wrap); continue
      }
      if ((m = ITEM.exec(line))) {
        var ordered = /\d/.test(m[1]), list = el(ordered ? 'ol' : 'ul')
        if (ordered) list.start = parseInt(m[1], 10)
        while (i < lines.length && (m = ITEM.exec(lines[i])) && /\d/.test(m[1]) === ordered) {
          var li = rich('li', lines[i].slice(m[0].length)), more = []
          // indented lines belong to the item they follow
          for (i++; i < lines.length && /^\s{2,}\S/.test(lines[i]) && !ITEM.test(lines[i]); i++) more.push(lines[i].trim())
          if (more.length) render(li, more.join('\n'))
          list.appendChild(li)
        }
        parent.appendChild(list); continue
      }
      for (buf = [t], i++; i < lines.length; i++) {
        var n = lines[i].trim()
        if (!n || /^(```|#{1,6}\s|>|!\[|:::)/.test(n) || ITEM.test(lines[i]) || isRow(lines[i])) break
        buf.push(n)
      }
      parent.appendChild(rich('p', buf.join(' ')))
    }
  }
  window.FXL_MD = render
  window.FXL_CODE = code
})()
