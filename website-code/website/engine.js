// Runs the Python program away from the page, so the map stays quick while it reads.
const PYODIDE = 'https://cdn.jsdelivr.net/pyodide/v314.0.8/full/';
let py, engine;
const bytes = async r => { if (!r.ok) throw Error('Part of the website did not load: ' + r.url); return new Uint8Array(await r.arrayBuffer()) };
async function gunzip(r) { if (!r.ok) throw Error('Part of the website did not load: ' + r.url); return new Uint8Array(await new Response(r.body.pipeThrough(new DecompressionStream('gzip'))).arrayBuffer()) }

const can = {
  async start(data) {
    const { loadPyodide } = await import(PYODIDE + 'pyodide.mjs');
    let files, base;
    [py, files, base] = await Promise.all([loadPyodide({ indexURL: PYODIDE }), fetch('program.json').then(r => r.json()), fetch('places.bin').then(gunzip)]);
    for (const [name, text] of Object.entries(files)) {
      const path = '/app/' + name; py.FS.mkdirTree(path.slice(0, path.lastIndexOf('/'))); py.FS.writeFile(path, text);
    }
    py.FS.writeFile('/base.db', base);
    py.runPython('import sys; sys.path.insert(0, "/app")');
    engine = py.pyimport('engine');
    engine.start(data || null);
  },
  bring(data, lists) { const r = engine.bring(data, lists), out = { packed: r.get(0).toJs(), images: r.get(1) }; r.destroy(); return out },
  save() { const r = engine.save(), out = r.toJs(); r.destroy(); return out },
  file(path) { return py.FS.readFile(path) }
};
let line = Promise.resolve();
onmessage = ({ data: { id, what, args } }) => {
  line = line.then(async () => {
    try { postMessage({ id, ok: await (can[what] ? can[what](...args) : engine[what](...args)) }) }
    catch (e) { postMessage({ id, error: String(e.message || e).trim().split('\n').pop() }) }
  });
};