// Connect a brand's social accounts with each platform's official sign-in (OAuth). One redirect URL for all:
//   https://cliponce.vercel.app/api/connect
// Keys (Vercel env): GOOGLE_CLIENT_ID/SECRET, TIKTOK_CLIENT_KEY/SECRET, META_APP_SECRET (+ META_APP_ID),
// THREADS_APP_ID/SECRET, X_CLIENT_ID/SECRET. A platform without keys shows its setup note instead.
const crypto = require('crypto');
const q = require('../lib/db');
const core = require('../lib/core');
const brands = require('../lib/brands');

const BASE = process.env.SITE_URL || 'https://cliponce.vercel.app';
const REDIRECT = BASE + '/api/connect';
const G = 'https://graph.facebook.com/v21.0';
function go(res, url, cookie) { res.statusCode = 302; if (cookie) res.setHeader('Set-Cookie', cookie); res.setHeader('Location', url); res.setHeader('Cache-Control', 'no-store'); res.end(); }
const back = (res, msg, ok) => go(res, '/account.html?' + (ok ? 'connected=' : 'connect_error=') + encodeURIComponent(msg));
const form = (url, body, headers) => fetch(url, { method: 'POST', headers: { 'Content-Type': 'application/x-www-form-urlencoded', ...(headers || {}) }, body: new URLSearchParams(body) }).then(r => r.json());
const getJ = (url, headers) => fetch(url, { headers: headers || {} }).then(r => r.json()).catch(() => ({}));
const b64url = b => b.toString('base64url');
function pkceCookie(v) { return 'co_pkce=' + v + '; Path=/api/connect; HttpOnly; Secure; SameSite=Lax; Max-Age=900'; }
function readPkce(req) { const m = String(req.headers.cookie || '').split(/;\s*/).find(c => c.startsWith('co_pkce=')); return m ? m.slice(8) : ''; }

// Each brand needs its own accounts. If a sign-in comes back with an account that another brand of this
// login already uses (usually because the browser was still signed in to it), say so instead of sharing it.
const NAMES = { tiktok: 'TikTok', youtube: 'YouTube', instagram: 'Instagram', facebook: 'Facebook', threads: 'Threads', x: 'X' };
const LEGACY_IDS = { tiktok: { handle: '@dailygta6info6' }, youtube: { handle: '@thedailygta6info' }, instagram: { handle: '@dailygta6info' },
  threads: { handle: '@dailygta6info' }, facebook: { page_id: '1514886041698547' } };
async function usedBy(b, p, id) {
  const others = await q('select id, name, legacy from co_brands where user_id = $1 and id <> $2', [b.user_id, b.id]);
  if (!others.length) return null;
  const links = await q('select brand_id, handle, meta from co_brand_links where platform = $1 and brand_id = any($2::uuid[])', [p, others.map(o => o.id)]);
  const low = v => String(v || '').toLowerCase();
  for (const o of others) {
    const l = links.find(x => x.brand_id === o.id);
    const known = l ? { handle: l.handle, ...(l.meta || {}) } : (o.legacy ? LEGACY_IDS[p] || {} : {});
    for (const k of Object.keys(id)) if (id[k] && known[k] && low(known[k]) === low(id[k])) return o.name;
  }
  return null;
}
const taken = (res, p, who, brand) => back(res, 'That ' + NAMES[p] + ' account' + (who ? ' (' + who + ')' : '') + ' is already connected to your brand "' + brand +
  '". To use a different account, sign out of ' + NAMES[p] + ' in this browser (or open ClipOnce in a private window), then press Connect again.');

