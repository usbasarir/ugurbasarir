// Time in seconds from the clock's first frame. Distances are fractions of the frame.
// Paint back to front. The caller supplies each layer's original layout and artwork.
module.exports = function clockReveal(time, duration=2) {
  const t=time*2/duration;
  const ease=(a,b)=>{
    const x=Math.min(1,Math.max(0,(t-a)/(b-a)));
    return x*x*(3-2*x);
  };
  const layers=[];
  function add(name,a,b,x,y,fade=false){
    const p=ease(a,b);
    layers.push({name,dx:x*(1-p),dy:y*(1-p),alpha:fade?p:1});
  }
  add('room',.50,1.22,0,-82/360,true);
  add('rearLeft',.57,1.26,-235/640,0,true);
  add('rearRight',.57,1.26,270/640,0,true);
  add('lead',.76,1.53,0,349/360);
  add('left',.96,1.67,-222/640,22/360);
  add('right',1.05,1.78,233/640,17/360);
  add('table',.68,1.34,0,93/360);
  for(let i=0;i<3;i++)add('prop'+i,1.10+i*.07,1.67+i*.07,0,165/360);
  const hit=ease(0,.59),exit=ease(.57,1.29);
  return {layers,zoom:1.102-.062*ease(.52,2),clock:{centerX:.5,centerY:.5+348/360*exit,scale:.86+.16*hit,minuteAngle:-2*Math.PI*(1-hit),hourAngle:-.52*(1-hit)},settle:ease(1.75,1.96)};
};
