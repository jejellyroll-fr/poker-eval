'use strict';
// Run every probe on the original engine, then change one expression at a time.
// Syntax errors, unplanned exceptions and missing anchors fail the harness.
const fs=require('node:fs'), assert=require('node:assert/strict');
const html=fs.readFileSync(__dirname+'/Range-Explorer-7-Variantes.html','utf8');
const src=html.slice(html.indexOf("function analyse("),html.indexOf("const $=id=>"));
const compile=s=>new Function(s+'\nreturn analyse')();
const tests=[];
function add(name,from,to,range,opts,project,expected){
 tests.push({name,from,to,input:{n:4,board:'JsTs9s',dead:'',range,...opts},project,expected});
}
const rej=()=>false;
const legal=r=>r.legal, mass=r=>r.total, high=r=>r.lines[0]?.[2], lo=r=>r.lines[0]?.[3];
const holdem={n:2}, short={n:2,sd:true,trips:true}, hilo={low:true,board:'3s4s5s'};
add('M01 width','w&&cards.length!==w','false','AsAh@1',{},rej,'reject');
add('M02 repeated hole','cards.includes(v)','false','AcAc2d3h@1',{},rej,'reject');
add('M03 short deck floor','sd&&r<4','false','2hAc@2',short,rej,'reject');
add('M04 public collision','[...boardCards,...extra]','[...extra]','KcKs9c9s@50',{},legal,0);
add('M05 private removal','[...boardCards,...extra]','[...boardCards]','AKs@100',{n:2,dead:'As'},legal,3);
add('M06 duplicate max','Math.max(w,entries.get(key))','w+entries.get(key)','KcKd9c9d@100,KdKc9d9c@50',{},mass,100);
add('M07 zero exclusion','if(w===0)','if(w<0)','KcKd9c9d@0',{},legal,0);
add('M08 weighted denominator','total+=w','total+=1','KcKd9c9d@100,AcAdKhQs@50',{},mass,150);
add('M09 bucket mass','bins[best][1]+=w','bins[best][1]+=1','KcKd9c9d@100,AcAdKhQs@50',{},r=>r.bins[3],[1,100]);
add('M10 Holdem board plays','subsets([...boardCards,a,b],5)','triples.map(t=>[...t,a,b])','AhAd@1',{n:2,board:'JsTs9sQsKs'},high,'Quinte flush');
add('M11 Short Deck wheel','sd?8:4','4','As6c@1',{...short,board:'7h8c9s'},high,'Quinte');
add('M12 trips first','sd&&trips?4:3','3','AsAd@1',{...short,board:'6s7d9h8cAc'},high,'Brelan');
add('M13 straight first','sd&&trips?3:4','sd?3:4','AsAd@1',{...short,trips:false,board:'6s7d9h8cAc'},high,'Quinte');
add('M14 flush beats full','flush?(sd?6:5)','flush?5','As6s@1',short,high,'Couleur');
add('M15 Omaha private pair','else for(const t of triples)','else for(const t of [boardCards.slice(0,3)])','KsQs2d3c@1',{board:'7hJs9sTs'},high,'Quinte flush');
add('M16 PLO5 last card','j=i+1;j<n;j++','j=i+1;j<n-1;j++','2c3d4hKsQs@1',{n:5},high,'Quinte flush');
add('M17 PLO6 last card','j=i+1;j<n;j++','j=i+1;j<n-1;j++','2c3d4h5dKsQs@1',{n:6},high,'Quinte flush');
add('M18 8 qualifies','k>=8','k>=7','As8dKsQs@1',hilo,lo,'8‑5‑4‑3‑A');
add('M19 repeated low rank','(bits&(1<<k))','false','As3dKsQs@1',hilo,lo,'Sans low');
add('M20 alternate low','if(low&&lowrank[k]<l)','if(low&&lowrank[k]<l&&high[k]===best)','2sAdKcQc@1',{board:'3c4c5c',low:true},lo,'5‑4‑3‑2‑A');
add('M21 no low denominator','lowBins[pos][1]+=w','lowBins[pos][1]+=pos?w:0','2c3d4h5dKs@75',{n:5,low:true},r=>r.lowBins[0],[1,75]);
add('M22 full range removal','full?live:deck','deck','*',holdem,legal,1176);
add('M23 suit class','s==="S"&&x!==y','s==="S"&&x===y','AKs@1',holdem,legal,4);
add('M24 pattern overlap','w=Math.max(w,patterns[31-Math.clz32(bit)])','w=Math.max(0,w)+patterns[31-Math.clz32(bit)]','AA@100,KK@50',{},mass,916350);
add('M25 Omaha cannot play board','if(n===2){\n   for(const cards','if(n>=2){\n   for(const cards','AhAd2c3h@1',{board:'JsTs9sQsKs'},high,'Paire');
function observe(fn,t){
 let result;
 try{result=fn(t.input,()=>{})}catch(e){if(t.expected==='reject' && e.constructor===Error && e.message.startsWith('Entrée 1'))return 'reject';throw e}
 return t.project(result);
}
const original=compile(src);
for(let t of tests)assert.deepEqual(observe(original,t),t.expected,t.name+' baseline');
let killed=0;
for(let t of tests){
 assert.ok(src.includes(t.from),t.name+' missing anchor');
 const mutated=compile(src.replace(t.from,t.to));
 const actual=observe(mutated,t);
 if(!require('node:util').isDeepStrictEqual(actual,t.expected)){console.log('KILLED',t.name,JSON.stringify(actual));killed++}
 else console.log('SURVIVED',t.name);
}
console.log({baseline:tests.length,killed});
assert.equal(killed,tests.length);
