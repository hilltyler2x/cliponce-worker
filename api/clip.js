// Cloud link clipping: starts a job on the ClipOnce GitHub worker and reads its results back.
// Needs GH_DISPATCH_TOKEN in Vercel: a fine-grained GitHub token for hilltyler2x/cliponce-worker
// with Actions (read and write) and Contents (read). Until it is set, link clipping says it is not switched on.
const crypto = require('crypto');
const q = require('../lib/db');
const core = require('../lib/core');
const brands = require('../lib/brands');

const REPO = process.env.WORKER_REPO || 'hilltyler2x/cliponce-worker';
const TWITCH = /^https:\/\/(www\.|m\.|clips\.)?twitch\.tv\/[A-Za-z0-9_\/?=&.-]{1,200}$/;
let ready = false;

function send(res, status, body) {
  res.statusCode = status; res.setHeader('Content-Type', 'application/json'); res.setHeader('Cache-Control', 'no-store');
  res.end(JSON.stringify(body));
}
function ghRaw(path, opts = {}) {
  // The worker repo is public: read its files without a token.
  const c = /^\/contents\/([^?]+)\?ref=main$/.exec(path);
  if (c && !opts.method) return fetch('https://raw.githubusercontent.com/' + REPO + '/main/' + c[1], { cache: 'no-store' });
  return fetch('https://api.github.com/repos/' + REPO + path, {
    ...opts,
    headers: { Authorization: 'Bearer ' + process.env.GH_DISPATCH_TOKEN, Accept: 'application/vnd.github+json',
      'X-GitHub-Api-Version': '2022-11-28', 'User-Agent': 'cliponce', ...(opts.headers || {}) },
  });
}
// Starting a worker job: try GitHub directly; if that fails (the dispatch token expired on 2026-12-19 and broke every
// button), queue it in the database. The worker's Ticker picks queued jobs up within about a minute (api/brands
// ?action=worker_jobs, GitHub OIDC), so the buttons keep working with no token at all.
async function gh(path, opts = {}) {
  const m = /^\/actions\/workflows\/([\w.-]+)\/dispatches$/.exec(path);
  if (!m || opts.method !== 'POST') return ghRaw(path, opts);
  let r = null;
  if (process.env.GH_DISPATCH_TOKEN) r = await ghRaw(path, opts).catch(() => null);
  if (r && r.status === 204) return r;
  if (r) console.error('direct dispatch failed, queueing', m[1], r.status);
  const body = JSON.parse(opts.body || '{}');
  await q(`create table if not exists co_dispatch (id bigserial primary key, workflow text not null, inputs jsonb not null default '{}',
    created_at timestamptz not null default now(), taken_at timestamptz)`);
  await q('insert into co_dispatch (workflow, inputs) values ($1, $2)', [m[1], JSON.stringify(body.inputs || {})]);
  return { status: 204, text: async () => '', queued: true };
}
// The worker repo is public: read the same queue file the account page shows (the dispatch token may not read contents).
async function queue() {
  let r = await fetch('https://raw.githubusercontent.com/' + REPO + '/main/state/queue.json', { cache: 'no-store' }).catch(() => null);
  if (!r || !r.ok) r = await gh('/contents/state/queue.json?ref=main', { headers: { Accept: 'application/vnd.github.raw+json' } });
  const list = r.ok ? await r.json().catch(() => []) : [];
  return Array.isArray(list) ? list : [];
}
const DISLIKE = ['nothing', 'not_funny', 'title', 'timing', 'face', 'looks', 'unclear']; // same codes as the worker's cliponce/dislikes.py
async function setup() {
  if (ready) return;
  await core.migrate(q);
  await q(`create table if not exists co_jobs (id uuid primary key, user_id uuid not null references co_users(id) on delete cascade,
    url text not null, clips integer not null, cost integer not null, refunded boolean not null default false, created_at timestamptz not null default now())`);
  ready = true;
}

