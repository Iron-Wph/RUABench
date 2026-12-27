'use strict';
const example = () => ({
  command: 'move_to',
  frame: 'base',
  position_mm: state?.pose?.position_mm || [390, 0, 460],
  rpy_deg: state?.pose?.rpy_deg || [177, -45, 4],
});
const commands = [
  [
    'observe',
    ui.refreshViewsAndState,
    () => ({ command: 'observe' }),
    ui.observeHelp,
  ],
  [
    'motion_state',
    ui.readToolAndHand,
    () => ({ command: 'motion_state' }),
    ui.stateHelp,
  ],
  [
    'point',
    ui.readSurfacePoint,
    () => ({ command: 'point', camera: 'external', u: 320, v: 240 }),
    ui.pointHelp,
  ],
  [
    'move_delta',
    ui.moveOrRotateOneAxis,
    () => ({ command: 'move_delta', frame: 'base', delta_mm: [0, 0, mm], delta_deg: [0, 0, 0] }),
    ui.deltaHelp,
  ],
  [
    'move_to',
    ui.setToolPose,
    example,
    ui.poseHelp,
  ],
  [
    'gripper',
    ui.openOrCloseGripper,
    () => ({ command: 'gripper', action: 'close' }),
    ui.gripperHelp,
  ],
  ['select_arm', ui.switchArm, () => ({command:'select_arm', arm:state.arms.find(a => a !== state.arm)}),
    ui.switchHelp],
  ['dual', ui.bothArms, () => dualExample(),
    ui.dualHelp],
  ['joint_delta', ui.adjustArmJoint, () => ({command:'joint_delta', joint:state.arm_names[0], degrees:1}),
    ui.jointHelp],
  ['hand_delta', ui.adjustFingerJoint, () => ({command:'hand_delta', joint:state.hand_names[0], degrees:1}),
    ui.fingerHelp],
  ['hand_abs', ui.useCurrentHandPose, () => ({command:'hand_abs', angles_deg:state.pose.hand_deg.map((x,i) =>
      Math.min(state.hand_limits_deg[i][1],Math.max(state.hand_limits_deg[i][0],x)))}),
    ui.anglesHelp],
  ['hand_pose', ui.setHandPose, () => ({command:'hand_pose', preset:'ready'}),
    ui.posePresetHelp],
  ['finger_pair', ui.pinchControls, () => ({command:'finger_pair', centers_mm:43}),
    ui.padSpacingHelp],
  ['wrist_turn', ui.turnAboutPinchCenter, () => ({command:'wrist_turn', axis:'z', degrees:5}),
    ui.turnHelp],
  ['palm_delta', ui.moveAlongPalmAxis, () => ({command:'palm_delta', mm:10}),
    ui.palmHelp],
  ['approach', ui.approachPickedPoint, () => picked ? approachBody() :
    ({command:'approach', reference:$('ref').value, point_mm:null, step_mm:20, gap_mm:10}),
    ui.approachHelp],
  [
    'save_waypoint',
    ui.savePose,
    () => ({ command: 'save_waypoint', id: 'point_' + (state?.waypoints?.length || 1) }),
    ui.saveHelp,
  ],
  [
    'move_to_waypoint',
    ui.recallWaypoint,
    () => ({ command: 'move_to_waypoint', id: state?.waypoints?.at(-1) || 'home' }),
    ui.waypointHelp,
  ],
  [
    'wait',
    ui.advanceClock,
    () => ({ command: 'wait', seconds: 0.5 }),
    ui.timeHelp,
  ],
  [
    'finish',
    ui.finishAndScore,
    () => ({ command: 'finish' }),
    ui.finishHelp,
  ],
];
function show(title, big = false) {
  const d = $('modal');
  $('dialogTitle').textContent = title;
  $('contents').replaceChildren();
  d.classList.toggle('big', big);
  bigCam = null;
  if (!d.open) d.showModal();
  d.scrollTop = 0;
  return $('contents');
}
function dismiss() {
  bigCam = null;
  $('modal').close();
}
$('dismiss').onclick = dismiss;
$('modal').onclose = () => {
  bigCam = null;
};
function confirmAction(title, text, label, run) {
  const n = show(title);
  n.append(el('p', text));
  const a = el('div', undefined, 'dialogbuttons');
  a.append(
    btn(ui.cancel, dismiss),
    btn(
      label,
      () => {
        dismiss();
        run();
      },
      'primary',
    ),
  );
  n.append(a);
}
function hint(error = '') {
  localError = error;
  $('editorHint').textContent = error || ui.sendHint;
  $('editorHint').className = error ? 'bad' : '';
}
function edit(c) {
  editor.value = JSON.stringify(c).replace(
    /,(?="(?:position_mm|rpy_deg|delta_mm|delta_deg|quaternion_wxyz)")/g,
    ',\n',
  );
  hint();
  editor.focus();
  editor.setSelectionRange(editor.value.length, editor.value.length);
}
commands.forEach(([name, txt, sample], i) => {
  const b = btn(undefined, () => edit(sample()), 'cmd ' + (i < 3 ? 'read' : name === 'finish' ? 'end' : ''));
  b.append(el('code', name), el('span', txt));
  b.insertAdjacentHTML('beforeend', svg('chevron-right'));
  b.hidden = true;
  b.dataset.command = name;
  $('commands').append(b);
});
$('manual').onclick = () => {
  const n = show(ui.commandReference);
  n.append(el('p', ui.jsonHelp));
  commands.forEach(([name, txt, sample, help]) => {
    if (!supports(state, name)) return;
    const h = el('h3', name + '　' + txt),
      pre = el('pre', JSON.stringify(sample()));
    const b = btn(
      ui.useExample,
      () => {
        dismiss();
        edit(sample());
      },
      'quiet',
    );
    h.append('　', b);
    n.append(h, el('p', help), pre);
  });
};
$('pastePose').onclick = () => edit(example());
editor.oninput = () => hint();
$('format').onclick = () => {
  try {
    edit(JSON.parse(editor.value));
  } catch (e) {
    hint(ui.invalidJson + e.message);
  }
};
function segments(id, values, unit, current, set) {
  const root = $(id);
  for (const v of values) {
    const b = btn(v + unit, () => {
      set(v);
      if (supports(state,'dual')) configureDual(state, true);
      for (const q of root.children) q.setAttribute('aria-pressed', String(b === q));
    });
    b.setAttribute('aria-pressed', String(v === current));
    root.append(b);
  }
}
segments('mm', [5, 10, 20], ' mm', mm, (v) => (mm = v));
segments('deg', [2, 5, 10], '°', deg, (v) => (deg = v));
for (const rot of [false, true]) {
  const target = $(rot ? 'rotations' : 'translations'),
    labels = rot ? [ui.roll, ui.pitch, ui.yaw] : [ui.forward, ui.left, ui.up],
    opposite = [ui.back, ui.right, ui.down];
  for (let i = 0; i < 3; i++) {
    for (const dir of [1, -1]) {
      const caption = rot ? labels[i] : dir > 0 ? labels[i] : opposite[i];
      const b = btn(
        undefined,
        () => {
          const v = [0, 0, 0];
          v[i] = dir * (rot ? deg : mm);
          send({ command: 'move_delta', frame: 'base', [rot ? 'delta_deg' : 'delta_mm']: v });
        },
        'controllable',
      );
      b.dataset.axis = i;
      const code = (rot ? 'RPY' : 'XYZ')[i] + (dir > 0 ? '+' : '−');
      b.append(el('span', caption), el('strong', code));
      b.setAttribute('aria-label', caption + ' ' + code);
      target.append(b);
    }
  }
}
$('refresh').onclick = () => send({ command: 'observe' });
$('readPose').onclick = () => send({ command: 'motion_state' });
$('home').onclick = () => send({ command: 'move_to_waypoint', id: 'home' });
for (const action of ['open', 'close']) $(action).onclick = () => send({ command: 'gripper', action });
$('wait').onclick = () => send({ command: 'wait', seconds: 0.5 });
$('finish').onclick = () => send({ command: 'finish' });
$('send').onclick = () => {
  try {
    const raw = editor.value.trim();
    if (!raw.startsWith('{')) {
      const parts = raw.split(/[\s,，]+/);
      if (!(parts.length === 6 || (parts.length===3 && state.hand_names?.length)) || !parts.every(x => /^[+-]?(?:\d+\.?\d*|\.\d+)$/.test(x) && Number.isFinite(Number(x)))) {
        return hint(ui.enterXyzXyzRpyOrJson);
      }
      const values = parts.map(Number);
      return send({command:'move_to', frame:'base', position_mm:values.slice(0,3), ...(values.length===6?{rpy_deg:values.slice(3)}:{})}, 'json');
    }
    const
      c = JSON.parse(raw);
    send(c, 'json', false, raw);
  } catch (e) {
    hint(ui.invalidJson + e.message);
  }
};
editor.onkeydown = (e) => {
  if ((e.metaKey || e.ctrlKey) && e.key === 'Enter' && !e.repeat) {
    e.preventDefault();
    $('send').click();
  }
};
document.addEventListener('keydown', (e) => {
  if (e.repeat && e.target instanceof HTMLButtonElement && ['Enter', ' '].includes(e.key)) e.preventDefault();
});
