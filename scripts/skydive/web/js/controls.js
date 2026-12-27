'use strict';
function configureControls(s) {
  configureDual(s);
  const has = command => supports(s, command);
  const hand = s.hand_names || [];
  document.body.classList.toggle('dex', !!hand.length);
  $('armSelect').hidden = !has('select_arm');
  $('armSelect').replaceChildren(...(s.arms || []).map(a => new Option(ui.arm + a, a)));
  if (s.arm) $('armSelect').value = s.arm;
  $('handSize').textContent = hand.length + ui.joints;
  $('handTitle').textContent = s.robot || ui.dexterousHand;
  $('keyTips').textContent = [
    has('move_delta') && ui.translationKeys,
    has('gripper') && ui.gripKeys,
    has('hand_pose') && ui.poseKeys,
    has('finger_pair') && ui.pinchKeys,
    has('wrist_turn') && ui.turnKeys,
    has('approach') && ui.approachKey,
    ui.stateKey,
  ].filter(Boolean).join(' · ');
  for (const [selector, cmd] of [
    ['.grip','gripper'], ['.postures','hand_pose'], ['.palmtools','palm_delta'],
    ['#copyhand','hand_abs'], ['#armgroup','joint_delta'], ['#home','move_to_waypoint'],
    ['#pairBtns','finger_pair'], ['#turnBtns','wrist_turn'], ['#pastePose','move_to'],
    ['.move','move_delta'], ['.rotate','move_delta'], ['.refOptions','approach'],
    ['#pickInfo','approach'], ['#approach','approach'],
  ]) document.querySelector(selector).hidden = !has(cmd);
  $('wait').hidden = !has('wait') || s.mode !== 'offline';
  $('pinchTools').hidden = !has('finger_pair') && !has('wrist_turn');
  document.querySelector('.approachPanel').hidden = !has('approach') && $('pinchTools').hidden;
  $('pairDist').textContent = '';
  $('ref').replaceChildren(...(s.references || []).map(k => new Option(tipNames[k], k)));
  $('gapSize').value = has('finger_pair') ? '10' : '30';
  $('handTelemetry').hidden = !hand.length;
  document.querySelector('.handlayout').hidden = !has('hand_pose');
  document.querySelector('.handpanel').hidden = !hand.length && !has('joint_delta');
  const groups = [];
  if (has('joint_delta')) groups.push(new Option(ui.armLabel,'arm'));
  if (has('hand_delta')) {
    groups.push(new Option(ui.allFingers,'hand'));
    for (const [key,label] of Object.entries(digits)) {
      if (hand.some(n => n.includes('_'+key+'_'))) groups.push(new Option(label,key));
    }
  }
  group.replaceChildren(...groups);
  if (groups.some(opt => opt.value === 'index')) group.value = 'index';
  document.querySelector('.jointhead').hidden = !groups.length;
  $('joints').hidden = !groups.length;
  for (const b of $('commands').children) {
    b.hidden = !has(b.dataset.command);
  }
  $('manual').disabled = !s.commands?.length;
  for (const key of ['external','wrist']) {
    const strip = $(key).closest('article').querySelector('h2');
    strip.lastChild.textContent = (key === 'external' ? ui.globalCamera : ui.wristCamera) +
      (s.camera_sources?.[key] && s.camera_sources[key] !== key ? ' · ' + s.camera_sources[key] : '');
  }
}
function drawHand(s) {
  const dex=!!s.hand_names?.length, p=s.pose;
  if(!$('pinchTools').hidden && p?.tips_mm?.index && p.tips_mm.thumb)
    $('pairDist').textContent=ui.padSpacingLabel+fmt(pairDist(p))+' mm';
  $('robot').textContent=s.robot || ui.waitingForConnection;
  editor.placeholder=dex?ui.xYZOrXY:'X Y Z R P Y';
  $('efflabel').textContent=dex?ui.handContact:supports(s,'gripper')?ui.gapMm:ui.toolState;
  document.querySelector('.shortHelp').textContent=dex?ui.handPoseHint:ui.poseHint;
  if(dex) sketch(s);
  $('copyhand').disabled=!p?.hand_deg;
  for(const key of Object.keys(digits)){
    const b=$('digit-'+key), force=p?.force_n?.[key];
    b.children[1].textContent=xyzText(p?.tips_mm?.[key]);
    b.children[2].textContent=force==null?'—':fmt(force,2);
    b.classList.toggle('touching',!!p?.contacts?.includes(key));
    b.setAttribute('aria-pressed',String(group.value===key));
  }
  $('palm').textContent=xyzText(p?.palm_mm);
  $('pinch').textContent=xyzText(p?.pinch_mm);
  const arm=group.value==='arm', names=(arm?s.arm_names:s.hand_names)||[], box=$('joints');
  const limits=arm?s.arm_limits_deg:s.hand_limits_deg;
  const tag=JSON.stringify([s.run,s.arm,group.value,names]);
  if(box.dataset.tag!==tag){
    box.dataset.tag=tag;box.replaceChildren();
    names.forEach((joint,i)=>{
      if(!arm && group.value!=='hand' && !joint.includes('_'+group.value+'_'))return;
      const row=el('div',undefined,'jointrow');
      row.dataset.index=i;
      const label=joint.replace(/^(right|left)_/,'').replace(group.value+'_','');
      row.title=joint;
      const step=dir=>send({command:arm?'joint_delta':'hand_delta',joint,degrees:dir*parseInt($('step').value,10)});
      const minus=btn('−',()=>step(-1),'controllable'),plus=btn('+',()=>step(1),'controllable');
      minus.setAttribute('aria-label',joint+ui.decrease);plus.setAttribute('aria-label',joint+ui.increase);
      const range=limits?.[i];
      row.append(el('code',label),el('small',range?range.map(x=>fmt(x,0)).join('…')+'°':'—'),el('b','—'),minus,plus);
      box.append(row);
    });
  }
  for(const row of box.children){
    const v=(arm?p?.arm_deg:p?.hand_deg)?.[row.dataset.index];
    row.children[2].textContent=v==null?'—':fmt(v,2)+'°';
  }
}