module.exports = async (req, res) => {
  const action = (req.query && req.query.action) || '';
  try {
    const s = core.readSession(req);
    if (!s) return send(res, 401, { error: 'Log in to clip from links.', login: true });
    await setup();
    const u = await core.me(q, s.uid);
    if (!u) return send(res, 401, { error: 'Log in to clip from links.', login: true });

    if (req.method === 'POST' && action === 'start') {
      const origin = req.headers.origin || '';
      if (origin) { let h = ''; try { h = new URL(origin).host; } catch (e) {} if (h !== req.headers.host) return send(res, 403, { error: 'Bad origin' }); }
      const b = typeof req.body === 'object' && req.body ? req.body : {};
      let url = String(b.url || '').trim().replace(/^http:\/\//i, 'https://');
      if (!/^https:\/\//i.test(url)) url = 'https://' + url;
      if (!TWITCH.test(url)) return send(res, 400, { error: 'Cloud clipping works with Twitch links right now: a channel, a past broadcast or a clip.' });
      const clips = Math.max(1, Math.min(parseInt(b.count, 10) || 3, 6));
      const cost = u.plan === 'owner' ? 0 : clips;
      if (cost && u.credits_min < cost) return send(res, 402, { error: `This needs ${cost} minutes and you have ${u.credits_min}. Upgrade or wait for your monthly reset.` });
      const recent = await q("select count(*)::int n from co_jobs where user_id = $1 and created_at > now() - interval '10 minutes'", [u.id]);
      if (recent[0].n >= 3 && u.plan !== 'owner') return send(res, 429, { error: 'You have a few jobs running already. Give them a few minutes.' });
      const id = crypto.randomUUID();
      const r = await gh('/actions/workflows/link.yml/dispatches', { method: 'POST',
        body: JSON.stringify({ ref: 'main', inputs: { job_id: id, url, count: String(clips) } }) });
      if (r.status !== 204) { console.error('dispatch failed', r.status, (await r.text()).slice(0, 200)); return send(res, 502, { error: 'The cloud clipper did not answer. Try again in a minute.' }); }
      await q('insert into co_jobs (id, user_id, url, clips, cost) values ($1, $2, $3, $4, $5)', [id, u.id, url, clips, cost]);
      if (cost) {
        await q('update co_users set credits_min = credits_min - $2 where id = $1', [u.id, cost]);
        await q('insert into co_credit_log (user_id, delta_min, reason) values ($1, $2, $3)', [u.id, -cost, 'link clips ' + id]);
      }
      return send(res, 200, { id, clips, cost });
    }

    if (req.method === 'POST' && action === 'brand_link') {
      // Paste any video link on the account page: the cloud worker downloads it, cuts the best moments with our
      // own edit, and queues them for the chosen brand's connected accounts (same schedule, caps and duplicate
      // ledger as autopilot clips). Optional campaign details (required tags, hashtags, caption text) go on every clip.
      const origin = req.headers.origin || '';
      if (origin) { let h = ''; try { h = new URL(origin).host; } catch (e) {} if (h !== req.headers.host) return send(res, 403, { error: 'Bad origin' }); }
      const b = typeof req.body === 'object' && req.body ? req.body : {};
      const brand = await brands.owned(q, u, b.brand);
      if (!brand) return send(res, 404, { error: 'Pick a brand first.' });
      let url = String(b.url || '').trim().replace(/^http:\/\//i, 'https://');
      if (!/^https:\/\//i.test(url)) url = 'https://' + url;
      let host = '';
      try { host = new URL(url).hostname.toLowerCase(); } catch (e) {}
      if (!host || url.length > 600 || /^(localhost|\d+\.\d+\.\d+\.\d+|\[.*\])$/.test(host) || !host.includes('.'))
        return send(res, 400, { error: 'Paste a full video link, like a YouTube, Twitch, TikTok, Google Drive, Dropbox or Frame.io link.' });
      const clips = Math.max(1, Math.min(parseInt(b.count, 10) || 3, 6));
      const cost = u.plan === 'owner' ? 0 : clips;
      if (cost && u.credits_min < cost) return send(res, 402, { error: `This needs ${cost} minutes and you have ${u.credits_min}. Upgrade or wait for your monthly reset.` });
      const recent = await q("select count(*)::int n from co_jobs where user_id = $1 and created_at > now() - interval '10 minutes'", [u.id]);
      if (recent[0].n >= 3 && u.plan !== 'owner') return send(res, 429, { error: 'You have a few jobs running already. Give them a few minutes.' });
      const clean = (v, n) => String(v || '').replace(/[\u0000-\u0008\u000b-\u001f]/g, '').trim().slice(0, n);
      const words = (v, re) => clean(v, 400).split(/[\s,]+/).map(w => w.trim()).filter(Boolean).map(w => w.replace(re.strip, '')).filter(w => re.ok.test(w)).slice(0, 10);
      const extra = {
        tags: words(b.tags, { strip: /^@+/, ok: /^[A-Za-z0-9._]{1,40}$/ }).map(w => '@' + w),
        hashtags: words(b.hashtags, { strip: /^#+/, ok: /^[\p{L}\p{N}_]{1,60}$/u }).map(w => '#' + w),
        caption: clean(b.caption, 600),
        credit: clean(b.credit, 60),
        brand_name: brand.name,
      };
      const id = crypto.randomUUID();
      const r = await gh('/actions/workflows/link.yml/dispatches', { method: 'POST',
        body: JSON.stringify({ ref: 'main', inputs: { job_id: id, url, count: String(clips), brand: brand.legacy ? 'default' : brand.id, extra: JSON.stringify(extra) } }) });
      if (r.status !== 204) { console.error('dispatch failed', r.status, (await r.text()).slice(0, 200)); return send(res, 502, { error: 'The cloud clipper did not answer. Try again in a minute.' }); }
      await q('insert into co_jobs (id, user_id, url, clips, cost) values ($1, $2, $3, $4, $5)', [id, u.id, url, clips, cost]);
      if (cost) {
        await q('update co_users set credits_min = credits_min - $2 where id = $1', [u.id, cost]);
        await q('insert into co_credit_log (user_id, delta_min, reason) values ($1, $2, $3)', [u.id, -cost, 'link clips ' + id]);
      }
      return send(res, 200, { id, clips, cost });
    }

    if (req.method === 'POST' && action === 'autopost') {
      // Edit or Post button on an autopilot clip (account page). The worker posts through the same
      // duplicate-proof ledger as the schedule, so a clip can never go out twice.
      const origin = req.headers.origin || '';
      if (origin) { let h = ''; try { h = new URL(origin).host; } catch (e) {} if (h !== req.headers.host) return send(res, 403, { error: 'Bad origin' }); }
      if (u.plan !== 'owner') return send(res, 403, { error: 'Autopilot posting is not on your plan yet.' });
      const b = typeof req.body === 'object' && req.body ? req.body : {};
      const id = String(b.id || '');
      if (!/^[\w.-]{1,140}$/.test(id)) return send(res, 400, { error: 'Bad clip id' });
      let edit = '';
      if (b.edit && typeof b.edit === 'object') {
        const e = {};
        if (typeof b.edit.title === 'string') e.title = b.edit.title.slice(0, 120);
        if (typeof b.edit.caption === 'string') e.caption = b.edit.caption.slice(0, 2200);
        if (e.title !== undefined) e.hook = e.title;
        if (b.edit.post) e.post = true;
        edit = JSON.stringify(e);
        if (edit.length > 6000) return send(res, 400, { error: 'That caption is too long.' });
      }
      const r = await gh('/actions/workflows/clip_action.yml/dispatches', { method: 'POST',
        body: JSON.stringify({ ref: 'main', inputs: { id, edit } }) });
      if (r.status !== 204) { console.error('clip action failed', r.status, (await r.text()).slice(0, 200)); return send(res, 502, { error: 'The cloud did not answer. Try again in a minute.' }); }
      return send(res, 200, { ok: true });
    }

    if (req.method === 'POST' && action === 'tiktok_post') {
      // "Post to TikTok" on one clip: the user saw the video, its caption, their TikTok account and picked this
      // post's privacy and interaction settings and ticked TikTok's consent box. Only then is this one clip posted.
      const origin = req.headers.origin || '';
      if (origin) { let h = ''; try { h = new URL(origin).host; } catch (e) {} if (h !== req.headers.host) return send(res, 403, { error: 'Bad origin' }); }
      const b = typeof req.body === 'object' && req.body ? req.body : {};
      const id = String(b.id || '');
      if (!/^[\w.-]{1,140}$/.test(id)) return send(res, 400, { error: 'Bad clip id' });
      const chk = await brands.tiktokCheck(q, u, b);
      if (chk.status !== 200) return send(res, chk.status, { error: chk.error });
      const list = await queue();
      if (!list.length) return send(res, 502, { error: 'Could not load your clips right now. Try again in a minute.' });
      const item = list.find(c => c && c.id === id);
      const want = chk.brand.legacy ? 'default' : chk.brand.id;
      if (!item || (item.brand || 'default') !== want) return send(res, 404, { error: 'That clip is not one of this brand\'s clips.' });
      const done = (item.posted || {}).tiktok;
      if (done && done !== 'skip' && !String(done).startsWith('released')) return send(res, 409, { error: 'This clip is already on TikTok.' });
      const caption = String(b.caption || '').replace(/[\u0000-\u0008\u000b-\u001f]/g, '').trim().slice(0, 2200);
      if (!caption) return send(res, 400, { error: 'Write a caption for this post.' });
      const edit = JSON.stringify({ post: true, platforms: ['tiktok'], tiktok_caption: caption, tt: chk.tt });
      const r = await gh('/actions/workflows/clip_action.yml/dispatches', { method: 'POST',
        body: JSON.stringify({ ref: 'main', inputs: { id, edit } }) });
      if (r.status !== 204) { console.error('tiktok post failed', r.status, (await r.text()).slice(0, 200)); return send(res, 502, { error: 'The cloud did not answer. Try again in a minute.' }); }
      return send(res, 200, { ok: true });
    }

    if (req.method === 'POST' && action === 'dislike') {
      // Dislike button on one clip: the worker holds it (it leaves this page and never posts again), keeps the reason,
      // and its free clip checker watches the clip to work out what went wrong. `undo` puts the clip back.
      const origin = req.headers.origin || '';
      if (origin) { let h = ''; try { h = new URL(origin).host; } catch (e) {} if (h !== req.headers.host) return send(res, 403, { error: 'Bad origin' }); }
      const b = typeof req.body === 'object' && req.body ? req.body : {};
      const id = String(b.id || '');
      if (!/^[\w.-]{1,140}$/.test(id)) return send(res, 400, { error: 'Bad clip id' });
      const brand = await brands.owned(q, u, b.brand);
      if (!brand) return send(res, 404, { error: 'Pick a brand first.' });
      const list = await queue();
      if (!list.length) return send(res, 502, { error: 'Could not load your clips right now. Try again in a minute.' });
      const item = list.find(c => c && c.id === id);
      if (!item || (item.brand || 'default') !== (brand.legacy ? 'default' : brand.id)) return send(res, 404, { error: 'That clip is not one of this brand\'s clips.' });
      const data = b.undo ? { undo: true } : {
        reasons: (Array.isArray(b.reasons) ? b.reasons : []).filter(r => DISLIKE.includes(r)),
        note: String(b.note || '').replace(/[\u0000-\u001f]/g, ' ').trim().slice(0, 300),
      };
      const r = await gh('/actions/workflows/dislike.yml/dispatches', { method: 'POST',
        body: JSON.stringify({ ref: 'main', inputs: { id, data: JSON.stringify(data) } }) });
      if (r.status !== 204) { console.error('dislike failed', r.status, (await r.text()).slice(0, 200)); return send(res, 502, { error: 'The cloud did not answer. Try again in a minute.' }); }
      return send(res, 200, { ok: true });
    }

    if (req.method === 'GET' && action === 'status') {
      const id = String((req.query && req.query.id) || '');
      if (!/^[0-9a-f-]{36}$/i.test(id)) return send(res, 400, { error: 'Bad job id' });
      const rows = await q('select * from co_jobs where id = $1 and user_id = $2', [id, u.id]);
      if (!rows.length) return send(res, 404, { error: 'Job not found' });
      const job = rows[0];
      const r = await gh('/contents/state/jobs/' + id + '.json?ref=main', { headers: { Accept: 'application/vnd.github.raw+json' } });
      if (r.status === 404) {
        const age = (Date.now() - new Date(job.created_at)) / 1000;
        return send(res, 200, { status: age > 1800 ? 'failed' : 'queued', step: 'Starting a cloud machine', error: age > 1800 ? 'The job never started.' : undefined });
      }
      if (!r.ok) return send(res, 200, { status: 'running', step: 'Working' });
      const d = await r.json();
      if (d.status === 'failed' && job.cost && !job.refunded) {
        const upd = await q('update co_jobs set refunded = true where id = $1 and refunded = false returning id', [id]);
        if (upd.length) {
          await q('update co_users set credits_min = credits_min + $2 where id = $1', [u.id, job.cost]);
          await q('insert into co_credit_log (user_id, delta_min, reason) values ($1, $2, $3)', [u.id, job.cost, 'refund ' + id]);
        }
      }
      const clean = (d.clips || []).map(c => ({ url: String(c.url || ''), kind: c.kind, start: c.start, end: c.end, caption: c.caption, why: c.why }))
        .filter(c => c.url.startsWith('https://github.com/' + REPO + '/releases/download/'));
      return send(res, 200, { status: d.status, step: d.step, title: d.title, creator: d.creator, source: d.source, error: d.error, queued: d.queued || 0, clips: clean });
    }
    return send(res, 404, { error: 'Unknown action' });
  } catch (e) {
    console.error('clip error', e && e.message);
    return send(res, 500, { error: 'Something went wrong. Try again in a moment.' });
  }
};
