/* A small Testing-Library style layer over react-test-renderer. There is no DOM: queries read the rendered host tree
   and events call the element's handler props, bubbling to parents as they do in a browser. */
(function (g) {
  'use strict';
  g.__fixitReact = function (timers, warnings) {
    var vendor = g.__fixitVendor;
    var React = vendor.React, TR = vendor.TestRenderer;
    g.IS_REACT_ACT_ENVIRONMENT = true;
    var mounted = [];
    var isHost = function (n) { return n && typeof n === 'object' && typeof n.type === 'string'; };

    var act = async function (fn) {
      await React.act(async function () { if (fn) await fn(); });
    };
    var textOf = function (node) {
      if (node === null || node === undefined || typeof node === 'boolean') return '';
      if (typeof node === 'string' || typeof node === 'number') return String(node);
      return (node.children || []).map(textOf).join('');
    };
    var roleOf = function (el) {
      var p = el.props;
      if (p.role) return p.role;
      var t = el.type;
      if (t === 'button') return 'button';
      if (t === 'a' && p.href !== undefined) return 'link';
      if (/^h[1-6]$/.test(t)) return 'heading';
      if (t === 'ul' || t === 'ol') return 'list';
      if (t === 'li') return 'listitem';
      if (t === 'nav') return 'navigation';
      if (t === 'main') return 'main';
      if (t === 'form') return 'form';
      if (t === 'table') return 'table';
      if (t === 'select') return 'combobox';
      if (t === 'textarea') return 'textbox';
      if (t === 'progress') return 'progressbar';
      if (t === 'input') {
        var type = p.type || 'text';
        if (type === 'checkbox' || type === 'radio') return type;
        if (type === 'button' || type === 'submit') return 'button';
        if (type === 'number') return 'spinbutton';
        return 'textbox';
      }
      return '';
    };
    var matches = function (value, want) {
      if (want === undefined) return true;
      var s = String(value).replace(/\s+/g, ' ').trim();
      return want instanceof RegExp ? want.test(s) : s === want;
    };

    var screen = function (renderer) {
      var all = function () { return renderer.root.findAll(isHost); };
      var labelText = function (el) {
        var p = el.props;
        if (p['aria-label'] !== undefined) return p['aria-label'];
        if (p['aria-labelledby']) {
          return p['aria-labelledby'].split(/\s+/).map(function (id) {
            var t = all().find(function (x) { return x.props.id === id; });
            return t ? textOf(t) : '';
          }).join(' ');
        }
        var label = all().find(function (x) { return x.type === 'label' && p.id !== undefined && x.props.htmlFor === p.id; });
        if (!label) {
          for (var up = el.parent; up; up = up.parent) if (up.type === 'label') { label = up; break; }
        }
        return label ? textOf(label) : null;
      };
      var nameOf = function (el) {
        var labelled = labelText(el);
        if (labelled !== null) return labelled;
        if (el.type === 'input') return el.props.value !== undefined && roleOf(el) === 'button' ? el.props.value : '';
        if (el.type === 'img') return el.props.alt || '';
        return textOf(el) || el.props.title || '';
      };
      var one = function (list, what) {
        if (list.length === 1) return list[0];
        throw new Error((list.length ? 'found ' + list.length + ' elements ' : 'found no element ') + what);
      };
      var api = {
        all: function (type) { return all().filter(function (e) { return !type || e.type === type; }); },
        getAllByRole: function (role, opts) {
          return all().filter(function (e) { return roleOf(e) === role && matches(nameOf(e), opts && opts.name); });
        },
        queryByRole: function (role, opts) { return api.getAllByRole(role, opts)[0] || null; },
        getByRole: function (role, opts) {
          return one(api.getAllByRole(role, opts), 'with role ' + role + (opts && opts.name ? ' named ' + opts.name : ''));
        },
        getAllByText: function (want) {
          var hit = all().filter(function (e) { return matches(textOf(e), want); });
          // The innermost element carrying the text, as in a browser query.
          return hit.filter(function (e) {
            return !hit.some(function (o) { if (o === e) return false; for (var u = o.parent; u; u = u.parent) if (u === e) return true; return false; });
          });
        },
        queryByText: function (want) { return api.getAllByText(want)[0] || null; },
        getByText: function (want) { return one(api.getAllByText(want), 'with text ' + want); },
        queryByTestId: function (id) { return all().find(function (e) { return e.props['data-testid'] === id; }) || null; },
        getByTestId: function (id) { return one(all().filter(function (e) { return e.props['data-testid'] === id; }), 'with test id ' + id); },
        getByLabelText: function (want) {
          return one(all().filter(function (e) {
            if (e.type === 'label') return false;
            var l = labelText(e);
            return l !== null && matches(l, want);
          }), 'labelled ' + want);
        },
        toJSON: function () { return renderer.toJSON(); },
        rerender: async function (el) { await act(function () { renderer.update(el); }); },
        unmount: async function () { await act(function () { renderer.unmount(); }); },
      };
      var rootText = function () {
        var flat = function (j) {
          if (j === null || j === undefined) return '';
          if (typeof j === 'string') return j;
          return Array.isArray(j) ? j.map(flat).join('') : flat(j.children);
        };
        return flat(renderer.toJSON());
      };
      api.text = function (el) { return el ? textOf(el) : rootText(); };
      return api;
    };

    var render = async function (element, options) {
      var renderer;
      await act(function () { renderer = TR.create(element, Object.assign({ unstable_isConcurrent: true }, options)); });
      mounted.push(renderer);
      return screen(renderer);
    };

    var event = function (type, target, more) {
      var e = Object.assign({ type: type, target: target, currentTarget: null, defaultPrevented: false, stopped: false,
        preventDefault: function () { e.defaultPrevented = true; }, stopPropagation: function () { e.stopped = true; },
        persist: function () {} }, more);
      return e;
    };
    var bubble = function (el, prop, e) {
      for (var node = el; node && !e.stopped; node = node.parent) {
        if (typeof node.type === 'string' && node.props[prop]) {
          e.currentTarget = node.props;
          node.props[prop](e);
        }
      }
    };
    var targetOf = function (el, more) {
      var p = el.props;
      return Object.assign({ value: p.value !== undefined ? p.value : p.defaultValue || '', checked: !!p.checked,
        name: p.name, type: p.type || (el.type === 'input' ? 'text' : el.type), id: p.id }, more);
    };
    var need = function (el) { if (!el || !el.props) throw new Error('that element is not on the screen'); return el; };
    var formOf = function (el) { for (var n = el; n; n = n.parent) if (n.type === 'form') return n; return null; };

    var submit = async function (form) {
      need(form);
      var e = event('submit', form.props);
      await act(function () { bubble(form, 'onSubmit', e); });
      return e;
    };
    var click = async function (el) {
      need(el);
      if (el.props.disabled) return null;
      var toggles = el.type === 'input' && (el.props.type === 'checkbox' || el.props.type === 'radio');
      var target = targetOf(el, toggles ? { checked: el.props.type === 'radio' ? true : !el.props.checked } : {});
      var e = event('click', target, { button: 0 });
      var form = formOf(el);
      var submits = form && ((el.type === 'button' && (el.props.type || 'submit') === 'submit') || (el.type === 'input' && el.props.type === 'submit'));
      await act(function () {
        bubble(el, 'onClick', e);
        if (toggles && !e.defaultPrevented) bubble(el, 'onChange', event('change', target));
      });
      if (submits && !e.defaultPrevented) await submit(form);
      return e;
    };
    var change = async function (el, value) {
      need(el);
      var target = targetOf(el, typeof value === 'boolean' ? { checked: value } : { value: String(value) });
      await act(function () { bubble(el, 'onChange', event('change', target)); });
    };
    var fire = async function (el, prop, more) {
      need(el);
      var e = event(prop.slice(2).toLowerCase(), targetOf(el), more);
      await act(function () { bubble(el, prop, e); });
      return e;
    };
    var waitFor = async function (check, ms) {
      var end = Date.now() + (ms || 1500), last;
      for (;;) {
        try { return check(); } catch (err) { last = err; }
        if (Date.now() > end) throw last;
        await act(function () { return new Promise(function (r) { timers.setTimeout(r, 10); }); });
      }
    };

    return {
      modules: { react: React, 'react/jsx-runtime': vendor.jsx },
      helpers: { render: render, act: act, click: click, change: change, submit: submit, fire: fire, waitFor: waitFor,
        wait: function (ms) { return act(function () { return new Promise(function (r) { timers.setTimeout(r, ms || 0); }); }); } },
      cleanup: function () {
        mounted.splice(0).forEach(function (r) { React.act(function () { r.unmount(); }); });
      },
    };
  };
})(globalThis);