// ---------- Facebook Page / Instagram choice ----------
const META_FIELDS = 'id,name,access_token,instagram_business_account{id,username},connected_instagram_account{id,username}';
async function metaPages(userToken) {
  const out = [];
  let url = G + '/me/accounts?' + new URLSearchParams({ fields: META_FIELDS, limit: '100', access_token: userToken });
  for (let i = 0; i < 5 && url; i++) {
    const r = await getJ(url);
    out.push(...(r.data || []));
    url = r.paging && r.paging.next;
  }
  return out;
}
const igOf = pg => pg.instagram_business_account || pg.connected_instagram_account || null;
function metaCookie(v) { return 'co_meta=' + v + '; Path=/api/connect; HttpOnly; Secure; SameSite=Lax; Max-Age=' + (v ? 1200 : 0); }
function readMeta(req, u) {
  const m = String(req.headers.cookie || '').split(/;\s*/).find(c => c.startsWith('co_meta='));
  const st = m ? core.verify(m.slice(8)) : null;
  return st && st.uid === u.id ? st : null;
}
async function pageUsedBy(b, pg) {
  const ig = igOf(pg);
  return (await usedBy(b, 'facebook', { page_id: pg.id })) ||
    (ig ? await usedBy(b, 'instagram', { ig_user_id: ig.id, handle: ig.username ? '@' + ig.username : '' }) : null);
}
async function savePage(res, p, b, page, redirect) {
  const used = await pageUsedBy(b, page);
  const fail = msg => redirect ? back(res, msg) : { error: msg };
  if (used) return fail('The Facebook Page "' + page.name + '" is already connected to your brand "' + used +
    '". Press Connect again and, when Facebook asks which Pages to share, tick the Page for this brand.');
  const ig = igOf(page);
  if (p === 'instagram' && !ig) return fail('The Page "' + page.name + '" has no Instagram professional account linked, so nothing was changed. ' +
    'Link your Instagram to this Page (Instagram app: Settings, Account type and tools, then connect a Facebook Page), then press Connect again.');
  const done = ['Facebook'];
  await brands.saveLink(q, b.id, 'facebook', { handle: page.name, token: page.access_token, meta: { page_id: page.id } });
  if (ig) {
    await brands.saveLink(q, b.id, 'instagram', { handle: ig.username ? '@' + ig.username : 'Instagram', token: page.access_token, meta: { ig_user_id: ig.id, page_id: page.id } });
    done.push('Instagram');
  }
  const label = done.join(' and ') + ' (' + page.name + (ig && ig.username ? ', @' + ig.username : '') + ')';
  return redirect ? back(res, label, true) : { ok: true, connected: label };
}
function sendJ(res, status, body, cookie) {
  res.statusCode = status; res.setHeader('Content-Type', 'application/json'); res.setHeader('Cache-Control', 'no-store');
  if (cookie) res.setHeader('Set-Cookie', cookie);
  res.end(JSON.stringify(body));
}
async function metaChoice(req, res, u, action) {
  const st = readMeta(req, u);
  if (!st) return sendJ(res, 400, { error: 'That Facebook sign-in expired. Press Connect again.' });
  const b = await brands.owned(q, u, st.brand);
  if (!b) return sendJ(res, 404, { error: 'Brand not found.' });
  const user = brands.dec(st.t);
  const pages = await metaPages(user);
  if (action === 'meta_pages') {
    const list = [];
    for (const pg of pages) {
      const ig = igOf(pg);
      list.push({ id: pg.id, name: pg.name, ig: ig && ig.username ? '@' + ig.username : '', usedBy: await pageUsedBy(b, pg) || '' });
    }
    return sendJ(res, 200, { brand: b.name, platform: st.p, pages: list });
  }
  const origin = req.headers.origin || '';
  if (origin) { let h = ''; try { h = new URL(origin).host; } catch (e) {} if (h !== req.headers.host) return sendJ(res, 403, { error: 'Bad origin' }); }
  const body = typeof req.body === 'object' && req.body ? req.body : {};
  const page = pages.find(pg => pg.id === String(body.page_id || ''));
  if (!page) return sendJ(res, 400, { error: 'That Page is no longer shared with ClipOnce. Press Connect again.' });
  const r = await savePage(res, st.p, b, page, false);
  if (r.error) return sendJ(res, 400, { error: r.error });
  return sendJ(res, 200, r, metaCookie(''));
}

async function start(res, p, state, u) {
  const e = process.env, ready = brands.oauthReady();
  if (!ready[p]) return back(res, 'That sign-in is not switched on yet.');
  if (p === 'tiktok' && !brands.tiktokLive() && !brands.isOwnerUser(u)) return back(res, brands.TIKTOK_SOON);
  if (p === 'youtube') return go(res, 'https://accounts.google.com/o/oauth2/v2/auth?' + new URLSearchParams({ client_id: e.GOOGLE_CLIENT_ID, redirect_uri: REDIRECT,
    response_type: 'code', access_type: 'offline', prompt: 'consent select_account', include_granted_scopes: 'true',
    scope: 'https://www.googleapis.com/auth/youtube.upload https://www.googleapis.com/auth/youtube.readonly', state }));
  if (p === 'tiktok') return go(res, 'https://www.tiktok.com/v2/auth/authorize/?' + new URLSearchParams({ client_key: e.TIKTOK_CLIENT_KEY, redirect_uri: REDIRECT,
    response_type: 'code', scope: 'user.info.basic,video.publish', state, disable_auto_auth: '1' }));
  if (p === 'instagram' || p === 'facebook') return go(res, 'https://www.facebook.com/v21.0/dialog/oauth?' + new URLSearchParams({ client_id: brands.META_APP_ID,
    redirect_uri: REDIRECT, response_type: 'code', state, config_id: brands.META_CONFIG_ID }));
  if (p === 'threads') return go(res, 'https://threads.net/oauth/authorize?' + new URLSearchParams({ client_id: brands.THREADS_APP_ID, redirect_uri: REDIRECT,
    response_type: 'code', scope: 'threads_basic,threads_content_publish', state }));
  if (p === 'x') {
    const verifier = b64url(crypto.randomBytes(32));
    const challenge = b64url(crypto.createHash('sha256').update(verifier).digest());
    return go(res, 'https://x.com/i/oauth2/authorize?' + new URLSearchParams({ response_type: 'code', client_id: e.X_CLIENT_ID, redirect_uri: REDIRECT,
      scope: 'tweet.read tweet.write users.read media.write offline.access', state, code_challenge: challenge, code_challenge_method: 'S256' }), pkceCookie(verifier));
  }
  return back(res, 'Unknown platform.');
}

