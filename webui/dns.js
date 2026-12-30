  (() => {
    'use strict';
    const $ = (id) => document.getElementById(id);

    /* Tabs */
    const tabs = [$('tab-config'), $('tab-dns')];
    function selectTab(tab, focus) {
      for (const t of tabs) {
        const on = t === tab;
        t.setAttribute('aria-selected', on);
        t.tabIndex = on ? 0 : -1;
        $(t.getAttribute('aria-controls')).hidden = !on;
      }
      if (focus) tab.focus();
      history.replaceState(null, '', tab.id === 'tab-dns' ? '#dns' : location.pathname + location.search);
    }
    tabs.forEach((tab, i) => {
      tab.addEventListener('click', () => selectTab(tab));
      tab.addEventListener('keydown', (e) => {
        const next = { ArrowLeft: i - 1, ArrowRight: i + 1, Home: 0, End: tabs.length - 1 }[e.key];
        if (next === undefined) return;
        e.preventDefault();
        selectTab(tabs[(next + tabs.length) % tabs.length], true);
      });
    });
    if (location.hash === '#dns') selectTab(tabs[1]);

    /* DNS editor. Edits stay in `lists` until saved; each entry is
       { value, state } where state is 'saved', 'added' or 'removed'. */
    const PROVIDERS = {
      Cloudflare: ['1.1.1.1', '1.0.0.1'],
      Google: ['8.8.8.8', '8.8.4.4'],
      Quad9: ['9.9.9.9', '149.112.112.112'],
      'Control D': ['76.76.2.0', '76.76.10.0'],
      AdGuard: ['94.140.14.14', '94.140.15.15'],
      OpenDNS: ['208.67.222.222', '208.67.220.220'],
    };
    const EMPTY = {
      blocked: 'No domains are blocked.',
      exceptions: 'No exceptions.',
      redirects: 'No redirects.',
      upstreams: 'No upstream servers. Add one so other queries can resolve.',
    };
    const FILTER_FROM = 8;
    const lists = { blocked: [], exceptions: [], redirects: [], upstreams: [] };
    let savedRaw = '';
    let view = 'rules';
    let busy = false;

    const sectionOf = (key) => document.querySelector(`.rules[data-list="${key}"]`);
    const active = (key) => lists[key].filter((e) => e.state !== 'removed').map((e) => e.value);
    const ruleChanges = () => Object.values(lists).flat().filter((e) => e.state !== 'saved').length;
    const isDirty = () => ruleChanges() > 0 || $('dns-raw-text').value !== savedRaw;
    const parentOf = (domain, candidates) =>
      candidates.filter((c) => domain === c || domain.endsWith('.' + c)).sort((a, b) => b.length - a.length)[0];
    const providerOf = (ip) => Object.keys(PROVIDERS).find((name) => PROVIDERS[name].includes(ip));

    function el(tag, className, text) {
      const node = document.createElement(tag);
      if (className) node.className = className;
      if (text) node.textContent = text;
      return node;
    }

    /* Accepts pasted URLs and wildcards: https://*.example.com/x -> example.com */
    function parseDomain(input) {
      const host = input.trim().replace(/^[a-z][a-z\d+.-]*:\/\//i, '').replace(/[/?#:].*$/, '').replace(/^\*?\./, '').replace(/\.$/, '');
      let ascii;
      try { ascii = new URL('http://' + host).hostname; } catch { return null; }
      const valid = ascii.length <= 253 && /^([a-z\d_]([a-z\d_-]{0,61}[a-z\d_])?\.)*[a-z\d]([a-z\d-]{0,61}[a-z\d])?$/.test(ascii);
      return valid && !/^[\d.]+$/.test(ascii) ? ascii : null;
    }
    /* IPv4 or IPv6, with dnsmasq's optional #port */
    function parseServer(input) {
      const [ip, port, extra] = input.trim().split('#');
      if (extra !== undefined || (port !== undefined && !(/^\d{1,5}$/.test(port) && +port > 0 && +port < 65536))) return null;
      const v4 = /^(25[0-5]|2[0-4]\d|1\d\d|[1-9]?\d)(\.(25[0-5]|2[0-4]\d|1\d\d|[1-9]?\d)){3}$/.test(ip);
      let v6 = false;
      if (!v4 && /^[\da-f:.]+$/i.test(ip) && ip.includes(':')) {
        try { v6 = Boolean(new URL(`http://[${ip}]`)); } catch { /* not an address */ }
      }
      return v4 || v6 ? input.trim().toLowerCase() : null;
    }

    /* What a rule does in relation to the other rules */
    const ruleDescs = {};
    const redirectIPs = {};
    function describe(key, value) {
      if (key === 'redirects') {
        const ip = redirectIPs[value] || '127.0.0.1';
        const desc = ruleDescs[value];
        return desc ? `→ ${ip} — ${desc}` : `→ ${ip}`;
      }
      if (ruleDescs[value]) return ruleDescs[value];
      if (key === 'upstreams') return providerOf(value) || '';
      if (key === 'exceptions') {
        const parent = parentOf(value, active('blocked'));
        return parent ? `Overrides ${parent}` : 'No blocked parent in this list';
      }
      const parent = parentOf(value, active('blocked').filter((d) => d !== value));
      return parent ? `Already covered by ${parent}` : '';
    }

    function moveEntry(fromKey, entry, toKey) {
      if (!toKey) toKey = fromKey === 'blocked' ? 'exceptions' : 'blocked';
      const idx = lists[fromKey].indexOf(entry);
      if (idx >= 0) lists[fromKey].splice(idx, 1);
      const existing = lists[toKey].find((e) => e.value === entry.value);
      if (existing) { existing.state = existing.state === 'removed' ? 'saved' : existing.state; }
      else { lists[toKey].unshift({ value: entry.value, state: 'added' }); }
      render();
    }

    function render() {
      const query = $('dns-filter').value.trim().toLowerCase();
      $('dns-filter').hidden = !query && lists.blocked.length + lists.exceptions.length <= FILTER_FROM;

      for (const key of Object.keys(lists)) {
        const section = sectionOf(key);
        const ul = section.querySelector('ul');
        section.querySelector('.count').textContent = active(key).length;
        const shown = lists[key].filter((e) => key === 'upstreams' || e.value.includes(query));
        ul.replaceChildren(...shown.map((entry) => {
          const removed = entry.state === 'removed';
          const li = el('li', entry.state);
          const text = el('div', 'rule');
          text.append(el(removed ? 's' : 'span', 'rule-value', entry.value));
          const note = removed ? 'Removed when you save' : describe(key, entry.value);
          if (note) text.append(el('span', 'rule-note', note));
          li.append(text);
          if (entry.state === 'added') li.append(el('span', 'new', 'New'));
          const actions = el('span', 'rule-actions');
          if (key !== 'upstreams' && !removed) {
            if (key === 'redirects') {
              const allowBtn = el('button', 'quiet move');
              allowBtn.type = 'button';
              allowBtn.textContent = '→ Allow';
              allowBtn.addEventListener('click', () => moveEntry(key, entry, 'exceptions'));
              actions.append(allowBtn);
              const blockBtn = el('button', 'quiet move');
              blockBtn.type = 'button';
              blockBtn.textContent = '→ Block';
              blockBtn.addEventListener('click', () => moveEntry(key, entry, 'blocked'));
              actions.append(blockBtn);
            } else {
              const moveBtn = el('button', 'quiet move');
              moveBtn.type = 'button';
              moveBtn.textContent = key === 'blocked' ? '→ Allow' : '→ Block';
              moveBtn.addEventListener('click', () => moveEntry(key, entry));
              actions.append(moveBtn);
            }
          }
          /* Remove / Undo button */
          const rmBtn = el('button', 'quiet');
          rmBtn.type = 'button';
          rmBtn.innerHTML = removed ? 'Undo' : '✕';
          rmBtn.title = removed ? 'Keep this rule' : 'Remove';
          rmBtn.setAttribute('aria-label', `${removed ? 'Keep' : 'Remove'} ${entry.value}`);
          rmBtn.addEventListener('click', () => toggle(key, entry));
          actions.append(rmBtn);
          li.append(actions);
          return li;
        }));
        if (!shown.length) ul.append(el('li', 'empty', lists[key].length ? 'No matches.' : EMPTY[key]));
      }
      renderFoot();
    }

    function renderFoot(message, isError) {
      const raw = view === 'raw';
      const count = ruleChanges();
      const dirty = isDirty();
      $('dns-save').textContent = raw ? 'Save raw config' : 'Save DNS rules';
      $('dns-save').disabled = busy || !dirty;
      $('dns-discard').hidden = !dirty;
      $('dns-discard').disabled = busy;
      $('dns-tab-note').hidden = !dirty;
      $('dns-message').classList.toggle('errors', Boolean(isError));
      $('dns-message').textContent = message
        || (raw ? (dirty ? 'You have unsaved edits.' : 'Saving replaces the whole file with this text.')
          : count ? `${count} unsaved ${count === 1 ? 'change' : 'changes'}. Saving rewrites dnsmasq.conf from these rules.`
            : 'No unsaved changes.');
    }

    function toggle(key, entry) {
      const index = lists[key].indexOf(entry);
      if (entry.state === 'added') lists[key].splice(index, 1);
      else entry.state = entry.state === 'removed' ? 'saved' : 'removed';
      render();
      /* The button was rebuilt, so put keyboard focus back near it. */
      const buttons = sectionOf(key).querySelectorAll('li button');
      const same = [...buttons].find((b) => b.getAttribute('aria-label').endsWith(' ' + entry.value));
      (same || buttons[Math.min(index, buttons.length - 1)] || sectionOf(key).querySelector('.add input')).focus();
    }

    function add(key, text) {
      const parse = key === 'upstreams' ? parseServer : parseDomain;
      const added = [], repeated = [], invalid = [];
      for (const part of text.split(/[\s,]+/).filter(Boolean)) {
        const value = parse(part);
        const existing = value && lists[key].find((e) => e.value === value);
        if (!value) invalid.push(part);
        else if (existing && existing.state === 'removed') { existing.state = 'saved'; added.push(value); }
        else if (existing) repeated.push(value);
        else {
          /* New domains go on top where you can see them; upstream order can matter, so those go last. */
          lists[key][key === 'upstreams' ? 'push' : 'unshift']({ value, state: 'added' });
          added.push(value);
        }
      }
      return { added, repeated, invalid };
    }

    for (const key of Object.keys(lists)) {
      const section = sectionOf(key);
      const form = section.querySelector('.add');
      const input = form.querySelector('input');
      const note = section.querySelector('.add-note');
      const clear = () => { note.hidden = true; input.removeAttribute('aria-invalid'); };
      input.addEventListener('input', clear);
      form.addEventListener('submit', (e) => {
        e.preventDefault();
        clear();
        if (busy) return;
        if (!input.value.trim()) { input.focus(); return; }
        // For redirects, also capture the IP input
        if (key === 'redirects') {
          const ipInput = form.querySelector('.redirect-ip');
          const ip = (ipInput && ipInput.value.trim()) || '127.0.0.1';
          if (!/^(\d{1,3}\.){3}\d{1,3}$/.test(ip) || ip.split('.').some(o => +o > 255)) {
            note.textContent = `${ip} isn't a valid IPv4 address.`;
            note.hidden = false;
            if (ipInput) ipInput.setAttribute('aria-invalid', 'true');
            if (ipInput) ipInput.focus();
            return;
          }
          const domain = parseDomain(input.value.trim());
          if (!domain) {
            note.textContent = `${input.value} isn't a valid domain.`;
            note.hidden = false;
            input.setAttribute('aria-invalid', 'true');
          } else {
            redirectIPs[domain] = ip;
            lists[key].unshift({ value: domain, state: 'added' });
            input.value = '';
            if (ipInput) ipInput.value = '';
            $('dns-filter').value = '';
            render();
          }
          input.focus();
          return;
        }
        const { added, repeated, invalid } = add(key, input.value);
        const problems = [];
        if (invalid.length) {
          problems.push(`${invalid.join(', ')} isn't a valid ${key === 'upstreams' ? 'IP address' : 'domain'}.`);
          input.setAttribute('aria-invalid', 'true');
        }
        if (repeated.length) problems.push(`${repeated.join(', ')} is already in this list.`);
        note.textContent = problems.join(' ');
        note.hidden = !problems.length;
        input.value = invalid.join(' ');
        if (added.length) $('dns-filter').value = '';
        if ($('dns-preset').form === form) $('dns-preset').value = '';
        render();
        input.focus();
      });
    }

    for (const [name, ips] of Object.entries(PROVIDERS)) {
      const group = el('optgroup');
      group.label = name;
      ips.forEach((ip) => group.append(new Option(`${name} ${ip}`, ip)));
      $('dns-preset').append(group);
    }
    $('dns-preset').addEventListener('change', (e) => {
      const input = e.target.form.querySelector('input');
      input.value = e.target.value;
      input.dispatchEvent(new Event('input'));
    });

    function setView(next) {
      if (next === view || busy) return;
      if (isDirty()) {
        renderFoot(`Save or discard your changes before opening ${next === 'raw' ? 'the raw config' : 'the rules'}.`, true);
        return;
      }
      view = next;
      showView();
      renderFoot();
    }
    function showView() {
      $('dns-rules').hidden = view !== 'rules';
      $('dns-raw').hidden = view !== 'raw';
      $('dns-view-rules').setAttribute('aria-pressed', view === 'rules');
      $('dns-view-raw').setAttribute('aria-pressed', view === 'raw');
    }
    $('dns-view-rules').addEventListener('click', () => setView('rules'));
    $('dns-view-raw').addEventListener('click', () => setView('raw'));
    $('dns-raw-text').addEventListener('input', () => renderFoot());
    $('dns-filter').addEventListener('input', render);

    async function request(options) {
      const res = await fetch('/api/dns/config', options);
      const body = await res.text();
      let data = null;
      try { data = JSON.parse(body); } catch { /* plain-text response */ }
      if (!res.ok) throw new Error((data && data.error) || body.trim().slice(0, 200) || `the server returned ${res.status}`);
      return data;
    }

    function accept(data) {
      const structured = (data && data.structured) || {};
      const descs = (data && data.descriptions) || {};
      Object.assign(ruleDescs, descs);
      for (const key of Object.keys(lists)) {
        const items = structured[key] || [];
        if (key === 'redirects') {
          lists[key] = items.map((r) => {
            const domain = typeof r === 'object' ? r.domain : r;
            const ip = typeof r === 'object' ? r.ip : '127.0.0.1';
            redirectIPs[domain] = ip;
            return { value: domain, state: 'saved' };
          });
        } else {
          lists[key] = items.map((value) => ({ value, state: 'saved' }));
        }
      }
      const area = $('dns-raw-text');
      area.value = (data && data.raw) || '';
      savedRaw = area.value;
    }

    async function load() {
      $('dns-load').hidden = false;
      $('dns-load').textContent = 'Loading DNS rules…';
      $('dns-retry').hidden = true;
      try {
        accept(await request());
      } catch (err) {
        $('dns-load').textContent = `Couldn't load the DNS rules: ${err.message}.`;
        $('dns-retry').hidden = false;
        return;
      }
      $('dns-load').hidden = true;
      $('dns-foot').hidden = false;
      document.querySelector('.segmented').classList.add('ready');
      showView();
      render();
    }
    $('dns-retry').addEventListener('click', load);

    function lock(on) {
      busy = on;
      $('dns-rules').inert = on;
      $('dns-raw-text').readOnly = on;
    }

    $('dns-save').addEventListener('click', async () => {
      const payload = view === 'raw'
        ? { mode: 'raw', raw: $('dns-raw-text').value }
        : { mode: 'structured', structured: {
            upstreams: active('upstreams'),
            blocked: active('blocked'),
            exceptions: active('exceptions'),
            redirects: active('redirects').map((d) => ({ domain: d, ip: redirectIPs[d] || '127.0.0.1' })),
          }, descriptions: ruleDescs };
      lock(true);
      renderFoot('Saving…');
      try {
        await request({ method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify(payload) });
      } catch (err) {
        lock(false);
        renderFoot(`Couldn't save: ${err.message}. Your changes are still here.`, true);
        return;
      }
      /* Saved. Reload so both views show what the server wrote. */
      try {
        accept(await request());
        lock(false);
        render();
        renderFoot(view === 'raw' ? 'Raw config saved.' : 'DNS rules saved.');
      } catch {
        lock(false);
        renderFoot("Saved, but the updated rules couldn't be loaded. Reload the page before editing again.", true);
      }
    });

    $('dns-discard').addEventListener('click', () => {
      for (const key of Object.keys(lists)) {
        lists[key] = lists[key].filter((e) => e.state !== 'added').map((e) => ({ value: e.value, state: 'saved' }));
      }
      $('dns-raw-text').value = savedRaw;
      render();
      renderFoot('Changes discarded.');
    });

    window.addEventListener('beforeunload', (e) => { if (isDirty()) e.preventDefault(); });
    load();
  })();
