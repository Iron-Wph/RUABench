'use strict';
// Physical keys, in the same axis convention as the base-frame controls.
const keysText = typeof module === 'undefined' ? ui : require('../locales/en.json');
function supports(state, command) {
  return !!state?.commands?.includes(command);
}
function keyBindings(state, mm, deg, wrist) {
  const keys = {};
  const put = (key, label, body) => { if (supports(state, body.command)) keys[key] = {label, body}; };
  for (const [i, pair] of ['WS','AD','RF','UO','IP','JL'].entries()) {
    for (const [j, key] of [...pair].entries()) {
      const v = [0,0,0], step = i < 3 ? mm : deg;
      v[i % 3] = j ? -step : step;
      put(key, 'XYZRPY'[i] + (j ? '−' : '+') + step + (i < 3 ? ' mm' : '°'),
          {command:'move_delta', frame:'base', [i < 3 ? 'delta_mm' : 'delta_deg']:v});
    }
  }
  if(state.mode==='offline')put(']', keysText.step05S, {command:'wait',seconds:0.5});
  put(',', keysText.readState, {command:'motion_state'});
  if (supports(state, 'gripper')) {
    put('Z',keysText.openGripper,{command:'gripper',action:'open'});
    put('X',keysText.closeGripper,{command:'gripper',action:'close'});
  }
  for (const [key,preset,label] of [['Z','open',keysText.extendLabel],['X','fist',keysText.fist],['Y','ready',keysText.preBend],
      ['B','hook',keysText.hook],['M','half',keysText.halfGrip],['N','pinch',keysText.pinchShortcut]])
    put(key,label,{command:'hand_pose',preset});
  put('H',keysText.extend,{command:'palm_delta',mm});
  put('V',keysText.retract,{command:'palm_delta',mm:-mm});
  if (supports(state,'finger_pair') || supports(state,'wrist_turn')) {
    [65,43,29,20].forEach((centers_mm,i) => put('7890'[i], keysText.pinchDistance+centers_mm+' mm',
      {command:'finger_pair',centers_mm}));
    for (const [pair,axis,label] of [['QE','z',keysText.wristTurn],['TG','y',keysText.pitch],['C;','x',keysText.tilt]])
      [...pair].forEach((key,i)=>put(key,label+(i?'+':'−')+wrist+'°',
        {command:'wrist_turn',axis,degrees:i?wrist:-wrist}));
  }
  return keys;
}
function physicalKey(e) {
  if (e.defaultPrevented || e.repeat || e.isComposing || e.keyCode===229 ||
      e.ctrlKey || e.metaKey || e.altKey || e.shiftKey) return '';
  if (/^Key[A-Z]$/.test(e.code) || /^Digit[0-9]$/.test(e.code)) return e.code.slice(-1);
  return {Period:'.',BracketRight:']',Comma:',',Semicolon:';',Slash:'/',Escape:'Escape'}[e.code] || '';
}
if (typeof module !== 'undefined') module.exports={supports,keyBindings,physicalKey};