async function finish(req, res, p, b, code) {
  const e = process.env;
  if (p === 'youtube') {
    const t = await form('https://oauth2.googleapis.com/token', { code, client_id: e.GOOGLE_CLIENT_ID, client_secret: e.GOOGLE_CLIENT_SECRET, redirect_uri: REDIRECT, grant_type: 'authorization_code' });
    if (!t.access_token) return back(res, 'YouTube did not accept the sign-in. Try again.');
    const ch = await getJ('https://www.googleapis.com/youtube/v3/channels?part=snippet&mine=true', { Authorization: 'Bearer ' + t.access_token });
    const c = (ch.items || [])[0];
    if (!c) return back(res, 'That Google account has no YouTube channel.');
    const ytUsed = await usedBy(b, 'youtube', { channel_id: c.id, handle: c.snippet.customUrl });
    if (ytUsed) return taken(res, 'youtube', c.snippet.customUrl || c.snippet.title, ytUsed);
    await brands.saveLink(q, b.id, 'youtube', { handle: c.snippet.customUrl || c.snippet.title, token: t.access_token, refresh: t.refresh_token, expiresIn: t.expires_in, meta: { channel_id: c.id, title: c.snippet.title } });
    return back(res, 'YouTube', true);
  }
  if (p === 'tiktok') {
    const t = await form('https://open.tiktokapis.com/v2/oauth/token/', { client_key: e.TIKTOK_CLIENT_KEY, client_secret: e.TIKTOK_CLIENT_SECRET, code, grant_type: 'authorization_code', redirect_uri: REDIRECT });
    if (!t.access_token) return back(res, 'TikTok did not accept the sign-in. Try again.');
    const me = await getJ('https://open.tiktokapis.com/v2/user/info/?fields=open_id,display_name,avatar_url', { Authorization: 'Bearer ' + t.access_token });
    const info = (me.data && me.data.user) || {};
    const ttHandle = info.username ? '@' + info.username : '';
    const ttUsed = await usedBy(b, 'tiktok', { open_id: t.open_id, handle: ttHandle });
    if (ttUsed) return taken(res, 'tiktok', ttHandle || info.display_name, ttUsed);
    await brands.saveLink(q, b.id, 'tiktok', { handle: info.display_name || 'TikTok', token: t.access_token, refresh: t.refresh_token, expiresIn: t.expires_in, meta: { open_id: t.open_id } });
    return back(res, 'TikTok', true);
  }
  if (p === 'instagram' || p === 'facebook') {
    // One Meta sign-in covers both: the Page posts Facebook Reels, its linked Instagram account posts Reels.
    const t = await getJ(G + '/oauth/access_token?' + new URLSearchParams({ client_id: brands.META_APP_ID, client_secret: e.META_APP_SECRET, redirect_uri: REDIRECT, code }));
    if (!t.access_token) return back(res, 'Meta did not accept the sign-in. Try again.');
    const ll = await getJ(G + '/oauth/access_token?' + new URLSearchParams({ grant_type: 'fb_exchange_token', client_id: brands.META_APP_ID, client_secret: e.META_APP_SECRET, fb_exchange_token: t.access_token }));
    const user = ll.access_token || t.access_token;
    const pages = await metaPages(user);
    if (!pages.length) return back(res, 'No Facebook Page was shared with ClipOnce. Connect again and, when Facebook asks which Pages to share, tick the Page for this brand.');
    // Always let the user pick the Page (and the Instagram linked to it) this brand posts to, even when only one
    // was shared: Facebook remembers last time's Page choice, so one shared Page is often the wrong one
    // (Tyler 2026-12-13: HeyTyClips kept getting his FyeKicks Page).
    const pick = core.sign({ uid: b.user_id, brand: b.id, p, t: brands.enc(user), exp: Date.now() + 20 * 60e3 });
    return go(res, '/account.html?meta_pick=' + encodeURIComponent(p), metaCookie(pick));
  }
  if (p === 'threads') {
    const t = await form('https://graph.threads.net/oauth/access_token', { client_id: brands.THREADS_APP_ID, client_secret: e.THREADS_APP_SECRET, grant_type: 'authorization_code', redirect_uri: REDIRECT, code });
    if (!t.access_token) return back(res, 'Threads did not accept the sign-in. Try again.');
    // The first token lasts an hour, this trade makes it last 60 days. It used to fail without a word and the 1-hour token
    // was saved (HeyTyClips, 2026-12-12): every Threads post after that hour failed. Try again, and never save the short one.
    let ll = {};
    for (let i = 0; i < 3 && !ll.access_token; i++) {
      if (i) await new Promise(r => setTimeout(r, 1500));
      ll = await getJ('https://graph.threads.net/access_token?' + new URLSearchParams({ grant_type: 'th_exchange_token', client_secret: e.THREADS_APP_SECRET, access_token: t.access_token }));
    }
    if (!ll.access_token) {
      console.error('threads long-lived exchange failed', JSON.stringify((ll && ll.error) || {}).slice(0, 300));
      return back(res, 'Threads did not give ClipOnce a lasting sign-in, so nothing was saved. Try again in a few minutes.');
    }
    const tok = ll.access_token;
    const me = await getJ('https://graph.threads.net/v1.0/me?' + new URLSearchParams({ fields: 'id,username', access_token: tok }));
    const thUsed = await usedBy(b, 'threads', { user_id: me.id || t.user_id, handle: me.username ? '@' + me.username : '' });
    if (thUsed) return taken(res, 'threads', me.username ? '@' + me.username : '', thUsed);
    await brands.saveLink(q, b.id, 'threads', { handle: me.username ? '@' + me.username : 'Threads', token: tok, expiresIn: ll.expires_in || 5184000, meta: { user_id: me.id || t.user_id } });
    return back(res, 'Threads', true);
  }
  if (p === 'x') {
    const verifier = readPkce(req);
    if (!verifier) return back(res, 'That X sign-in expired. Try again.');
    const t = await form('https://api.x.com/2/oauth2/token', { code, grant_type: 'authorization_code', redirect_uri: REDIRECT, code_verifier: verifier, client_id: e.X_CLIENT_ID },
      { Authorization: 'Basic ' + Buffer.from(e.X_CLIENT_ID + ':' + e.X_CLIENT_SECRET).toString('base64') });
    if (!t.access_token) return back(res, 'X did not accept the sign-in. Try again.');
    const me = await getJ('https://api.x.com/2/users/me', { Authorization: 'Bearer ' + t.access_token });
    const xh = me.data && me.data.username ? '@' + me.data.username : '';
    const xUsed = await usedBy(b, 'x', { user_id: me.data && me.data.id, handle: xh });
    if (xUsed) return taken(res, 'x', xh, xUsed);
    await brands.saveLink(q, b.id, 'x', { handle: me.data && me.data.username ? '@' + me.data.username : 'X', token: t.access_token, refresh: t.refresh_token, expiresIn: t.expires_in, meta: { user_id: me.data && me.data.id } });
    return back(res, 'X', true);
  }
  return back(res, 'Unknown platform.');
}

