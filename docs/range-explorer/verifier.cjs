const fs = require("node:fs"), cp = require("node:child_process"), assert = require("node:assert/strict");
process.chdir(__dirname);
const src = fs.readFileSync("Range-Explorer-7-Variantes.html","utf8");
const engine = src.slice(src.indexOf("function analyse("),src.indexOf("const $=id=>"));
const run = new Function(engine+"\nreturn analyse")();
const fixtures = require("./references.json");
let total=0;
for(const {n,s,l,board,expected} of fixtures){
 const r=run({n,sd:!!s,trips:s===1,low:!!l,range:"*",board,dead:""},()=>{});
 const js=[...r.bins,...r.lowBins].map(x=>x[0]);
 assert.deepEqual(js,expected);
 if(process.argv.includes("--native")){
  const native=cp.execFileSync("./native",[n,s,l,board].map(String)).toString().trim().split(/\s+/).map(Number);
  assert.deepEqual(js,native);
 }
 assert.equal(r.legal,r.target);
 assert.equal(r.total,r.legal);
 total+=r.legal;
 console.log(n,s,l,board,r.legal,"OK");
}
const sim=(range,options={})=>run({board:"JsTs9s",n:4,range,dead:"",...options},()=>{});
assert.equal(sim('AA@100,KK@50').legal,12206);
assert.equal(sim('KcKd9c9d@100,KdKc9d9c@50').total,100);
assert.equal(sim('KcKs9c9s@50').blocked,1);
assert.equal(sim('KcKd9c9d@0').total,0);
assert.throws(()=>sim('AcAcKdKd@1'));
assert.throws(()=>sim('AsAh@1'));
assert.throws(()=>sim('As2d@1',{n:2,sd:true}));
assert.equal(sim('AKs@100',{n:2,dead:"As"}).legal,3);
assert.equal(sim('AKs@100,AKo@50,AA@100',{n:2}).total,1600);
assert.equal(sim('AsAd@100',{n:2,sd:true,trips:true,board:"6s7d9h8cAc"}).lines[0][2],"Brelan");
assert.equal(sim('AsAd@100',{n:2,sd:true,trips:false,board:"6s7d9h8cAc"}).lines[0][2],"Quinte");
assert.deepEqual(sim('As2dKsQs@100',{low:true,board:"3s4s5s"}).lines[0].slice(2),['Couleur','5‑4‑3‑2‑A']);
console.log({total,distributions:fixtures.length,additionalChecks:12});
