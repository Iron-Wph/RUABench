'use strict';
const digits = {thumb:ui.thumb,index:ui.index,middle:ui.middle,ring:ui.ring,pinky:ui.little};
const touchText = p => p.contacts == null ? ui.noTouchData : p.contacts.length ? p.contacts.map(k=>digits[k]||k).join(' ')+ui.contact : ui.noContact;
const xyzText = v => v ? v.map(x=>fmt(x)).join('   ') : '—';
const group = $('group');
for (const [key,label] of Object.entries(digits)) {
  const b=btn(undefined,()=>{group.value=key;drawHand(state);lock()},'digit');
  b.id='digit-'+key;
  b.append(el('b',label),el('code','—'),el('span','—'));
  $('fingers').append(b);
}
group.onchange=()=>{drawHand(state);lock()};
$('armgroup').onclick=()=>{group.value='arm';group.onchange()};
function pairDist(p){
  const t=p.tips_mm;
  return Math.hypot(...t.index.map((x,i)=>x-t.thumb[i]));
}
for(const [label,centers_mm] of [[ui.open,65],[ui.preGrip,43],[ui.pinchPose,29],[ui.tighten,20]]){
  const b=btn(label+' '+centers_mm,()=>send({command:'finger_pair',centers_mm}),'controllable');
  b.title=ui.pinchHelp;
  $('pairBtns').append(b);
}
for(const [label,axis] of [[ui.wristTurn,'z'],[ui.pitch,'y'],[ui.tilt,'x']]){
  for(const dir of [-1,1]){
    const b=btn(label+(dir<0?'−':'+'),()=>send({command:'wrist_turn',axis,degrees:dir*parseInt($('turnStep').value,10)}),'controllable');
    b.title=ui.wristHelp+axis+ui.wristAxis;
    $('turnBtns').append(b);
  }
}
const shapes = {open:ui.release,ready:ui.preBend,half:ui.halfGrip,hook:ui.hook,pinch:ui.pinchPose,fist:ui.fist};
for(const [preset,label] of Object.entries(shapes)){
  const b=btn(label,()=>send({command:'hand_pose',preset}),'controllable');
  b.title=label+ui.presetHint;
  $('poses').append(b);
}
$('extendPalm').onclick=()=>send({command:'palm_delta',mm});
$('pullPalm').onclick=()=>send({command:'palm_delta',mm:-mm});
$('baseMode').onclick=()=>{
  const on=document.body.classList.toggle('rotateMode');
  $('baseMode').textContent=on?ui.showBaseRotation:ui.hideBaseRotation;
};
const tipNames={...digits,pinch:ui.pinchCenter,palm:ui.palm};
let picked=null, selectedId='';
function updateApproach(){
  const p=state?.pose, ref=$('ref').value, target=picked?.data?.point_mm;
  const origin=p?.tips_mm?.[ref] || p?.[ref+'_mm'];
  const b=$('approach');
  b.disabled=true;
  $('palmStep').textContent=mm+' mm';
  for (const row of $('samples').children) if(row.dataset.id)row.setAttribute('aria-pressed',String(row.dataset.id===picked?.id));
  if(!target || !origin){
    $('refDist').textContent=target?ui.referenceUnavailable:ui.clickAViewToPick;
    $('pickInfo').textContent=ui.approachHint;
    b.textContent=ui.approachOneStep;
    return;
  }
  const diff=target.map((x,i)=>x-origin[i]), dist=Math.hypot(...diff);
  const step=Math.min(+$('stride').value,Math.max(0,dist-Number($('gapSize').value)));
  $('refDist').textContent=ui.distance+fmt(dist)+' mm';
  $('pickInfo').textContent='#'+picked.seq+' · '+fmt(picked.data.pose.sim_s,1)+ui.sFixedPoint+vec(target,x=>fmt(x,0));
  b.textContent=step<.5?ui.withinClearance:tipNames[ref]+ui.approach+fmt(step)+ui.holdOrientation;
  b.disabled=step<.5 || !network || state.phase!=='ready' || sending || state.busy || !!uncertain || state.stale;
}
function approachBody(){
  return {command:'approach',reference:$('ref').value,point_mm:picked.data.point_mm,step_mm:Number($('stride').value),gap_mm:Number($('gapSize').value)};
}
$('approach').onclick=()=>send(approachBody());
for(const id of ['ref','gapSize','stride'])$(id).onchange=updateApproach;
function sketch(s){
  const p=s.pose, data=p?.hand_deg;
  $('tipLabel').textContent=p?.tip_source==='urdf'?ui.estXyzMm:ui.padXyzMm;
  $('touchLabel').textContent=p?.contacts==null?ui.touchOff:ui.forceN;
  $('bones').replaceChildren();
  if(!data)return;
  const q=Object.fromEntries(s.hand_names.map((n,i)=>[n.replace(/^(right|left)_/,''),data[i]]));
  const ns='http://www.w3.org/2000/svg';
  Object.keys(digits).forEach((key,i)=>{
    const thumb=i===0;
    let x=thumb?32:36+(i-1)*18, y=thumb?100:73;
    const joints=thumb?['CMC_FE','MCP_FE','IP']:['MCP_FE','PIP','DIP'];
    let angle=0;
    const color=p.contacts?.includes(key)?'#c76a14':group.value===key?'#007a72':'#7298a0';
    const line=document.createElementNS(ns,'path');
    let d='M'+x+' '+y;
    joints.forEach((joint,k)=>{
      angle+=(q[key+'_'+joint] || 0)*Math.PI/180;
      const len=[38,53,61,56,43][i]*[.45,.32,.23][k];
      x+=len*(thumb?-.60*Math.cos(angle):.19*Math.sin(angle));
      y-=len*(thumb?.84:1)*Math.cos(angle);
      d+=' L'+x+' '+y;
    });
    line.setAttribute('d',d);line.setAttribute('stroke',color);
    const dot=document.createElementNS(ns,'circle');
    dot.setAttribute('cx',x);dot.setAttribute('cy',y);dot.setAttribute('r',4);dot.setAttribute('fill',color);
    $('bones').append(line,dot);
  });
}
function moveReport(d, body){
  if (body.command==='approach') {
    const tip=d.pose.tips_mm?.[body.reference] || d.pose[body.reference+'_mm'];
    if(tip && d.distance_mm!=null){
      const end=Math.hypot(...body.point_mm.map((v,i)=>v-tip[i]));
      const gain=d.distance_mm-end;
      return ui.distanceToPoint+fmt(d.distance_mm)+' → '+fmt(end)+' mm · '+(gain<0?ui.away:ui.approach)+fmt(Math.abs(gain))+' mm';
    }
  }
  const from=d.before.position_mm;
  const want=d.target_mm.map((v,i)=>v-from[i]);
  const actual=d.pose.position_mm.map((v,i)=>v-from[i]);
  const length=Math.hypot(...want);
  if(length<.1)return ui.offset+fmt(d.error_mm)+ui.rotationOffset+fmt(d.error_deg)+'°';
  const along=want.reduce((sum,x,i)=>sum+x*actual[i],0)/length;
  const axis=want.findIndex(v=>Math.abs(Math.abs(v)-length)<.01);
  const direction=axis<0?ui.towardTarget:'XYZ'[axis]+(want[axis]>0?'+':'−');
  return direction+' '+fmt(length)+ui.moved+fmt(along)+ui.mmError+fmt(d.error_mm)+' mm / '+fmt(d.error_deg)+'°';
}
$('copyhand').onclick=()=>edit(commands.find(([id])=>id==='hand_abs')[2]());
$('armSelect').onchange=()=>{
  const arm=$('armSelect').value;
  $('armSelect').value=state.arm;
  if (arm !== state.arm) send({command:'select_arm',arm});
};
