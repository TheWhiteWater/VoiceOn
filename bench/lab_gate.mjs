// Replay observed encoder publication times through both gates. No network or writes.
import {readFileSync,statSync,readdirSync} from 'node:fs';
import vm from 'node:vm';
const ctx=vm.createContext({});
vm.runInContext(readFileSync('extension/sync.js','utf8'),ctx);
const begins=new Map(), tracks=[];
for(const line of readFileSync('logs/server.log','utf8').split('\n')){
  const m=line.match(/^(\d+-\d+-\d+ \d+:\d+:\d+),(\d+) INFO dub (\S+) (\S+): (route |.* lines translated as )/);
  if(m){
    const id=m[3]+':'+m[4];
    if(!begins.has(id)) begins.set(id,[]);
    begins.get(id).push(Date.parse(m[1].replace(' ','T')+'.'+m[2])/1000);
  }
}
for(const dir of readdirSync('cache/dubs')){
  try{
    const p='cache/dubs/'+dir;
    const {video,lang,edges,state,skipped}=JSON.parse(readFileSync(p+'/manifest.json'));
    if(state!=='ready'||skipped?.length||!edges?.length)continue;
    const ts=edges.slice(1).map((_,i)=>statSync(p+'/pieces/'+i+'.mp4').mtimeMs/1000);
    const start=begins.get(video+':'+lang)?.filter(x=>x<ts[0]&&ts[0]-x<90).at(-1);
    if(!start||ts.some((t,i)=>i&&t<ts[i-1]))continue;
    tracks.push({ts,start,edges});
  }catch(e){if(e.code!=='ENOENT')throw e;}
}
function median(a){
  const b=[...a].sort((a,b)=>a-b);
  return b.length ? ((b[Math.floor(b.length/2)]+b[Math.floor((b.length-1)/2)])/2).toFixed(2):null;
}
for(const rate of [1,1.5,2]){
  const savings=[],early=[],before=[];
  let risk=0;
  for(const {ts,start,edges} of tracks){
    let cost=0,oldTime,newTime;
    for(let k=0;k<ts.length;k++){
      const props={edges,ready:ts.map((_,i)=>i).slice(0,k+1),rate};
      cost=Math.max(.75*cost,(ts[k]-(ts[k-1]??start))/(edges[k+1]-edges[k]));
      if(ctx.dubGate(props).ok)oldTime??=ts[k];
      if(ctx.dubGate({...props,cost}).ok)newTime??=ts[k];
    }
    if(!oldTime||!newTime)throw Error('no release');
    if(ts.some((t,i)=>t>newTime&&t+3>newTime+edges[i]/rate))risk++;
    if(oldTime>newTime){
      savings.push(oldTime-newTime);early.push(newTime-start);before.push(oldTime-start);
    }
  }
  console.log({rate,count:tracks.length,improved:savings.length,medianSaved:median(savings),
    medianBefore:median(before),medianAfter:median(early),risk});
}
