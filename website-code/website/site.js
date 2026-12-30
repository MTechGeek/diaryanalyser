// Signing in, sealing and opening what is stored, and reading pictures. All of it happens in this browser.
(() => {
  const TESS = 'https://cdn.jsdelivr.net/npm/tesseract.js@7.0.0/dist/tesseract.min.js', PDF = 'https://cdn.jsdelivr.net/npm/pdfjs-dist@6.5.438/build/';
  const text = new TextEncoder(), PART = 900000;
  const b64 = u => { let s = ''; for (let i = 0; i < u.length; i += 32768) s += String.fromCharCode(...u.subarray(i, i + 32768)); return btoa(s) };
  const un64 = s => Uint8Array.from(atob(s), c => c.charCodeAt(0));
  const make = (tag, words, more) => { const e = document.createElement(tag); if (words) e.textContent = words; return Object.assign(e, more) };
  let key, pass, saved = null, unsaved = false; // saved: which version of the map this browser is working from

  // ---------- the store ----------
  async function ask(path, body, method) {
    let r;
    try { r = await fetch('/store/' + path, { method: method || (body === undefined ? 'GET' : 'POST'), headers: { 'X-Diary': '1', ...(pass ? { 'X-Diary-Pass': pass } : {}) }, body: body === undefined || typeof body == 'string' ? body : JSON.stringify(body) }) }
    catch (e) { throw Object.assign(Error('Cannot reach the website. Check that you are online'), { again: true }) }
    if (r.ok) return r;
    let j = {}; try { j = await r.json() } catch (e) { } // Netlify's own sign-in page, not the store, answers when its sign-in has run out
    if (r.status == 401 && !j.error) j.error = 'Netlify has signed you out. Open this website in a new tab to sign in again, then come back and try again';
    throw Object.assign(Error(j.error || (r.status == 404 ? 'The storage part of the website is not running. See step 3 of the setup steps' : 'The website answered with error ' + r.status)), { status: r.status, again: r.status >= 500 });
  }
  async function tryAsk(...a) { for (let go = 0; ; go++) try { return await ask(...a) } catch (e) { if (!e.again || go > 2) throw e; await new Promise(ok => setTimeout(ok, [1000, 4000, 10000][go])) } }
  // Each box is sealed together with its own name, so the host cannot swap one for another.
  async function seal(name, data) { const iv = crypto.getRandomValues(new Uint8Array(12)), body = new Uint8Array(await crypto.subtle.encrypt({ name: 'AES-GCM', iv, additionalData: text.encode(name) }, key, data)), all = new Uint8Array(12 + body.length); all.set(iv); all.set(body, 12); return b64(all) }
  async function unseal(name, words) { const all = un64(words); return new Uint8Array(await crypto.subtle.decrypt({ name: 'AES-GCM', iv: all.subarray(0, 12), additionalData: text.encode(name) }, key, all.subarray(12))) }
  async function put(name, data, was) {
    const sealed = await seal(name, data), version = crypto.randomUUID(), parts = Math.ceil(sealed.length / PART);
    for (let i = 0; i < parts; i++) await tryAsk(`part/${name}/${version}/${i}`, sealed.slice(i * PART, (i + 1) * PART), 'PUT');
    await tryAsk('keep', { name, version, parts, was });
    return { name, version, parts };
  }
  async function get(item) {
    let all = '';
    for (let i = 0; i < item.parts; i++) all += await (await tryAsk(`part/${item.name}/${item.version}/${i}`)).text();
    return unseal(item.name, all);
  }

  // ---------- the password ----------
  async function derive(password, salt) { // 600,000 rounds makes guessing slow. One half opens the door, the other half opens the key
    const base = await crypto.subtle.importKey('raw', text.encode(password.normalize('NFKC')), 'PBKDF2', false, ['deriveBits']);
    const bits = new Uint8Array(await crypto.subtle.deriveBits({ name: 'PBKDF2', hash: 'SHA-256', salt: un64(salt), iterations: 600000 }, base, 512));
    return { door: b64(bits.slice(32)), wrap: await crypto.subtle.importKey('raw', bits.slice(0, 32), 'AES-GCM', false, ['wrapKey', 'unwrapKey']) };
  }
  async function firstTime(password) {
    const salt = b64(crypto.getRandomValues(new Uint8Array(16))), d = await derive(password, salt), iv = crypto.getRandomValues(new Uint8Array(12));
    const fresh = await crypto.subtle.generateKey({ name: 'AES-GCM', length: 256 }, true, ['encrypt', 'decrypt']);
    const lock = b64(iv) + '.' + b64(new Uint8Array(await crypto.subtle.wrapKey('raw', fresh, d.wrap, { name: 'AES-GCM', iv })));
    await ask('setup', { salt, lock, pass: d.door });
    await signIn(password, salt);
  }
  async function signIn(password, salt) {
    const d = await derive(password, salt); pass = d.door;
    try {
      const [iv, sealed] = (await (await ask('open', {})).json()).lock.split('.');
      key = await crypto.subtle.unwrapKey('raw', un64(sealed), d.wrap, { name: 'AES-GCM', iv: un64(iv) }, 'AES-GCM', false, ['encrypt', 'decrypt']);
    } catch (e) { pass = null; throw e }
  }
  // Staying signed in: the browser keeps a key that it can use but that nobody can copy out of it.
  const shelf = (mode, fn) => new Promise((ok, no) => { const o = indexedDB.open('diary', 1); o.onupgradeneeded = () => o.result.createObjectStore('k'); o.onerror = () => no(o.error); o.onsuccess = () => { const t = o.result.transaction('k', mode), r = fn(t.objectStore('k')); t.oncomplete = () => { o.result.close(); ok(r.result) }; t.onerror = () => no(t.error) } });

  function door(about) {
    return new Promise(done => {
      const box = make('dialog'), form = make('form'), one = make('input', '', { type: 'password', autocomplete: about.ready ? 'current-password' : 'new-password' }), two = make('input', '', { type: 'password', autocomplete: 'new-password' }),
        stay = make('input', '', { type: 'checkbox' }), go = make('button', about.ready ? 'Open my diary map' : 'Set password'), note = make('div', '', { className: 'warn' });
      const label = (words, input) => { const l = make('label', words); l.append(input); return l }, tick = make('label'); tick.append(stay, ' Stay signed in on this device');
      note.setAttribute('role', 'status'); box.id = 'door';
      form.append(make('h1', 'Diary map'), make('p', about.ready ? 'Enter your password.' : 'Choose a password. Four or more unrelated words is best, and at least 14 characters are needed. Everything is locked with it before it leaves this browser. Nobody can reset it, so write it down somewhere safe.'),
        label('Password', one), ...(about.ready ? [] : [label('Same password again', two)]), tick, go, note);
      form.onsubmit = async e => {
        e.preventDefault(); note.textContent = '';
        if (!about.ready && one.value.length < 14) return note.textContent = 'That is too short. Use at least 14 characters.';
        if (!about.ready && one.value != two.value) return note.textContent = 'The two passwords are not the same.';
        go.disabled = true; note.textContent = 'Checking';
        try {
          await (about.ready ? signIn(one.value, about.salt) : firstTime(one.value));
          if (stay.checked) await shelf('readwrite', s => s.put({ key, pass }, 'me')).catch(() => { });
          box.remove(); done();
        } catch (x) { note.textContent = x.message; go.disabled = false }
      };
      box.oncancel = e => e.preventDefault(); box.append(form); document.body.append(box); box.showModal();
    });
  }

  // ---------- the program ----------
  let worker, n = 0; const waiting = new Map();
  function run(what, ...args) {
    if (!worker) {
      worker = new Worker('engine.js', { type: 'module' });
      worker.onmessage = ({ data }) => { const w = waiting.get(data.id); waiting.delete(data.id); 'error' in data ? w[1](Error(data.error)) : w[0](data.ok) };
      worker.onerror = e => { for (const w of waiting.values()) w[1](Error('The program could not start: ' + (e.message || 'try reloading the page'))); waiting.clear() };
    }
    return new Promise((ok, no) => { waiting.set(++n, [ok, no]); worker.postMessage({ id: n, what, args }) });
  }
  const unsent = new Map(); // page pictures that have been read but not stored yet
  async function keepMap() {
    unsaved = true;
    try {
      for (const [name, shot] of unsent) { boxes.set(name, await put(name, shot)); unsent.delete(name) }
      saved = (await put('map', await run('save'), saved || '')).version;
    }
    catch (e) {
      if (e.status == 409) { unsaved = false; alert('The map was changed on another device, so your last change here was not kept. The page will now load the newer map.'); location.reload(); return new Promise(() => { }) }
      throw Error('Your change is on this page but is not saved yet: ' + e.message + '. Make any change to try again, and keep this page open.');
    }
    unsaved = false;
  }

  // ---------- reading pictures ----------
  const load = src => new Promise((ok, no) => document.head.append(make('script', '', { src, crossOrigin: 'anonymous', onload: ok, onerror: () => no(Error('The text reader could not be loaded')) })));
  let reader; // made once, on the first picture
  const eyes = () => reader = reader || load(TESS).then(() => Tesseract.createWorker('eng')).catch(e => { reader = null; throw e });
  const canvas = (w, h) => make('canvas', '', { width: Math.round(w), height: Math.round(h) });
  const jpeg = (c, q) => new Promise(ok => c.toBlob(async b => ok(new Uint8Array(await b.arrayBuffer())), 'image/jpeg', q));
  function sized(src, w, h, most, turn = 0) {
    const by = Math.min(3, most / Math.max(w, h)), side = turn % 2, c = canvas((side ? h : w) * by, (side ? w : h) * by), g = c.getContext('2d');
    g.fillStyle = '#fff'; g.fillRect(0, 0, c.width, c.height); g.translate(c.width / 2, c.height / 2); g.rotate(turn * Math.PI / 2); g.drawImage(src, -w * by / 2, -h * by / 2, w * by, h * by); c.by = by; return c;
  }
  async function readPicture(src, w, h, name, turn) {
    const kept = sized(src, w, h, Math.min(1800, Math.max(w, h))), big = sized(src, w, h, Math.max(w, h) < 1800 ? 2600 : Math.min(2600, Math.max(w, h))), see = await eyes();
    const look = async (c, mode) => { await see.setParameters({ tessedit_pageseg_mode: mode }); return (await see.recognize(c, {}, { text: false, tsv: true })).data.tsv };
    const tsv = await look(big, '3'), turns = [];
    if (turn && tsv.split('\n').filter(l => l[0] == '5' && l.split('\t')[11]?.trim()).length < 120) for (const t of [1, 2, 3]) turns.push(await look(sized(src, w, h, big.by * Math.max(w, h), t), '11'));
    return [{ image: name, tsv, turns, bigger: big.by }, await jpeg(kept, .72)];
  }
  let pdfjs;
  async function readPdf(data, name, out) {
    pdfjs = pdfjs || await import(PDF + 'pdf.min.mjs'); pdfjs.GlobalWorkerOptions.workerSrc = PDF + 'pdf.worker.min.mjs';
    const task = pdfjs.getDocument({ data, isEvalSupported: false }), doc = await task.promise, pages = [];
    for (let i = 1; i <= doc.numPages; i++) {
      const page = await doc.getPage(i), at = page.getViewport({ scale: 1 }), view = page.getViewport({ scale: 2200 / Math.max(at.width, at.height) }), c = canvas(view.width, view.height);
      await page.render({ canvas: c, canvasContext: c.getContext('2d'), viewport: view }).promise;
      const words = (await page.getTextContent()).items.map(t => (t.str || '') + (t.hasEOL ? '\n' : '')).join(''), file = `${name}-${i}.jpg`;
      if ((words.match(/\p{L}+/gu) || []).length >= 12) { pages.push({ image: file, text: words, words: [] }); out.set(file, await jpeg(sized(c, c.width, c.height, 1800), .72)) }
      else { const [p, shot] = await readPicture(c, c.width, c.height, file, false); pages.push(p); out.set(file, shot) }
      page.cleanup();
    }
    await task.destroy(); return pages;
  }
  async function readJob(job, data, out) {
    if (job.type == 'pdf') return { pages: await readPdf(data, job.preview, out) };
    let bmp;
    try { bmp = await createImageBitmap(new Blob([data])) } catch (e) { return { error: 'This browser cannot open this picture. If it is a HEIC photo from an iPhone, use Safari, or save it as JPG first' } }
    const name = job.preview + '-1.jpg', [page, shot] = await readPicture(bmp, bmp.width, bmp.height, name, job.turn); bmp.close(); out.set(name, shot); return { pages: [page] };
  }
  const job = { running: false, done: 0, total: 0, added: 0, problems: [], finished: false, run: 0, pages: [], gone: [] };
  let queue = [];
  async function readAll() {
    if (job.running) return; const files = queue; queue = [];
    Object.assign(job, { running: true, done: 0, total: files.length, added: 0, problems: [], pages: [] });
    try {
      for (let i = 0; i < files.length; i += 5) { // saved after every five, so little is lost if the page is closed
        const results = {}, out = new Map();
        for (const { f, where } of files.slice(i, i + 5)) {
          try {
            const data = new Uint8Array(await f.arrayBuffer()), s = JSON.parse(await run('stage', f.name, where, data));
            for (const j of s.jobs || []) try { results[j.id] = await readJob(j, j.from ? await run('file', j.from) : data.slice(), out) } catch (e) { results[j.id] = { error: e.name == 'PasswordException' ? 'The file has a password' : 'Could not be read: ' + e.message } }
          } catch (e) { job.problems.push(f.name + ': ' + e.message.replace(/^\w+Error: /, '')) }
          job.done++;
        }
        const r = JSON.parse(await run('read', JSON.stringify(results))), used = new Set(JSON.parse(await run('pictures')));
        for (const [name, shot] of out) if (used.has(name)) unsent.set(name, shot);
        await keepMap(); job.added += r.added; job.problems.push(...r.problems); job.pages.push(...r.pages);
      }
    } catch (e) { job.problems.push('Reading stopped: ' + e.message) }
    Object.assign(job, { running: false, finished: true, run: job.run + 1 });
    if (queue.length) readAll(); // added while the others were being read
  }

  // ---------- what the page asks for ----------
  const boxes = new Map(), shown = new Map();
  async function refresh() { boxes.clear(); for (const i of await (await tryAsk('list')).json()) boxes.set(i.name, i) }
  async function shotUrl(id) {
    const name = await run('picture_of', id); if (!name || !boxes.has(name)) throw Error('No picture');
    if (!shown.has(name)) { const p = get(boxes.get(name)).then(d => URL.createObjectURL(new Blob([d], { type: 'image/jpeg' }))); shown.set(name, p); p.catch(() => shown.delete(name)) }
    return shown.get(name);
  }
  const near = new IntersectionObserver(seen => { for (const s of seen) if (s.isIntersecting) { near.unobserve(s.target); fill(s.target) } }, { rootMargin: '400px' });
  const fill = i => { const id = i.dataset.page; shotUrl(id).then(u => { if (i.dataset.page == id) i.src = u }, () => { i.alt = 'Picture not available' }) };
  window.SITE = {
    shot(i, id) { i.dataset.page = id; i.removeAttribute('src'); i.id ? fill(i) : near.observe(i) },
    async add(f, where) { queue.push({ f, where }) }
  };
  const json = (o, status = 200) => new Response(typeof o == 'string' ? o : JSON.stringify(o), { status, headers: { 'Content-Type': 'application/json' } });
  const web = window.fetch.bind(window);
  window.fetch = async (path, o) => {
    if (typeof path != 'string' || !path.startsWith('/api/')) return web(path, o);
    await ready;
    if (path == '/api/all') return json(await run('everything'));
    if (path == '/api/job') return json(job);
    if (path == '/api/read') { readAll(); return json({}) }
    if (path.startsWith('/api/text/')) return json(await run('page_text', path.slice(10)));
    if (path == '/api/signout') { await shelf('readwrite', s => s.delete('me')).catch(() => { }); return json({}) }
    if (job.running) return json({ error: 'Files are being read. Try again when that has finished' }, 400);
    const r = JSON.parse(await run('change', path, o.body)); if (r.error) return json({ error: r.error }, 400);
    try { await keepMap(); if (r.gone.length) { await tryAsk('drop', { names: r.gone }); for (const n of r.gone) { boxes.delete(n); shown.delete(n); unsent.delete(n) } } } catch (e) { return json({ error: e.message }, 500) }
    return json(r.ok);
  };
  addEventListener('beforeunload', e => { if (unsaved || job.running) e.preventDefault() });

  // ---------- bringing the map over from the PC ----------
  async function bring(files, tell) {
    const at = f => f.webkitRelativePath.split('/').slice(1).join('/'), byName = new Map([...files].map(f => [at(f), f])), db = byName.get('diary.db');
    if (!db) throw Error('That folder has no diary.db in it. Choose the folder called diary-map');
    if (byName.get('diary.db-journal')?.size) throw Error('The diary map on this computer is saving something. Close its window, then try again');
    if (saved && !confirm('Replace the map on this website with the one from this computer? Changes you made on the website will be lost.')) return false;
    const lists = {}; for (const n of ['names.txt', 'skills.txt', 'culture.txt', 'food.txt', 'places/my-trails.csv']) if (byName.has(n)) lists[n] = (await byName.get(n).text()).replace(/^\ufeff/, '');
    tell('Opening the map'); const { packed, images } = await run('bring', new Uint8Array(await db.arrayBuffer()), JSON.stringify(lists)), names = JSON.parse(images);
    let done = 0, missing = 0;
    for (const name of names) {
      tell(`Locking and sending picture ${++done} of ${names.length}. Keep this page open`);
      if (boxes.has(name)) continue; // already sent, so a transfer that stopped carries on from there
      const f = byName.get('previews/' + name); if (!f) { missing++; continue }
      const bmp = await createImageBitmap(f); await put(name, await jpeg(sized(bmp, bmp.width, bmp.height, Math.min(1800, Math.max(bmp.width, bmp.height))), .72)); bmp.close();
    }
    tell('Sending the map'); saved = (await put('map', packed, saved || '')).version;
    const old = [...boxes.keys()].filter(n => n != 'map' && !names.includes(n)); for (let i = 0; i < old.length; i += 100) await tryAsk('drop', { names: old.slice(i, i + 100) });
    alert(`Your map is on the website now.${missing ? ` ${missing} pictures were not in the folder.` : ''}`); return true;
  }
  function dress() { // small changes to the page that only the website needs
    const q = id => document.getElementById(id), tell = t => { q('msg').textContent = t };
    q('read').hidden = true; q('folder').hidden = true; q('folder').parentElement.firstChild.textContent = 'New files are read here in your browser, five at a time, and saved as they are done.'; q('fwhere').append(make('option', 'Typed text'));
    const more = make('details'), pick = make('input', '', { type: 'file', webkitdirectory: true }), label = make('label', 'Bring in the map from this computer', { className: 'file' }), copy = make('button', 'Download a copy of my map');
    label.append(pick); more.append(make('summary', 'Move or copy the map'), make('div', 'Choose the folder called diary-map. Everything in it is locked in this browser before it is sent.', { className: 'muted' }), label, ' ', copy); q('add').before(more);
    pick.onchange = async () => { const files = pick.files; if (!files.length) return; pick.disabled = true; try { if (await bring(files, tell)) location.reload() } catch (e) { tell(e.message) } pick.value = ''; pick.disabled = false };
    copy.onclick = async () => { const u = URL.createObjectURL(new Blob([await run('file', '/diary.db')])), a = make('a', '', { href: u, download: 'diary.db' }); a.click(); setTimeout(() => URL.revokeObjectURL(u), 60000) };
  }

  const ready = (async () => {
    dress(); let me = await shelf('readonly', s => s.get('me')).catch(() => null);
    if (me) { ({ key, pass } = me); try { await ask('open', {}) } catch (e) { if (e.status != 401) throw e; me = key = pass = null } }
    if (!me) await door(await (await ask('about')).json());
    document.getElementById('msg').textContent = 'Opening your map. The first time takes longer';
    await refresh(); const map = boxes.get('map'); saved = map ? map.version : null;
    await run('start', map ? await get(map) : null);
    document.getElementById('msg').textContent = '';
    // Pictures left behind when a page was closed part way. Newer ones may belong to another device that is still sending.
    const used = new Set(JSON.parse(await run('pictures'))), left = [...boxes.values()].filter(b => b.name != 'map' && !used.has(b.name) && Date.now() - b.at > 864e5).map(b => b.name);
    if (left.length) ask('drop', { names: left.slice(0, 200) }).catch(() => { });
  })();
  ready.catch(e => { document.getElementById('msg').textContent = 'Could not open the diary: ' + e.message });
})();