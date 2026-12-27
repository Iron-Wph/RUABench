'use strict';
// At most one outstanding read. A slow tab resumes from the last complete pair it drew.
let streamSocket = null, useSocket = false, socketFailed = false;
function socketRead(seen) {
  return new Promise((resolve, reject) => {
    const socket = streamSocket ||= new WebSocket('ws://' + location.host + '/stream');
    const timeout = setTimeout(failed, 5000);
    function failed() {
      clearTimeout(timeout);
      socket.onclose = socket.onerror = socket.onmessage = socket.onopen = null;
      socket.close();
      streamSocket = null;
      reject(new Error('WebSocket unavailable'));
    }
    socket.binaryType = 'arraybuffer';
    socket.onclose = socket.onerror = failed;
    socket.onmessage = e => {
      clearTimeout(timeout);
      socket.onmessage = socket.onerror = socket.onclose = null;
      resolve(e.data);
    };
    if (socket.readyState === WebSocket.OPEN) socket.send(seen);
    else if (socket.readyState === WebSocket.CONNECTING) socket.onopen = () => socket.send(seen);
    else failed();
  });
}

async function readView(seen) {
  let bytes;
  if (useSocket && !socketFailed) {
    try {
      bytes = await socketRead(seen);
    } catch {
      socketFailed = true;
    }
  }
  if (!bytes) {
    const res = await fetch('/view?seen=' + encodeURIComponent(seen), {
      cache: 'no-store', signal: AbortSignal.timeout(5000),
    });
    if (!res.ok) throw Error('Preview unavailable');
    bytes = await res.arrayBuffer();
  }
  const raw = new Uint8Array(bytes);
  const end = raw.indexOf(10);
  if (end < 0) throw Error('Incomplete preview header');
  const s = JSON.parse(new TextDecoder().decode(raw.subarray(0, end)));
  useSocket = s.websocket && !!window.WebSocket;
  let pos = end + 1;
  const parts = (s.sizes || []).map(n => {
    const part = raw.subarray(pos, pos + n);
    pos += n;
    return part;
  });
  if (pos !== raw.length) throw Error('Incomplete preview');
  return {s, parts};
}

let decoder = null, target = 0, videoWait = null;
function resetVideo() {
  if (decoder && decoder.state !== 'closed') decoder.close();
  decoder = null;
  videoWait = null;
}

function decodeGroup(s, parts) {
  if (!window.VideoDecoder) throw new Error(ui.codecError);
  if (s.restart) resetVideo();
  if (!decoder) {
    decoder = new VideoDecoder({
      output(frame) {
        if (videoWait && frame.timestamp === target) videoWait.resolve(frame);
        else frame.close();
      },
      error(error) { videoWait?.reject(error); },
    });
    decoder.configure({codec: 'avc1.42E01F', optimizeForLatency: true});
  }
  const first = target + 1;
  target += parts.length;
  return new Promise((resolve, reject) => {
    videoWait = {resolve, reject, timer: setTimeout(() => reject(Error(ui.codecError)), 2500)};
    for (const [i, data] of parts.entries()) {
      decoder.decode(new EncodedVideoChunk({
        type: s.restart && i === 0 ? 'key' : 'delta', timestamp: first + i, data,
      }));
    }
  }).finally(() => {
    clearTimeout(videoWait?.timer);
    videoWait = null;
  });
}

async function decodeView(s, parts) {
  if (!parts.length) return null;
  if (s.codec === 'h264') {
    const pair = await decodeGroup(s, parts);
    if (pair.displayWidth === 1280 && pair.displayHeight === 480) return [pair];
    pair.close();
    throw Error(ui.codecError);
  }
  resetVideo();
  if (parts.length !== 2) throw Error(ui.codecError);
  const decoded = await Promise.allSettled(parts.map(data =>
    createImageBitmap(new Blob([data], {type: 'image/' + s.codec}))));
  const images = decoded.map(r => r.value);
  const w = s.preview === 'compact' ? 320 : 640;
  if (images.every(im => im && im.width === w && im.height === w * 3 / 4)) return images;
  images.forEach(im => im?.close());
  throw Error(ui.codecError);
}

function paintPair(s, images) {
  const names = ['external', 'wrist'];
  if (!images) return;
  // Draw both views and publish the click targets in the same JS task.
  names.forEach((name, i) => {
    const canvas = $(name);
    const ctx = canvas.getContext('2d');
    if (images.length === 1)
      ctx.drawImage(images[0], i * 640, 0, 640, 480, 0, 0, 640, 480);
    else ctx.drawImage(images[i], 0, 0, 640, 480);
    if (bigCam === name && $('bigImage')) $('bigImage').getContext('2d').drawImage(canvas, 0, 0);
  });
  for (const name of names) {
    pictured[name] = {frame: s.frame, time: s.images[name].time};
    $(name).hidden = false;
  }
}
