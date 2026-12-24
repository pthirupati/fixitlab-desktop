// Fills counts from /data, drives the menu and the technology browser.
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
})()
