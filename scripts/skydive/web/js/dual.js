'use strict';
function orderedArms(arms) {
  return arms.includes('left') && arms.includes('right') ? ['left','right'] : arms;
}
function armName(id) {
  return id === 'left' ? ui.leftArm : id === 'right' ? ui.rightArm : id;
}
function dualMeasurement(d, cmd, arm) {
  if (cmd.command === 'gripper') return ui.gap + fmt(d.before.gripper_mm) + ' → ' + fmt(d.pose.gripper_mm) + ' mm';
  if (cmd.joint) {
    const hand = cmd.command === 'hand_delta';
    const i = state.dual[arm][hand ? 'hand_names' : 'arm_names'].indexOf(cmd.joint);
    const field = hand ? 'hand_deg' : 'arm_deg';
    return cmd.joint + ' ' + fmt(d.before[field][i],2) + '° → ' + fmt(d.pose[field][i],2) + '°';
  }
  if (cmd.command.startsWith('hand_')) {
    const diff = d.pose.hand_deg.map((x,i) => Math.abs(x - d.before.hand_deg[i]));
    return ui.maxFingerChange + fmt(Math.max(...diff)) + '° · ' + touchText(d.pose);
  }
  const i = cmd.delta_mm?.findIndex(x=>x!==0) ?? -1;
  if (i >= 0) {
    const movement = d.pose.position_mm[i] - d.before.position_mm[i];
    return 'Δ' + 'XYZ'[i] + ' ' + (movement>0?'＋':'') + fmt(movement,3) + ui.deltaError + fmt(d.error_mm,2) + ' mm';
  }
  if (cmd.delta_deg) {
    return ui.turn + fmt(rotationDistance(d.before,d.pose),2) + ui.angleMiss + fmt(d.error_deg,2) + '°';
  }
  return ui.positionError + fmt(d.error_mm,2) + ui.orientationMiss + fmt(d.error_deg,2) + '°';
}
function dualOptions(profile) {
  const choices = [];
  if (supports(profile, 'move_delta')) {
    for (const [i, axis] of ['X','Y','Z',ui.roll,ui.pitch,ui.yaw].entries()) {
      const rot = i >= 3, step = rot ? deg : mm;
      for (const dir of [1, -1]) {
        const v = [0, 0, 0];
        v[i%3] = dir * step;
        const label = axis + (dir>0?'＋':'−') + step + (rot?'°':' mm');
        choices.push([label, {command:'move_delta', frame:'base', [rot?'delta_deg':'delta_mm']:v}]);
      }
    }
  }
  if (supports(profile,'gripper')) {
    for (const action of ['open','close']) choices.push([action==='open'?ui.openGripper:ui.closeGripper, {command:'gripper',action}]);
  }
  if (supports(profile,'hand_pose')) {
    for (const [preset, name] of Object.entries(shapes)) choices.push([name, {command:'hand_pose',preset}]);
  }
  if (supports(profile,'hand_delta') && !supports(profile,'hand_pose')) {
    for (const joint of profile.hand_names) {
      for (const degrees of [1,-1]) choices.push([joint+(degrees>0?' ＋1°':' −1°'), {command:'hand_delta',joint,degrees}]);
    }
  }
  if (supports(profile,'joint_delta')) {
    for (const [i,joint] of profile.arm_names.entries()) {
      for (const degrees of [1,-1]) choices.push([ui.joint+(i+1)+(degrees>0?' ＋1°':' −1°'), {command:'joint_delta',joint,degrees}]);
    }
  }
  return choices;
}
function dualExample() {
  const selected = dualBody();
  if (selected) return selected;
  const bothMove = state.arms.every(k=>supports(state.dual[k],'move_delta'));
  return {command:'dual', arms:Object.fromEntries(orderedArms(state.arms).map(k=>{
    if (bothMove) return [k, {command:'move_delta',frame:'base',delta_mm:[0,0,mm]}];
    const choice = dualOptions(state.dual[k])[0];
    return [k, choice ? choice[1] : {command:'hand_abs',angles_deg:state.arm_poses[k].hand_deg}];
  }))};
}
function dualBody() {
  if (!supports(state,'dual')) return null;
  const entries = [...$('armActions').querySelectorAll('select')].map(select =>
    [select.dataset.arm, select.value ? JSON.parse(select.value) : null]);
  if (entries.length!==2 || entries.some(([,cmd])=>!cmd)) return null;
  if ((entries[0][1].command==='move_delta') !== (entries[1][1].command==='move_delta')) return null;
  return {command:'dual',arms:Object.fromEntries(entries)};
}
function configureDual(s, keep=false) {
  $('dual').hidden = !supports(s,'dual');
  const previous = [...$('armActions').querySelectorAll('select')].map(e=>e.selectedIndex);
  $('armActions').replaceChildren();
  if ($('dual').hidden) return;
  $('peerNotice').hidden = s.planning_obstacles === 'robot_self_peer_and_fixed_surfaces';
  const refresh = () => {
    const complete = [...$('armActions').querySelectorAll('select')].every(e=>e.value);
    $('dualHint').textContent = complete && !dualBody() ? ui.pairMismatch : ui.pairHint;
    lock();
  };
  for (const [i, arm] of orderedArms(s.arms).entries()) {
    const label = el('label',armName(arm));
    const select = el('select',undefined,'controllable');
    select.dataset.arm = arm;
    select.add(new Option(ui.selectAction,''));
    const options = dualOptions(s.dual[arm]);
    for (const [title,cmd] of options) select.add(new Option(title,JSON.stringify(cmd)));
    if (!options.length) select.options[0].text = ui.editTheDualCommand;
    if (keep) select.selectedIndex = previous[i] || 0;
    select.onchange = refresh;
    label.append(select);
    $('armActions').append(label);
  }
  refresh();
}
$('dualSend').onclick = () => {
  const body = dualBody();
  if (body && !$('dualSend').disabled) send(body);
};
