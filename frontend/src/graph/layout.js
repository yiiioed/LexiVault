// Coordinates are in graph units. All nodes include their text in their footprint.
const compare = (a, b) => a.id < b.id ? -1 : a.id > b.id ? 1 : 0;
const tau = 2 * Math.PI;
const length = (a,b) => Math.hypot(a.x-b.x, a.y-b.y);
export function intersects(a,b,gap=0) {
  return Math.abs(a.x-b.x) < (a.w+b.w)/2+gap &&
         Math.abs(a.y-b.y) < (a.h+b.h)/2+gap;
}
export function bounds(nodes) {
  let left=Infinity, right=-Infinity, top=Infinity, bottom=-Infinity;
  if (!nodes.length) return {x:0,y:0,w:1,h:1};
  for (const n of nodes) {
    left=Math.min(left,n.x-n.w/2); right=Math.max(right,n.x+n.w/2);
    top=Math.min(top,n.y-n.h/2); bottom=Math.max(bottom,n.y+n.h/2);
  }
  return {x:(left+right)/2,y:(top+bottom)/2,w:right-left,h:bottom-top};
}

// Final placement uses a spatial index. Only accept a location once the
// whole label, the icon and the separation margin have space.
export function separate(nodes) {
  const bins=new Map(), size=180;
  function buckets(n,visit) {
    for(let i=Math.floor((n.x-n.w/2-12)/size); i<=Math.floor((n.x+n.w/2+12)/size); i++)
      for(let j=Math.floor((n.y-n.h/2-12)/size); j<=Math.floor((n.y+n.h/2+12)/size); j++)
        if(visit(i+','+j)) return true;
    return false;
  }
  for(const n of nodes) {
    const x=n.x, y=n.y;
    let step=0;
    while(buckets(n,k=>bins.get(k)?.some(b=>intersects(n,b,11)))) {
      step++;
      const a=step*2.399963, r=Math.sqrt(step)*9;
      n.x=x+Math.cos(a)*r*1.5; n.y=y+Math.sin(a)*r;
    }
    buckets(n,k=>{
      if(!bins.has(k)) bins.set(k,[]);
      bins.get(k).push(n);
    });
  }
}

function star(nodes,aspect) {
  const [hub,...rest]=nodes;
  hub.x=hub.y=0;
  let j=0, ring=0;
  while(j<rest.length) {
    ring++;
    const count=Math.min(rest.length-j,ring*8);
    const rx=Math.max(176,Math.max(...rest.slice(j,j+count).map(n=>n.w))+25);
    for(let i=0;i<count;i++) {
      const a=tau*i/count + (count===2 && aspect<1 ? Math.PI/2 : 0);
      const n=rest[j++];
      n.x=rx*1.1*ring*Math.cos(a); n.y=(aspect>1.2?115:150)*ring*Math.sin(a);
    }
  }
  separate(nodes);
}

// Minimize distance error across the component, including papers connected
// through shared terms. For large components only sample landmark distances.
function arrange(nodes,adj,aspect) {
  const N=nodes.length;
  if(N<2){nodes[0].x=nodes[0].y=0;return;}
  if(adj.get(nodes[0]).size===N-1){star(nodes,aspect);return;}
  const index=new Map(nodes.map((n,i)=>[n,i]));
  const neighbors=nodes.map(n=>Array.from(adj.get(n),v=>index.get(v)).sort((a,b)=>a-b));
  const rows=Array.from({length:N},()=>[]);
  const landmarks=N<=160 ? N : Math.min(36,Math.ceil(12000/N)+6);
  for(let k=0;k<landmarks;k++) {
    const i=Math.floor(N*k/landmarks);
    const dist=new Int32Array(N).fill(-1), queue=[i];
    dist[i]=0;
    for(let t=0;t<queue.length;t++){
      const v=queue[t];
      for(const u of neighbors[v]) if(dist[u]===-1){
        dist[u]=dist[v]+1;queue.push(u);
      }
    }
    for(let j=0;j<N;j++) if(dist[j]>1) rows[j].push([i,dist[j],1/(dist[j]**2)]);
  }
  for(let i=0;i<N;i++) for(const j of neighbors[i]) rows[i].push([j,1,2.2]);
  const X=new Float64Array(N), Y=new Float64Array(N);
  const rounds=N>500?38:N>160?65:110;
  for(let i=0;i<N;i++) {
    X[i]=Math.cos(i*2.399963)*Math.sqrt(i+1);
    Y[i]=Math.sin(i*2.399963)*Math.sqrt(i+1);
  }
  for(let t=0;t<rounds;t++) for(let i=0;i<N;i++) {
    let x=0,y=0,w=0;
    for(const [j,d,f] of rows[i]) {
      const dx=X[i]-X[j],dy=Y[i]-Y[j], r=d/Math.max(.0001,Math.sqrt(dx*dx+dy*dy));
      x+=f*(X[j]+dx*r);y+=f*(Y[j]+dy*r);w+=f;
    }
    X[i]=x/w;Y[i]=y/w;
  }
  // Rotate into the viewport, keeping the longest axis roughly horizontal.
  let best=Infinity,angle=0;
  for(let k=0;k<32;k++){
    const a=Math.PI*k/32,c=Math.cos(a),s=Math.sin(a);
    let x0=Infinity,x1=-Infinity,y0=Infinity,y1=-Infinity;
    for(let i=0;i<N;i++) {
      const x=X[i]*c-Y[i]*s,y=X[i]*s+Y[i]*c;
      x0=Math.min(x0,x);x1=Math.max(x1,x);y0=Math.min(y0,y);y1=Math.max(y1,y);
    }
    const score=Math.max((x1-x0+1)*1.56/aspect,y1-y0+.55);
    if(score<best){best=score;angle=a;}
  }
  nodes.forEach((n,i)=>{
    n.x=(X[i]*Math.cos(angle)-Y[i]*Math.sin(angle))*152;
    n.y=(X[i]*Math.sin(angle)+Y[i]*Math.cos(angle))*91;
  });
  // In a dense component a unit graph distance can represent many close
  // neighbours. Open up the horizontal axis before resolving local conflicts.
  const box=bounds(nodes);
  const area=nodes.reduce((sum,n)=>sum+(n.w+30)*(n.h+30),0);
  const spread=Math.max(1,Math.sqrt(area/(box.w*box.h*.59)));
  const stretch=Math.min(1.6,Math.max(.76,Math.sqrt(aspect*box.h/box.w)));
  for(const n of nodes){
    n.x*=spread*stretch;
    n.y*=spread/stretch;
  }
  // Push apart along the axis that needs the least correction.
  const sorted=nodes.slice();
  for(let t=0;t<28;t++) {
    let moved=false;
    sorted.sort((a,b)=>a.x-b.x);
    for(let i=0;i<N;i++) for(let j=i+1;j<N;j++){
      const a=sorted[i],b=sorted[j],dx=b.x-a.x,dy=b.y-a.y;
      if(dx>240) break;
      const px=(a.w+b.w)/2+32-Math.abs(dx),py=(a.h+b.h)/2+32-Math.abs(dy);
      if(px<=0||py<=0) continue;
      moved=true;
      if(px<py){const f=Math.sign(dx||1)*px*.51;a.x-=f;b.x+=f;}
      else {const f=Math.sign(dy||1)*py*.51;a.y-=f;b.y+=f;}
    }
    if(!moved)break;
  }
  separate(nodes);
}

