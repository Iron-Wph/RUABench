'use strict';
async function request(path, body) {
  const opt = { signal: AbortSignal.timeout(path === '/tasks' ? 90000 : 5000), cache: 'no-store' };
  if (body !== undefined)
    Object.assign(opt, {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: typeof body === 'string' ? body : JSON.stringify(body),
    });
  const r = await fetch(path, opt),
    data = await r.json();
  if (!r.ok) {
    const e = Error(localNotice(data.error));
    e.rejected = true;
    throw e;
  }
  return data;
}
function lock() {
  const active = state?.phase === 'ready' && network;
  const busy = sending || state?.busy || !!uncertain;
  const blocked = !active || busy || state.stale;
  document.querySelectorAll('.controllable').forEach((b) => (b.disabled = blocked));
  $('dualSend').disabled = blocked || !dualBody();
  for (const id of ['readPose', 'refresh']) $(id).disabled = !active || busy;
  $('language').disabled = busy;
  $('reset').disabled = !network || !state || state.phase === 'loading';
  $('setup').disabled = !network || !state;
  $('pastePose').disabled = !state?.pose || !supports(state,'move_to');
  if(supports(state,'approach'))updateApproach();
  if (active && state.stale && !busy) $('send').disabled = false;
}
async function send(c, source = 'button', confirmed = false, raw = null) {
  if (!network || !state || state.phase !== 'ready' || sending || state.busy || uncertain) return;
  if (!c || Array.isArray(c) || typeof c !== 'object') return hint(ui.enterOneJsonCommand);
  if (c.command === 'finish' && !confirmed) {
    const ep = state.episode;
    return confirmAction(ui.finishThisEpisode, ui.finishWarning, ui.confirmFinish, () => {
      if (ep === state.episode) send(c, source, true, raw);
    });
  }
  const id = crypto.randomUUID(),
    ep = state.episode;
  const prefix = JSON.stringify({ id, episode: ep, arm:state.arm, source, displayed_frame: pictured.external?.frame }).slice(0, -1);
  sending = true;
  lock();
  hint();
  try {
    const r = await request('/action', prefix + ',"body":' + (raw || JSON.stringify(c)) + '}');
    if (state.episode === ep) {
      state.busy = true;
      receipt([r, ...(state.history || [])]);
    }
  } catch (e) {
    if (e.rejected) {
      hint(ui.rejectedLabel + e.message);
      $('latest').replaceChildren(el('div', ui.rejectedLabel + e.message, 'idle bad'));
      lastReceipt = 'reject';
    } else {
      uncertain = { ep, id };
      hint(ui.checkReceipt);
    }
  } finally {
    sending = false;
    lock();
  }
}
function point(e, name) {
  const img = e.target;
  if (img.hidden || !pictured[name] || state?.stale || !network) return;
  const r = img.getBoundingClientRect(),
    scale = Math.min(r.width / 640, r.height / 480);
  const u = Math.floor((e.clientX - r.left - r.width / 2) / scale + 320),
    v = Math.floor((e.clientY - r.top - r.height / 2) / scale + 240);
  if (u < 0 || u > 639 || v < 0 || v > 479) return;
  send({ command: 'point', camera: name, u, v, frame_id: pictured[name].frame }, 'camera');
}
for (const name of ['external', 'wrist']) $(name).onclick = (e) => point(e, name);
document.querySelectorAll('.expand').forEach(
  (b) =>
    (b.onclick = () => {
      const name = b.dataset.camera;
      if (!pictured[name]) return;
      const n = show(name === 'external' ? ui.globalCamera : ui.wristCamera, true);
      bigCam = name;
      const im = el('canvas', undefined, 'bigview');
      im.id = 'bigImage';
      im.width = 640;
      im.height = 480;
      im.getContext('2d').drawImage($(name), 0, 0);
      im.onclick = (e) => point(e, name);
      const t = el('p', $('probeLabel').textContent);
      t.id = 'bigLabel';
      n.append(im, t);
    }),
);
