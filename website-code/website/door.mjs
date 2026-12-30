// The only part that runs at the host. It keeps sealed boxes: everything is encrypted in the browser first,
// so nothing kept here can be read without the password. `box` is Netlify Blobs, or a stand-in when testing.
export const HEADERS = {
  "Content-Security-Policy": "default-src 'none'; script-src 'self' 'wasm-unsafe-eval' blob: https://unpkg.com https://cdn.jsdelivr.net; worker-src 'self' blob:; style-src 'self' 'unsafe-inline' https://unpkg.com; img-src 'self' data: blob: https://tile.openstreetmap.org; connect-src 'self' blob: https://cdn.jsdelivr.net; form-action 'none'; base-uri 'none'; frame-ancestors 'none'",
  "Referrer-Policy": "strict-origin-when-cross-origin",
  "X-Content-Type-Options": "nosniff",
  "X-Frame-Options": "DENY",
  "X-Robots-Tag": "noindex, nofollow"
};
const MAX_PART = 1000000, NAME = /^[\w.-]{1,120}$/, WAIT = 900000, TRIES = 10;
const LATER = "Too many wrong passwords. Wait 15 minutes, then try again";

const answer = (body, status = 200) => new Response(JSON.stringify(body), { status, headers: { "Content-Type": "application/json", "Cache-Control": "no-store", "X-Content-Type-Options": "nosniff" } });
const digest = async text => [...new Uint8Array(await crypto.subtle.digest("SHA-256", new TextEncoder().encode(text)))].map(b => b.toString(16).padStart(2, "0")).join("");
const keys = async (box, prefix) => (await box.list({ prefix })).blobs.map(b => b.key);
const json = async (box, key) => { const r = await box.getWithMetadata(key, { type: "text" }); return r ? { ...JSON.parse(r.data), etag: r.etag } : null };
const clear = (box, list) => Promise.all(list.map(k => box.delete(k)));

// Counts a wrong password. Two at the same moment must both count, so it only writes over what it has just read.
async function wrong(box, key, now) {
  for (let go = 0; go < 6; go++) {
    const was = await json(box, key), fresh = !was || was.since < now - WAIT, n = fresh ? 1 : was.n + 1;
    const r = await box.set(key, JSON.stringify({ n, since: fresh ? now : was.since }), was ? { onlyIfMatch: was.etag } : { onlyIfNew: true });
    if (r.modified) return n;
  }
  await box.set(key, JSON.stringify({ n: TRIES + 1, since: now })); // many at once is not somebody typing
  return TRIES + 1;
}

async function store(request, box, path, ip) {
  const now = Date.now(), post = request.method === "POST";
  // Another website cannot send this header here without the browser asking first, and it is never allowed.
  if (request.headers.get("X-Diary") !== "1") return answer({ error: "Not understood" }, 400);
  const door = await json(box, "door");

  if (path === "about") return answer(door ? { ready: true, salt: door.salt } : { ready: false });
  if (path === "setup" && post) { // the first password. It cannot be set again
    const b = await request.json();
    if (![b.salt, b.lock, b.pass].every(v => typeof v === "string" && v.length > 10 && v.length < 500)) return answer({ error: "Not understood" }, 400);
    const r = await box.set("door", JSON.stringify({ salt: b.salt, lock: b.lock, pass: await digest(b.pass) }), { onlyIfNew: true });
    return r.modified ? answer({}) : answer({ error: "This site already has a password" }, 409);
  }

  const given = request.headers.get("X-Diary-Pass") || "";
  if (!door || !given) return answer({ error: "Please sign in" }, 401);
  // The right password does not get past a block that wrong ones have caused, so guessing cannot carry on during one.
  const who = "wrong/" + await digest(ip + door.salt), count = await json(box, who);
  if (count && count.n > TRIES && count.since >= now - WAIT) return answer({ error: LATER }, 429);
  if (await digest(given) !== door.pass)
    return await wrong(box, who, now) > TRIES ? answer({ error: LATER }, 429) : answer({ error: "That password is not right" }, 401);
  if (path === "open") return answer({ lock: door.lock });

  // Pictures carry their details in the key, so one listing finds them all. The map is one entry that is only
  // replaced when it is still the version the browser started from.
  const items = async prefix => (await keys(box, prefix)).map(key => { const [, name, version, parts, at] = key.split("/"); return { key, name, version, parts: +parts, at: +at } }).sort((a, b) => a.at - b.at);
  if (path === "list") {
    const all = new Map((await items("item/")).map(({ key, ...i }) => [i.name, i])), map = await json(box, "map");
    if (map) all.set("map", { name: "map", version: map.version, parts: map.parts, at: map.at });
    return answer([...all.values()]);
  }

  const m = path.match(/^part\/([\w.-]+)\/([\w-]+)\/(\d{1,4})$/);
  if (m && request.method === "GET") {
    const body = await box.get(path, { type: "text" });
    return body == null ? answer({ error: "Not found" }, 404) : new Response(body, { headers: { "Content-Type": "text/plain", "Cache-Control": "no-store", "X-Content-Type-Options": "nosniff" } });
  }
  if (m && request.method === "PUT" && NAME.test(m[1]) && NAME.test(m[2])) {
    if (+(request.headers.get("Content-Length") || 0) > MAX_PART) return answer({ error: "Too large" }, 413);
    const body = await request.text();
    if (!body || body.length > MAX_PART) return answer({ error: "Too large" }, 413);
    await box.set(path, body);
    return answer({});
  }
  if (path === "keep" && post) { // all the parts have arrived, so this becomes the current version, unless another device got there first
    const b = await request.json();
    if (!NAME.test(b.name) || !NAME.test(b.version) || (b.name === "map") !== (typeof b.was === "string")) return answer({ error: "Not understood" }, 400);
    const was = b.name === "map" ? await json(box, "map") : null;
    if (was && was.version === b.version) return answer({}); // the answer to an earlier try got lost
    const have = await keys(box, `part/${b.name}/${b.version}/`);
    if (!have.length || have.length !== b.parts) return answer({ error: "Not all of it arrived" }, 400);
    if (b.name === "map") {
      const kept = (was ? was.version : "") === b.was && (await box.set("map", JSON.stringify({ version: b.version, parts: b.parts, at: now }), was ? { onlyIfMatch: was.etag } : { onlyIfNew: true })).modified;
      if (!kept) { await clear(box, have); return answer({ error: "changed" }, 409); }
      if (was) await clear(box, await keys(box, `part/map/${was.version}/`));
    } else {
      const old = (await items(`item/${b.name}/`)).filter(i => i.version !== b.version);
      await box.set(`item/${b.name}/${b.version}/${b.parts}/${now}`, "1");
      await clear(box, old.map(i => i.key));
      for (const i of old) await clear(box, await keys(box, `part/${b.name}/${i.version}/`));
    }
    return answer({});
  }
  if (path === "drop" && post) {
    const names = (await request.json()).names.slice(0, 200).map(String).filter(n => NAME.test(n) && n !== "map");
    for (let i = 0; i < names.length; i += 20)
      await Promise.all(names.slice(i, i + 20).map(async n => clear(box, [...await keys(box, `item/${n}/`), ...await keys(box, `part/${n}/`)])));
    return answer({});
  }
  return answer({ error: "Not found" }, 404);
}

export async function serve(request, box, ip) {
  try { return await store(request, box, new URL(request.url).pathname.slice(7), ip || "") }
  catch (e) { return answer({ error: "The website could not use its storage: " + e.message }, 500) }
}