module.exports = async (req, res) => {
  try {
    const s = core.readSession(req);
    if (!s) return go(res, '/account.html');
    const u = await core.me(q, s.uid);
    if (!u) return go(res, '/account.html');
    await brands.migrate(q);
    const query = req.query || {};
    if (query.action === 'meta_pages' || query.action === 'meta_pick') return metaChoice(req, res, u, query.action);
    if (!query.code && !query.error && !query.error_description) {
      const p = String(query.p || '');
      if (!brands.PLATFORMS.includes(p)) return back(res, 'Unknown platform.');
      const b = await brands.owned(q, u, query.brand);
      if (!b) return back(res, 'Pick a brand first.');
      const state = core.sign({ uid: u.id, brand: b.id, p, n: crypto.randomBytes(8).toString('hex'), exp: Date.now() + 15 * 60e3 });
      return start(res, p, state, u);
    }
    const st = core.verify(String(query.state || '').replace(/#_$/, ''));
    if (!st || st.uid !== u.id) return back(res, 'That sign-in link expired. Try again.');
    if (query.error || query.error_description) return back(res, 'Sign-in was cancelled.');
    const b = await brands.owned(q, u, st.brand);
    if (!b) return back(res, 'Brand not found.');
    return finish(req, res, st.p, b, String(query.code).replace(/#_$/, ''));
  } catch (e) {
    console.error('connect error', e && e.message);
    return back(res, 'Something went wrong. Try again in a moment.');
  }
};