export function layoutGraph(visible,edges,aspect=1.5) {
  if(!visible.length)return;
  const byId=new Map(visible.map(n=>[n.id,n]));
  const adj=new Map(visible.map(n=>[n,new Set()]));
  for(const e of edges){
    const a=byId.get(e.paper),b=byId.get(e.keyword);
    if(!a||!b)continue;
    adj.get(a).add(b);adj.get(b).add(a);
  }
  const order=(a,b)=>adj.get(b).size-adj.get(a).size||compare(a,b);
  const seen=new Set(), groups=[];
  for(const root of visible.slice().sort(order)){
    if(seen.has(root)) continue;
    const nodes=[root];seen.add(root);
    for(const n of nodes) for(const v of adj.get(n)) if(!seen.has(v)){
      nodes.push(v);seen.add(v);
    }
    nodes.sort(order);
    arrange(nodes,adj,aspect);
    groups.push({nodes,...bounds(nodes)});
  }
  // Pack disconnected components and isolated documents on separate shelves.
  groups.sort((a,b)=>b.h-a.h||b.w-a.w);
  const area=groups.reduce((v,g)=>v+(g.w+36)*(g.h+36),0);
  const width=Math.sqrt(area*aspect);
  let x=0,y=0,row=0;
  for(const g of groups){
    if(x && x+g.w>width){x=0;y+=row+36;row=0;}
    for(const n of g.nodes){n.x+=x+g.w/2-g.x;n.y+=y+g.h/2-g.y;}
    x+=g.w+36;row=Math.max(row,g.h);
  }
}

// Short, non-redundant connections for overview only. Do not change graph data.
export function backbone(edges,byId){
  const roots=new Map(),ids=new Set();
  function root(x){
    while(roots.has(x)){const y=roots.get(x);if(roots.has(y))roots.set(x,roots.get(y));x=y;}
    return x;
  }
  const weight=e=>length(byId.get(e.paper),byId.get(e.keyword));
  for(const e of edges.slice().sort((a,b)=>weight(a)-weight(b)||compare(a,b))){
    const a=root(e.paper),b=root(e.keyword);
    if(a!==b){roots.set(a,b);ids.add(e.id);}
  }
  return ids;
}

// Prefer a straight segment. Try a few bounded bends only when another
// node lies on the line. A dense graph may still have unavoidable crossings.
export function route(a,b,nodes) {
  const dx=b.x-a.x,dy=b.y-a.y,d=Math.hypot(dx,dy)||1;
  const nx=-dy/d,ny=dx/d, mx=(a.x+b.x)/2,my=(a.y+b.y)/2;
  const bend=Math.min(d*.32,115);
  let offset=0;
  if(nodes.length && d>80){
    const obstacles=nodes.filter(n=>n!==a&&n!==b&&
      Math.abs(n.x-mx)<Math.abs(dx)/2+n.w/2+bend+6 &&
      Math.abs(n.y-my)<Math.abs(dy)/2+n.h/2+bend+6);
    let best=Infinity;
    for(const v of [0,.33,-.33,.67,-.67,1,-1]){
      const o=v*bend,steps=Math.min(100,Math.ceil(d/10));
      let cost=0;
      for(let i=1;i<steps&&cost<best;i++){
        const t=i/steps,s=4*t*(1-t)*o,x=a.x+dx*t+nx*s,y=a.y+dy*t+ny*s;
        for(const n of obstacles) if(Math.abs(x-n.x)<n.w/2+6&&Math.abs(y-n.y)<n.h/2+6)cost++;
      }
      if(cost<best){best=cost;offset=o;}
      if(!cost)break;
    }
  }
  return {d:`M${a.x} ${a.y} Q${mx+2*nx*offset} ${my+2*ny*offset} ${b.x} ${b.y}`,
    x:mx+nx*offset,y:my+ny*offset};
}
