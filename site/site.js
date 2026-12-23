// Fills counts from /data and drives the scenario browser and tutorial reader.
// Everything is built with DOM APIs; data is never parsed as HTML.
(function () {
  'use strict'
  var $ = function (id) { return document.getElementById(id) }
  var page = document.body.dataset.page, params = new URLSearchParams(location.search)
  function el(tag, text, cls) { var e = document.createElement(tag); if (text) e.textContent = text; if (cls) e.className = cls; return e }
  function link(href, text, cls) { var a = el('a', text, cls); a.href = href; return a }
  var num = function (n) { return Number(n).toLocaleString() }
  var safe = function (s) { return /^[a-z0-9-]+$/.test(s || '') ? s : '' }
  function json(path) { return fetch(path).then(function (r) { if (!r.ok) throw new Error(r.status); return r.json() }) }
  function fail(node, msg) { if (node) { node.textContent = ''; node.appendChild(el('p', msg || 'Could not load this content. Please reload the page.', 'fine')) } }
  var menu = $('menu'), btn = $('menu-btn')
  if (btn) btn.addEventListener('click', function () {
    menu.hidden = !menu.hidden
    btn.setAttribute('aria-expanded', String(!menu.hidden))
  })
  function view(name) { document.querySelectorAll('[data-view]').forEach(function (s) { s.hidden = s.dataset.view !== name }) }

  if (document.querySelector('[data-stat]')) json('/data/stats.json').then(function (s) {
    document.querySelectorAll('[data-stat]').forEach(function (e) {
      var v = e.dataset.stat.split('.').reduce(function (o, k) { return o && o[k] }, s)
      if (v !== undefined) e.textContent = num(v)
    })
  }).catch(function () {})

  var grid = document.querySelector('[data-tech-grid]')
  if (grid && !safe(params.get('t'))) json('/data/technologies.json').then(function (techs) {
    var limit = Number(grid.dataset.limit) || 0
    if (limit) techs = techs.slice().sort(function (a, b) { return b.count - a.count }).slice(0, limit)
    grid.textContent = ''
    techs.forEach(function (t) {
      var a = link('/technologies?t=' + t.slug, '', 'tech')
      a.appendChild(el('b', t.name)); a.appendChild(el('span', num(t.scored) + ' scored labs' + (t.practice ? ' · ' + num(t.practice) + ' practice' : '')))
      if (!limit && t.description) a.appendChild(el('small', t.description))
      grid.appendChild(a)
    })
  }).catch(function () { fail(grid) })

  document.querySelectorAll('[data-paths]').forEach(function (box) {
    json('/data/paths.json').then(function (p) {
      p[box.dataset.paths].forEach(function (item) {
        var a = el('article')
        a.appendChild(el('h4', item.name || item.title))
        a.appendChild(el('p', item.description))
        box.appendChild(a)
      })
    }).catch(function () { fail(box) })
  })

  if (page === 'technologies' && safe(params.get('t'))) scenarios(safe(params.get('t')))
  function scenarios(slug) {
    view('tech')
    var box = $('scenarios'), shown = 50, all = []
    Promise.all([json('/data/technologies.json'), json('/data/scenarios/' + slug + '.json')]).then(function (r) {
      var tech = r[0].filter(function (t) { return t.slug === slug })[0]
      all = r[1]
      $('tech-name').textContent = tech.name; $('tech-desc').textContent = tech.description
      document.title = tech.name + ' scenarios · FixItLab'
      draw()
    }).catch(function () { $('tech-name').textContent = 'Technology not found'; fail(box, 'Pick one from the technology list.') })
    function draw() {
      var q = $('q').value.trim().toLowerCase(), d = $('f-diff').value, ty = $('f-type').value, sc = $('f-score').value
      var hits = all.filter(function (s) { return (!d || s.difficulty === d) && (!ty || s.type === ty) && (!sc || (sc === 'practice') === !!s.practice) && (!q || (s.title + ' ' + s.summary).toLowerCase().indexOf(q) > -1) })
      box.textContent = ''
      hits.slice(0, shown).forEach(function (s) {
        var det = el('details'), sum = el('summary', s.title)
        sum.appendChild(el('span', [s.practice ? 'practice, not auto-scored' : 'scored', s.difficulty, s.type, s.minutes ? s.minutes + ' min' : ''].filter(Boolean).join(' · '), 'badge'))
        det.appendChild(sum); det.appendChild(el('p', s.summary))
        if (s.objective) { var p = el('p'); p.appendChild(el('strong', 'Goal: ')); p.appendChild(document.createTextNode(s.objective)); det.appendChild(p) }
        box.appendChild(det)
      })
      $('count').textContent = num(hits.length) + ' of ' + num(all.length) + ' labs'
      $('more').hidden = hits.length <= shown
    }
    ;['q', 'f-diff', 'f-type', 'f-score'].forEach(function (id) { $(id).addEventListener('input', function () { shown = 50; draw() }) })
    $('more').addEventListener('click', function () { shown += 50; draw() })
  }

  if (page === 'tutorials') json('/data/tutorials/index.json').then(function (courses) {
    var c = safe(params.get('c'))
    if (!c) return index(courses)
    var course = courses.filter(function (x) { return x.slug === c })[0]
    view('read')
    if (!course) return fail($('article'), 'Tutorial not found.')
    return read(course)
  }).catch(function () { fail(document.querySelector('[data-view]:not([hidden]) #courses, [data-view]:not([hidden]) #article')) })

  function index(courses) {
    var box = $('courses')
    function draw() {
      var q = $('q').value.trim().toLowerCase(), topics = {}, n = 0
      courses.forEach(function (c) {
        var head = (c.topic + ' ' + c.title).toLowerCase().indexOf(q) > -1
        var items = c.tutorials.filter(function (t) { return !q || head || t.title.toLowerCase().indexOf(q) > -1 })
        if (!items.length) return
        n += items.length
        ;(topics[c.topic] = topics[c.topic] || []).push({ course: c, items: items })
      })
      box.textContent = ''
      Object.keys(topics).sort().forEach(function (topic) {
        var sec = el('details'), total = topics[topic].reduce(function (a, g) { return a + g.items.length }, 0)
        sec.open = !!q && n <= 60
        var sum = el('summary', topic); sum.appendChild(el('span', total + ' tutorials', 'badge')); sec.appendChild(sum)
        topics[topic].forEach(function (g) {
          sec.appendChild(el('h3', g.course.title))
          var ul = el('ul', '', 'tlist')
          g.items.forEach(function (t) {
            var li = el('li'); li.appendChild(link('/tutorials?c=' + g.course.slug + '&t=' + t.slug, t.title))
            li.appendChild(el('span', t.level + ' · ' + t.minutes + ' min', 'badge')); ul.appendChild(li)
          })
          sec.appendChild(ul)
        })
        box.appendChild(sec)
      })
      $('count').textContent = num(n) + ' tutorials'
    }
    $('q').addEventListener('input', draw)
    draw()
  }

  function read(course) {
    return json('/data/tutorials/' + course.slug + '.json').then(function (bodies) {
      var slug = safe(params.get('t')) || course.tutorials[0].slug
      var at = course.tutorials.map(function (t) { return t.slug }).indexOf(slug)
      var art = $('article')
      if (at < 0) return fail(art, 'Tutorial not found.')
      var t = course.tutorials[at], href = function (x) { return '/tutorials?c=' + course.slug + '&t=' + x.slug }
      $('course-title').textContent = course.title
      course.tutorials.forEach(function (x, i) {
        var li = el('li'), a = link(href(x), x.title)
        if (i === at) a.setAttribute('aria-current', 'page')
        li.appendChild(a); $('toc').appendChild(li)
      })
      document.title = t.title + ' · FixItLab tutorials'
      art.textContent = ''
      art.appendChild(el('h1', t.title, 'page'))
      art.appendChild(el('p', course.topic + ' · ' + t.level + ' · ' + t.minutes + ' min', 'fine'))
      art.appendChild(el('p', t.summary, 'intro'))
      bodies[slug].forEach(function (s) {
        if (s.heading) art.appendChild(el('h2', s.heading))
        window.FXL_MD(art, s.body)
        if (s.code) art.appendChild(window.FXL_CODE(s.code, s.lang, s.caption))
      })
      var pager = el('p', '', 'pager')
      if (at > 0) pager.appendChild(link(href(course.tutorials[at - 1]), '← ' + course.tutorials[at - 1].title))
      if (at < course.tutorials.length - 1) pager.appendChild(link(href(course.tutorials[at + 1]), course.tutorials[at + 1].title + ' →', 'next'))
      art.appendChild(pager)
      diagrams(art)
    })
  }

  // Mermaid is self-hosted and only loaded on pages that have a diagram. If it cannot
  // parse one, the source stays visible.
  function diagrams(root) {
    var sources = root.querySelectorAll('.mermaid-src')
    if (!sources.length) return
    var script = document.createElement('script')
    script.src = '/vendor/mermaid.min.js'
    script.onload = function () {
      window.mermaid.initialize({ startOnLoad: false, theme: 'dark', securityLevel: 'strict', suppressErrorRendering: true })
      var chain = Promise.resolve()
      sources.forEach(function (pre, i) {
        chain = chain.then(function () {
          return window.mermaid.render('mmd-' + i, pre.textContent).then(function (out) {
            // strict mode output is sanitised by mermaid (DOMPurify)
            var box = el('div', '', 'mermaid-out'); box.innerHTML = out.svg; box.tabIndex = 0
            box.setAttribute('role', 'img'); box.setAttribute('aria-label', 'Diagram: ' + pre.textContent)
            pre.replaceWith(box)
          }).catch(function () { pre.classList.add('failed') })
        })
      })
    }
    document.body.appendChild(script)
  }
})()
