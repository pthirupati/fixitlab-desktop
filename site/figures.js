// Figures for the tutorial pages: isometric art, a 3D layer stack, a playable flow, a concept map and
// terminals. Everything is drawn here with DOM and SVG calls; nothing is loaded from elsewhere.
(function () {
  'use strict'
  var NS = 'http://www.w3.org/2000/svg'
  function el(tag, text, cls) { var e = document.createElement(tag); if (text) e.textContent = text; if (cls) e.className = cls; return e }
  function svg(tag, attrs, parent) {
    var e = document.createElementNS(NS, tag)
    for (var k in attrs) e.setAttribute(k, attrs[k])
    if (parent) parent.appendChild(e)
    return e
  }
  function button(text, cls) { var b = el('button', text, cls); b.type = 'button'; return b }
  function hash(s) { var h = 2166136261; for (var i = 0; i < s.length; i++) h = (h ^ s.charCodeAt(i)) * 16777619 >>> 0; return h }
  var still = window.matchMedia('(prefers-reduced-motion: reduce)')

  /* ── Isometric art ───────────────────────────────────── */
  var OX = 240, OY = 112, COS = 0.866
  var P = function (x, y, z) { return [OX + (x - y) * COS, OY + (x + y) * 0.5 - z] }
  var pts = function (list) { return list.map(function (p) { return P(p[0], p[1], p[2]).map(Math.round).join(',') }).join(' ') }
  function face(g, list, color, opacity) {
    svg('polygon', { points: pts(list), fill: color, 'fill-opacity': opacity, stroke: color, 'stroke-width': 1 }, g)
  }
  function box(g, x, y, z, w, d, h, color, cls) {
    var n = svg('g', cls ? { class: cls } : {}, g)
    face(n, [[x, y, z + h], [x + w, y, z + h], [x + w, y + d, z + h], [x, y + d, z + h]], color, 0.55)
    face(n, [[x, y + d, z], [x + w, y + d, z], [x + w, y + d, z + h], [x, y + d, z + h]], color, 0.3)
    face(n, [[x + w, y, z], [x + w, y + d, z], [x + w, y + d, z + h], [x + w, y, z + h]], color, 0.18)
    return n
  }
  function wire(g, list, color) {
    svg('polyline', { points: pts(list), fill: 'none', stroke: color, 'stroke-width': 2, class: 'art-wire' }, g)
  }
  // Cylinder drawn around an isometric point, used for databases.
  function drum(g, x, y, z, r, h, color, cls) {
    var n = svg('g', cls ? { class: cls } : {}, g), c = P(x, y, z), top = c[1] - h
    svg('path', { d: 'M' + (c[0] - r) + ' ' + top + 'v' + h + 'a' + r + ' ' + r / 2 + ' 0 0 0 ' + 2 * r + ' 0v' + -h, fill: color, 'fill-opacity': 0.28, stroke: color }, n)
    svg('ellipse', { cx: c[0], cy: top, rx: r, ry: r / 2, fill: color, 'fill-opacity': 0.55, stroke: color }, n)
    return n
  }
  var GREY = '#5d6f8c'
  // Each motif draws on a 240 x 240 floor. `pick(n)` is stable per course, so courses differ.
  var MOTIFS = {
    gpu: function (g, c, pick) {
      box(g, 0, 0, 0, 240, 240, 8, GREY)
      for (var i = 0; i < 4; i++) for (var j = 0; j < 2; j++) box(g, 18 + i * 55, 20 + j * 70, 8, 40, 52, 26, c, pick(8) === i * 2 + j ? 'art-hot' : 'art-pulse d' + (i + j) % 4)
      for (var k = 0; k < 3; k++) { box(g, 20 + k * 75, 180, 8, 50, 40, 12, '#58a6ff'); wire(g, [[45 + k * 75, 180, 20], [45 + k * 75, 142, 20]], c) }
    },
    rack: function (g, c, pick) {
      box(g, 40, 40, 0, 160, 160, 8, GREY)
      var hot = pick(5)
      for (var i = 0; i < 5; i++) {
        box(g, 60, 60, 16 + i * 30, 120, 120, 20, i === hot ? c : GREY, i === hot ? 'art-hot' : '')
        for (var j = 0; j < 4; j++) box(g, 180, 70 + j * 27, 22 + i * 30, 2, 12, 6, c, 'art-pulse d' + (i + j) % 4)
      }
    },
    cluster: function (g, c, pick) {
      var spots = [[0, 130], [130, 0], [130, 130]]
      box(g, 10, 10, 40, 80, 80, 34, c, 'art-float')
      spots.forEach(function (s, i) {
        box(g, s[0], s[1], 0, 100, 100, 12, GREY)
        for (var k = 0; k < 2 + (pick(9) + i) % 3; k++) box(g, s[0] + 14 + (k % 2) * 44, s[1] + 14 + (k >> 1) * 44, 12, 30, 30, 24, c, 'art-pulse d' + (i + k) % 4)
        wire(g, [[50, 50, 40], [s[0] + 50, s[1] + 50, 14]], c)
      })
    },
    containers: function (g, c, pick) {
      box(g, 0, 20, 0, 240, 200, 10, GREY)
      var tall = pick(3)
      for (var i = 0; i < 3; i++) for (var j = 0; j < 2; j++) for (var k = 0; k < (i === tall ? 3 : 2 - (j && i % 2)); k++) {
        box(g, 14 + i * 74, 36 + j * 92, 12 + k * 38, 62, 74, 34, k % 2 ? '#b48cff' : c, k === 2 ? 'art-float' : '')
      }
    },
    pipeline: function (g, c, pick) {
      box(g, -10, 95, 0, 270, 50, 8, GREY)
      wire(g, [[-10, 120, 10], [260, 120, 10]], c)
      var at = pick(4)
      for (var i = 0; i < 4; i++) {
        box(g, 4 + i * 66, 98, 24, 42, 42, 36 + i * 6, i === at ? c : '#58a6ff', i === at ? 'art-hot art-float' : 'art-pulse d' + i)
      }
      box(g, 20, 0, 0, 60, 50, 20, c); box(g, 160, 190, 0, 60, 50, 20, c)
      wire(g, [[50, 50, 14], [50, 95, 14]], c); wire(g, [[190, 145, 14], [190, 190, 14]], c)
    },
    network: function (g, c, pick) {
      var nodes = [[0, 0], [190, 0], [0, 190], [190, 190]], hot = pick(4)
      nodes.forEach(function (n) { wire(g, [[n[0] + 25, n[1] + 25, 14], [120, n[1] + 25, 14], [120, 120, 14]], c) })
      box(g, 85, 85, 0, 70, 70, 30, c)
      nodes.forEach(function (n, i) { box(g, n[0], n[1], 0, 50, 50, 18 + (i === hot ? 24 : 0), i === hot ? c : '#58a6ff', i === hot ? 'art-hot' : 'art-pulse d' + i) })
      box(g, 105, 105, 46, 30, 30, 10, c, 'art-float')
    },
    cloud: function (g, c, pick) {
      box(g, 20, 20, 0, 200, 200, 10, GREY)
      for (var i = 0; i < 3; i++) box(g, 40 + i * 58, 130, 10, 44, 60, 24 + 10 * ((pick(3) + i) % 3), '#58a6ff', 'art-pulse d' + i)
      box(g, 40, 40, 70, 160, 70, 18, c, 'art-float')
      box(g, 66, 52, 98, 48, 46, 22, c, 'art-float'); box(g, 126, 52, 98, 48, 46, 34, '#b48cff', 'art-float')
      for (var k = 0; k < 3; k++) wire(g, [[62 + k * 58, 160, 40], [62 + k * 58, 90, 70]], c)
    },
    database: function (g, c, pick) {
      box(g, 0, 0, 0, 240, 240, 8, GREY)
      var hot = pick(3)
      ;[[60, 60], [180, 80], [90, 180]].forEach(function (s, i) {
        for (var k = 0; k < 3; k++) drum(g, s[0], s[1], 8 + k * 26, 38, 20, i === hot ? c : '#58a6ff', k === 2 ? 'art-pulse d' + i : '')
      })
      wire(g, [[60, 60, 10], [180, 80, 10], [90, 180, 10], [60, 60, 10]], c)
    },
    shield: function (g, c, pick) {
      box(g, 0, 0, 0, 240, 240, 8, GREY)
      var gap = pick(4)
      for (var i = 0; i < 4; i++) box(g, 20 + i * 52, 20, 8, 46, 22, 62, c, i === gap ? 'art-hot' : 'art-pulse d' + i)
      box(g, 80, 100, 8, 80, 80, 46, '#58a6ff')
      box(g, 100, 120, 66, 40, 40, 30, c, 'art-float')
      for (var k = 0; k < 3; k++) wire(g, [[40 + k * 80, 240, 10], [40 + k * 80, 60, 10]], '#ff6b4a')
    },
    code: function (g, c, pick) {
      for (var i = 0; i < 3; i++) {
        box(g, 30, 30, i * 56, 180, 180, 10, i === 2 ? c : '#58a6ff', i === 2 ? 'art-float' : '')
        for (var k = 0; k < 4; k++) box(g, 50 + (k % 2) * 22, 56 + k * 36, i * 56 + 10, 60 + (hash(i + '-' + k + pick(97)) % 80), 12, 4, c, 'art-pulse d' + (i + k) % 4)
      }
    },
    charts: function (g, c, pick) {
      box(g, 0, 0, 0, 240, 240, 8, GREY)
      for (var i = 0; i < 6; i++) box(g, 14 + i * 37, 150, 8, 24, 44, 24 + (hash('b' + i + pick(89)) % 90), i % 3 === 2 ? '#b48cff' : c, 'art-pulse d' + i % 4)
      var line = []
      for (var k = 0; k < 7; k++) line.push([10 + k * 36, 70, 30 + (hash('l' + k + pick(83)) % 70)])
      wire(g, line, c)
      line.forEach(function (p, j) { box(g, p[0] - 5, p[1] - 5, p[2] - 5, 10, 10, 10, c, 'art-pulse d' + j % 4) })
    },
    brain: function (g, c, pick) {
      box(g, 0, 0, 0, 240, 240, 8, GREY)
      var cols = [[30, 3], [105, 4], [180, 3]], hot = pick(4)
      for (var i = 0; i < 2; i++) for (var a = 0; a < cols[i][1]; a++) for (var b = 0; b < cols[i + 1][1]; b++) {
        if ((a + b + i) % 2 === 0) wire(g, [[cols[i][0] + 16, 40 + a * 190 / cols[i][1], 46], [cols[i + 1][0] + 16, 40 + b * 190 / cols[i + 1][1], 46]], c)
      }
      cols.forEach(function (col, i) {
        for (var a = 0; a < col[1]; a++) box(g, col[0], 24 + a * 190 / col[1], 30, 32, 32, 32, i === 1 && a === hot ? '#b48cff' : c, 'art-pulse d' + (i + a) % 4)
      })
    },
  }

  // The drawing for one technology; `seed` (a course slug) varies it between courses.
  function art(identity, seed, label) {
    var h = hash(seed)
    var s = svg('svg', { viewBox: '0 -20 480 400', class: 'art', focusable: 'false' })
    if (label) { s.setAttribute('role', 'img'); s.setAttribute('aria-label', label) } else s.setAttribute('aria-hidden', 'true')
    MOTIFS[identity.motif](s, identity.color, function (n) { return h % n })
    return s
  }

  /* ── 3D layer stack ──────────────────────────────────── */
  function words(s) { return (s || '').toLowerCase().match(/[a-z]{4,}/g) || [] }
  function stack(layers, color, title, about) {
    var colors = ['#86d31a', '#58a6ff', '#b48cff', '#ffc14d']
    var has = words(about)
    var scores = layers.map(function (l) { return words(l.name + ' ' + l.detail).filter(function (w) { return has.indexOf(w) > -1 }).length })
    var best = Math.max.apply(null, scores), start = best ? scores.indexOf(best) : 0
    var fig = el('figure', '', 'fig stack3d')
    fig.appendChild(el('figcaption', title, 'fig-title'))
    var body = el('div', '', 'stack-body'), stage = el('div', '', 'stage3'), core = el('div', '', 'stack-core')
    stage.setAttribute('aria-hidden', 'true'); stage.appendChild(core)
    var list = el('div', '', 'stack-list'), say = el('p', '', 'say'); say.setAttribute('aria-live', 'polite')
    var slabs = [], keys = []
    function choose(i) {
      slabs.forEach(function (s, k) { s.classList.toggle('on', k === i) })
      keys.forEach(function (s, k) { s.setAttribute('aria-pressed', String(k === i)) })
      say.textContent = layers[i].name + ': ' + layers[i].detail + (/[.]$/.test(layers[i].detail) ? '' : '.') + (best && i === start ? ' This lesson works mostly here.' : '')
    }
    layers.forEach(function (l, i) {
      var slab = el('div', '', 'slab'), c = colors[i % colors.length]
      slab.style.setProperty('--c', c); slab.style.setProperty('--i', layers.length - 1 - i)
      slab.appendChild(el('b', l.name)); slab.appendChild(el('small', l.detail))
      slab.addEventListener('click', function () { choose(i) })
      core.appendChild(slab); slabs.push(slab)
      var key = button(l.name); key.style.setProperty('--c', c)
      key.addEventListener('click', function () { choose(i) })
      list.appendChild(key); keys.push(key)
    })
    var controls = el('div', '', 'fig-controls')
    ;[['Pull layers apart', 'gap', 30, 100, 88, 'px'], ['Turn', 'turn', -70, 20, -34, 'deg']].forEach(function (r) {
      var label = el('label', r[0]), input = el('input')
      input.type = 'range'; input.min = r[2]; input.max = r[3]; input.value = r[4]
      input.addEventListener('input', function () { core.style.setProperty('--' + r[1], input.value + r[5]) })
      label.appendChild(input); controls.appendChild(label)
    })
    body.appendChild(stage)
    var side = el('div', '', 'stack-side'); side.appendChild(list); side.appendChild(say); side.appendChild(controls)
    body.appendChild(side); fig.appendChild(body)
    choose(start)
    return fig
  }

  /* ── Playable flow ───────────────────────────────────── */
  // steps: [{name, detail}] where detail is text or a ready-made node.
  function flow(title, steps) {
    var fig = el('figure', '', 'fig flow'), bar = el('div', '', 'fig-bar'), list = el('ol'), say = el('div', '', 'say')
    var cap = el('figcaption', title, 'fig-title'); bar.appendChild(cap)
    var prev = button('Back'), play = button('Play'), next = button('Next'), at = 0, timer = 0, items = [], panes = []
    say.setAttribute('aria-live', 'polite')
    function show(n) {
      at = (n + steps.length) % steps.length
      items.forEach(function (li, i) {
        li.classList.toggle('on', i === at); li.classList.toggle('done', i < at)
        li.firstChild.setAttribute('aria-current', i === at ? 'step' : 'false')
      })
      panes.forEach(function (p, i) { p.hidden = i !== at })
    }
    function stop() { clearInterval(timer); timer = 0; play.textContent = 'Play'; fig.classList.remove('playing') }
    steps.forEach(function (s, i) {
      var li = el('li'), b = button()
      b.appendChild(el('i', String(i + 1))); b.appendChild(el('span', s.name))
      b.addEventListener('click', function () { stop(); show(i) })
      li.appendChild(b); list.appendChild(li); items.push(li)
      var pane = el('div')
      pane.appendChild(el('b', 'Step ' + (i + 1) + ' of ' + steps.length + '. '))
      if (typeof s.detail === 'string') pane.appendChild(document.createTextNode(s.detail))
      else if (s.detail) pane.appendChild(s.detail)
      say.appendChild(pane); panes.push(pane)
    })
    prev.addEventListener('click', function () { stop(); show(at - 1) })
    next.addEventListener('click', function () { stop(); show(at + 1) })
    play.addEventListener('click', function () {
      if (timer) return stop()
      play.textContent = 'Pause'; fig.classList.add('playing'); show(at + 1)
      timer = setInterval(function () { if (!fig.isConnected) return stop(); show(at + 1) }, 3200)
    })
    ;[prev, play, next].forEach(function (b) { bar.appendChild(b) })
    fig.appendChild(bar); fig.appendChild(list); fig.appendChild(say)
    show(0)
    return fig
  }

  /* ── Concept map ─────────────────────────────────────── */
  function map(center, nodes) {
    var fig = el('figure', '', 'fig cmap')
    fig.appendChild(el('figcaption', 'Concept map', 'fig-title'))
    fig.appendChild(el('p', center, 'cmap-hub'))
    var list = el('ul')
    nodes.forEach(function (n, i) {
      var li = el('li'); li.style.setProperty('--i', i)
      li.appendChild(el('b', n.name))
      if (n.detail) li.appendChild(el('span', n.detail))
      list.appendChild(li)
    })
    fig.appendChild(list)
    return fig
  }

  /* ── Terminal ────────────────────────────────────────── */
  function copyButton(text) {
    var b = button('Copy', 'copy')
    b.addEventListener('click', function () {
      if (!navigator.clipboard) return
      navigator.clipboard.writeText(text()).then(function () {
        b.textContent = 'Copied'; setTimeout(function () { b.textContent = 'Copy' }, 1500)
      }, function () { b.textContent = 'Select and copy' })
    })
    return b
  }
  // pairs: [{cmd, out}]
  function terminal(title, pairs, note) {
    var fig = el('figure', '', 'term')
    var head = el('div', '', 'codebar'); head.appendChild(el('span', title))
    head.appendChild(copyButton(function () { return pairs.map(function (p) { return p.cmd }).filter(Boolean).join('\n') }))
    fig.appendChild(head)
    var pre = el('pre'); pre.tabIndex = 0
    pairs.forEach(function (p) {
      if (p.cmd) pre.appendChild(el('code', p.cmd, 'cmd'))
      if (p.out) {
        if (p.cmd) pre.appendChild(el('span', 'expected output', 'outlabel'))
        pre.appendChild(el('code', p.out, 'out'))
      }
    })
    fig.appendChild(pre)
    if (note) fig.appendChild(el('figcaption', note))
    return fig
  }
  // "$ command" lines followed by their output, as the lessons write them.
  function transcript(text) {
    var pairs = [], lines = text.split('\n')
    if (!/^\$ /.test(lines[0])) return null
    lines.forEach(function (l) {
      if (/^\$ /.test(l)) pairs.push({ cmd: l.slice(2), out: [] })
      else pairs[pairs.length - 1].out.push(l)
    })
    pairs.forEach(function (p) { p.out = p.out.join('\n') })
    return terminal('terminal', pairs)
  }

  window.FXL_FIG = { art: art, stack: stack, flow: flow, map: map, terminal: terminal, transcript: transcript, copyButton: copyButton, hash: hash, still: still }
})()
