// Run with Node 22.12+ using node tests/layout.test.mjs
import assert from 'node:assert/strict';
import {layoutGraph, intersects, bounds, backbone, route} from '../src/graph/layout.js';

function check(name,paperCount,termCount,pairs,aspect=1.55){
  const nodes=Array.from({length:paperCount+termCount},(_,i)=>({
    id:i<paperCount?'p'+i:'k'+(i-paperCount),
    w:90+(i*13)%90,h:i<paperCount?34:46
  }));
  const edges=pairs.map(([p,k],i)=>({id:'e'+i,paper:'p'+p,keyword:'k'+k}));
  layoutGraph(nodes,edges,aspect);
  const box=bounds(nodes);
  const byId=new Map(nodes.map(n=>[n.id,n]));
  for(const [i,a] of nodes.entries()){
    assert(Number.isFinite(a.x)&&Number.isFinite(a.y));
    assert(Math.abs(a.x-box.x)+a.w/2<=box.w/2+1e-6);
    assert(Math.abs(a.y-box.y)+a.h/2<=box.h/2+1e-6);
    for(const b of nodes.slice(i+1))assert(!intersects(a,b,10),name+' '+a.id+' '+b.id);
  }
  const tree=backbone(edges,byId);
  function connected(subset){
    const groups=new Map(nodes.map(n=>[n.id,n.id]));
    for(const e of subset){
      const u=groups.get(e.paper),v=groups.get(e.keyword);
      if(u!==v)for(const [id,key] of groups)if(key===u)groups.set(id,v);
    }
    return new Set(groups.values()).size;
  }
  const parts=connected(edges);
  assert.equal(tree.size,nodes.length-parts);
  assert.equal(connected(edges.filter(e=>tree.has(e.id))),parts);
  for(const e of edges.slice(0,60)){
    const curve=route(byId.get(e.paper),byId.get(e.keyword),nodes);
    assert(!/NaN|Infinity/.test(curve.d));
  }
  const second=nodes.map(n=>({...n,x:0,y:0})).reverse();
  layoutGraph(second,edges.slice().reverse(),aspect);
  for(const n of second)assert.deepEqual(n,byId.get(n.id));
  console.log(name,nodes.length,'nodes,',edges.length,'edges,',tree.size,'backbone edges, no overlaps');
}
check('Empty',0,0,[]);
check('Single document',1,0,[]);
check('Independent documents',57,0,[]);
check('Disconnected groups',7,6,[[0,0],[0,1],[1,1],[1,0],[2,2],[3,2],[4,3],[4,4],[4,5]]);
check('Shared topic',73,1,Array.from({length:73},(_,i)=>[i,0]));
check('One paper, many topics',1,105,Array.from({length:105},(_,i)=>[0,i]),.65);
check('Dense',18,12,Array.from({length:216},(_,i)=>[Math.floor(i/12),i%12]));
check('Large mixed',200,80,Array.from({length:200},(_,i)=>[0,1,2,3].map(j=>[i,(i*3+7*j)%80])).flat());
const a={x:0,y:0,w:90,h:34},b={...a,x:350},block={...a,x:170};
assert.notEqual(route(a,b,[a,b,block]).y,0);
