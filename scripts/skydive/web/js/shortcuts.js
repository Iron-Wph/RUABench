'use strict';
let keyMode=false;
function keyLegend(s) {
  const rows=[];
  if (supports(s,'move_delta')) rows.push(
    ['W/S · A/D · R/F',ui.translationLegend],['U/O · I/P · J/L',ui.baseRollPitchYaw],
    ['1 / 2 / 3',ui.move51020Mm],['4 / 5 / 6',ui.rotate2510]);
  if (supports(s,'motion_state')) rows.push([',',ui.readArmState]);
  if (supports(s,'wait') && s.mode==='offline') rows.push([']',ui.advanceSimulation05S]);
  if (supports(s,'gripper')) rows.push(['Z / X',ui.openCloseGripper]);
  if (supports(s,'hand_pose')) rows.push(['Z / X',ui.fistLegend],['Y / B / M / N',ui.shapeLegend]);
  if (supports(s,'finger_pair')) rows.push(['7 / 8 / 9 / 0',ui.spacingLegend]);
  if (supports(s,'wrist_turn')) rows.push(['Q/E · T/G · C/;',ui.wristLegend]);
  if (supports(s,'palm_delta')) rows.push(['H / V',ui.extendRetractPalm]);
  if (supports(s,'approach')) rows.push(['.',ui.approachLegend]);
  return rows;
}
function setKeys(on) {
  keyMode=on;
  $('keyMode').setAttribute('aria-pressed',String(on));
  $('keyMode').textContent=on?ui.keysOnEsc:ui.keysOffK;
  $('keyStrip').hidden=!on;
  $('keyLast').textContent=on?ui.oneTapPerStep:'';
}
$('keyMode').onclick=()=>setKeys(!keyMode);
$('keyHelp').onclick=()=>{
  const n=show(ui.keyboardControls+(state?.robot || ui.waitingForConnection));
  n.append(el('p',ui.keyHelp));
  for(const [key,label] of keyLegend(state)){
    const row=el('div',undefined,'keyRow');
    row.append(el('kbd',key),el('span',label)); n.append(row);
  }
  n.append(el('p',ui.keySafety));
};
window.addEventListener('blur',()=>setKeys(false));
document.addEventListener('visibilitychange',()=>{if(document.hidden)setKeys(false)});
document.addEventListener('keydown',e=>{
  const key=physicalKey(e);
  if(!key || document.hidden || $('modal').open) return;
  if(e.target.isContentEditable || e.target.closest('input,textarea,select,[role="textbox"]')){
    if(key==='Escape')e.target.blur();
    return;
  }
  if(key==='/'){e.preventDefault();$('keyHelp').click();return}
  if(key==='K'||key==='Escape'){
    if(key==='Escape'&&!keyMode)return;
    e.preventDefault();setKeys(key==='K'&&!keyMode);return;
  }
  if(!keyMode || !state)return;
  if(supports(state,'move_delta') && /^[1-6]$/.test(key)){
    e.preventDefault();
    const step=$(+key<=3?'mm':'deg').children[(+key-1)%3];
    step.click();$('keyLast').textContent=step.textContent;return;
  }
  const approach=key==='.'&&supports(state,'approach');
  const binding=keyBindings(state,mm,deg,parseInt($('turnStep').value,10))[key];
  if(!binding&&!approach)return;
  e.preventDefault();
  const note=$('keyLast');
  if(!network || state.phase!=='ready'|| !state.episode || state.stale || sending || state.busy || uncertain){
    note.textContent=state.busy||sending?ui.busyNotSent:ui.notReadyNotSent;return;
  }
  if(approach && ($('approach').disabled || !picked?.data?.point_mm)){
    note.textContent=ui.clearanceHint;return;
  }
  note.textContent=key+' · '+(approach?ui.approachLabel:binding.label);
  send(approach?approachBody():binding.body,'keyboard');
});
