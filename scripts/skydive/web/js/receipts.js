'use strict';
function describe(c) {
  if (c.command === 'move_delta') {
    const i = [...(c.delta_mm || [0, 0, 0]), ...(c.delta_deg || [0, 0, 0])].findIndex((x) => x);
    return (
      (i < 3 ? 'XYZ'[i] : 'RPY'[i - 3]) +
      ' ' +
      sign(i < 3 ? c.delta_mm[i] : c.delta_deg[i - 3]) +
      (i < 3 ? ' mm' : '°')
    );
  }
  if(c.command==='dual')return orderedArms(Object.keys(c.arms)).map(arm=>armName(arm)+' '+(describe(c.arms[arm])||c.arms[arm].command)).join(' · ');
  if(c.command==='select_arm')return c.arm;
  if(c.command==='finger_pair')return ui.padSpacing+c.centers_mm+' mm';
  if(c.command==='wrist_turn')return ui.local+c.axis+' '+sign(c.degrees)+'°';
  if(c.command==='hand_pose')return shapes[c.preset];
  if(c.command==='approach')return tipNames[c.reference]+ui.alignment;
  if(c.command==='palm_delta')return ui.palmAxisLabel+sign(c.mm)+' mm';
  if (c.joint) return c.joint.replace('right_','')+' '+sign(c.degrees)+'°';
  if (c.command === 'gripper') return c.action === 'open' ? ui.open : ui.close;
  if (c.command === 'wait') return c.seconds + ' s';
  if (c.command === 'point') return c.u + ', ' + c.v;
  return c.id || '';
}
function rotationDistance(b, p) {
  const dot = b.quaternion_wxyz.reduce((sum, x, i) => sum + x * p.quaternion_wxyz[i], 0);
  return (2 * Math.acos(Math.min(1, Math.abs(dot))) * 180) / Math.PI;
}
function delta(d) {
  const p = d.pose,
    b = d.before;
  const xyz = p.position_mm.map((x, i) => x - b.position_mm[i]);
  const angle = rotationDistance(b,p);
  return (
    'ΔXYZ ' +
    vec(xyz, sign) +
    ui.mmAngle +
    fmt(angle) +
    '°' + (p.hand_deg ? ' · ' + touchText(p) : ui.gripperLabel + sign(p.gripper_mm - b.gripper_mm) + ' mm')
  );
}
function receipt(rows) {
  const r = rows[0],
    key = r ? r.id + r.phase : 'empty';
  if (lastReceipt === key || (lastReceipt === 'reject' && localError)) return;
  lastReceipt = key;
  const n = $('latest');
  n.replaceChildren();
  n.scrollTop = 0;
  if (!r) {
    n.append(el('div', ui.noCommands, 'idle'));
    return;
  }
  const box = el('div', undefined, 'result'),
    line = el('div', undefined, 'line');
  const status = el(
    'span',
    phases[r.phase] || r.phase,
    'tag ' + (r.error ? 'bad' : r.phase === 'done' ? 'good' : 'wait'),
  );
  if (r.body.command === 'dual' || r.data?.arm_poses) box.classList.add('paired');
  line.append(
    el('small', '#' + r.seq + (r.source==='keyboard'?ui.keyboard:'')),
    el('code', r.body.command),
    el('small', describe(r.body), 'summary'),
    el('span', undefined, 'stretch'),
    status,
  );
  box.append(line);
  n.append(box);
  const d = r.data;
  if (d?.arms && r.body.command === 'dual') {
    for (const arm of orderedArms(Object.keys(d.arms))) {
      box.append(el('p', armName(arm) + '　' + dualMeasurement(d.arms[arm], r.body.arms[arm], arm), 'measure'));
    }
  } else if (d?.arm_poses && r.body.command === 'motion_state') {
    for (const arm of orderedArms(Object.keys(d.arm_poses))) {
      const pose = d.arm_poses[arm];
      const tool = pose.hand_deg ? touchText(pose) : pose.gripper_mm != null ? ui.gap+fmt(pose.gripper_mm)+' mm' : '';
      box.append(el('p', armName(arm) + '　XYZ ' + vec(pose.position_mm) + ' mm　' + tool, 'measure'));
    }
  } else if(d?.pose?.pinch_mm && d.before?.pinch_mm && (r.body.command==='wrist_turn' || (r.body.command==='finger_pair' && [d.pose,d.before].every(p=>p.tips_mm?.thumb && p.tips_mm?.index)))){
    const drift=Math.hypot(...d.pose.pinch_mm.map((x,i)=>x-d.before.pinch_mm[i]));
    const label=r.body.command==='finger_pair' ? ui.estSpacing+fmt(pairDist(d.before))+' → '+fmt(pairDist(d.pose))+' mm' : ui.angleError+fmt(d.error_deg)+'°';
    box.append(el('p',label+ui.centerDrift+fmt(drift)+' mm','measure'));
    if(r.body.command==='finger_pair'){
      const deviation=pairDist(d.pose)-r.body.centers_mm;
      box.append(el('small',ui.targetOffset+sign(Number(deviation.toFixed(1)))+ui.gripCheck));
    }
  } else if (d?.pose && d.before && r.body.joint) {
    const arm = r.body.command === 'joint_delta';
    const i = (arm ? state.arm_names : state.hand_names).indexOf(r.body.joint);
    const field = arm ? 'arm_deg' : 'hand_deg';
    const start = d.before[field][i], end = d.pose[field][i];
    box.append(el('p', ui.measured + fmt(start,2) + '° → ' + fmt(end,2) + '°' + (arm ? '' : ' · ' + touchText(d.pose)), 'measure'));
  } else if (d?.pose?.hand_deg && ['hand_abs','hand_pose'].includes(r.body.command)) {
    const errors = d.pose.hand_deg.map((x,i) => Math.abs(x-(d.angles_deg||r.body.angles_deg)[i]));
    box.append(el('p', d.pose.hand_deg.length + ui.jointsMaxError + fmt(Math.max(...errors),2) + '° · ' + touchText(d.pose), 'measure'));
  } else if (d?.point_mm) {
    const s = ui.surfaceXyz + vec(d.point_mm) + ' mm';
    $('probeLabel').textContent =
      (d.camera === 'wrist' ? ui.wrist : ui.global) + ' #' + d.frame_id + ' [' + d.pixel.join(', ') + ']　' + s;
    if ($('bigLabel')) $('bigLabel').textContent = $('probeLabel').textContent;
    box.append(el('p', s, 'measure'));
  } else if (
    d?.before &&
    d.pose &&
    !['observe', 'wait', 'save_waypoint', 'finish'].includes(r.body.command)
  ) {
    const spatial = d.target_mm && d.pose.hand_deg && d.error_mm!=null;
    box.append(el('p', spatial?moveReport(d,r.body):delta(d), 'measure'));
    if(spatial && d.error_mm>8 && d.warning) {
      const shift=Math.hypot(...d.pose.position_mm.map((x,i)=>x-d.before.position_mm[i]));
      box.append(el('p',d.reference?ui.palmError+fmt(d.error_mm)+ui.mmRetreatOrReorient:shift<4?ui.blockedHint:ui.targetMissed,'bad'));
    }
  } else if (d?.pose)
    box.append(
      el('p', 'XYZ ' + vec(d.pose.position_mm) + ' mm · ' + (d.pose.hand_deg ? touchText(d.pose) : ui.gap + fmt(d.pose.gripper_mm) + ' mm'), 'measure'),
    );
  if (r.error && !(d?.pose?.hand_deg && d.error_mm>8 && d.warning)) box.append(el('p', r.error, 'bad'));
  for (const prev of rows.slice(1, 3)) {
    const b = btn(undefined, () => showRecord(prev), 'logitem');
    b.append(
      el('span', '#' + prev.seq),
      el('code', prev.body.command),
      el('span', describe(prev.body)),
      el('span', undefined, 'stretch'),
      el('span', phases[prev.phase], prev.error ? 'bad' : ''),
    );
    n.append(b);
  }
  line.title = ui.inspectAction;
  line.onclick = () => showRecord(r);
}
function showRecord(r) {
  const n = show(ui.command + r.seq + ' · ' + phases[r.phase]);
  n.append(
    el('pre', JSON.stringify(r.body, null, 2)),
    btn(
      ui.loadInEditor,
      () => {
        edit(r.body);
        dismiss();
      },
      'quiet',
    ),
    el('pre', JSON.stringify(r, null, 2)),
  );
}
$('log').onclick = async () => {
  const n = show(ui.episodeHistory);
  try {
    const data = await request('/history');
    const dl = el('a', ui.downloadJson);
    dl.href = '/history';
    dl.download = 'RUABench-' + data.run.run + '.json';
    n.append(dl);
    if (!data.actions.length) n.append(el('p', ui.emptyHistory));
    for (const rec of data.actions.reverse()) {
      const r = el('details');
      r.append(
        el(
          'summary',
          '#' +
            rec.seq +
            '   ' +
            rec.received.slice(11, 19) +
            '   ' +
            rec.body.command +
            '   ' +
            describe(rec.body) +
            '　' +
            phases[rec.phase],
        ),
        el('pre', JSON.stringify(rec, null, 2)),
      );
      n.append(r);
    }
  } catch (e) {
    n.append(el('p', e.message, 'bad'));
  }
};
