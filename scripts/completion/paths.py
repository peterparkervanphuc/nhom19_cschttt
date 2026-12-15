"""Count/simple-path unranking in the original lexicographic order without path lists."""
from functools import lru_cache
from collections import Counter
from common import *
from nhom19_process_xai.experiments.perturbations import training_dfg


class Paths:
    def __init__(self,graph,limit=400000):
        nodes=sorted(graph)
        self.nodes=nodes
        self.ids={v:i for i,v in enumerate(nodes)}
        self.successor=[sum(1<<self.ids[w] for w in graph.successors(v) if w!=v) for v in nodes]
        self.all=(1<<len(nodes))-1
        self.calls=0
        @lru_cache(maxsize=limit)
        def count(s,t,remaining):
            self.calls+=1
            if self.calls%100000==0: guard()
            mask=self.successor[s]&remaining
            paths=int(bool(mask & (1<<t)))
            mask &= ~(1<<t)
            while mask:
                bit=mask & -mask
                mask-=bit
                paths+=count(bit.bit_length()-1,t,remaining^bit)
            return paths
        self.count=count

    def total(self,a,b):
        if a==b or a not in self.ids or b not in self.ids: return 0
        s=self.ids[a]
        return self.count(s,self.ids[b],self.all^(1<<s))

    def path(self,a,b,k):
        s,t=self.ids[a],self.ids[b]
        remaining=self.all^(1<<s)
        route=[]
        while True:
            mask=self.successor[s]&remaining
            if mask&(1<<t):
                if k==0:return tuple(route)
                k-=1
                mask^=1<<t
            while mask:
                bit=mask & -mask
                mask-=bit
                nxt=bit.bit_length()-1
                amount=self.count(nxt,t,remaining^bit)
                if k<amount:
                    route.append(self.nodes[nxt])
                    s=nxt
                    remaining^=bit
                    break
                k-=amount
            else: raise IndexError('path ordinal')

    def direct_rank(self,a,b,x):
        if x in (a,b) or a==b or any(label not in self.ids for label in (a,b,x)): return None
        s,t,v=self.ids[a],self.ids[b],self.ids[x]
        if not (self.successor[s]&(1<<v) and self.successor[v]&(1<<t)): return None
        mask=self.successor[s]&((1<<v)-1)&~(1<<t)
        rank=int(bool(self.successor[s]&(1<<t)))
        while mask:
            bit=mask & -mask
            mask-=bit
            rank+=self.count(bit.bit_length()-1,t,self.all^(1<<s)^bit)
        return rank


def audit(d):
    t0=time.perf_counter()
    data,h=prepared(d,events=True)
    hist=read_sealed(OUT/'initial'/(d+'.json'))
    require(h==hist['dataset_sha256'],d)
    graph,starts=training_dfg(data)
    paths=Paths(graph)
    adj=0
    uses=Counter()
    seen=set()
    distinct=Counter()
    distinct_adjust=0
    labels_all=[]
    for row in data['prefixes']['test']:
        x=tuple(row['activities'])
        labels_all.append(len(x))
        fresh=x not in seen
        seen.add(x)
        offset=len(x)+len(starts-{x[0]})
        if len(x)>1 and x[-2] in graph: offset+=len(set(graph.successors(x[-2]))-{x[-1]})
        for a,v,b in zip(x,x[1:],x[2:]):
            if a==b or a not in graph or b not in graph: continue
            uses[a,b]+=1
            if fresh: distinct[a,b]+=1
            offset-=int(v not in (a,b) and graph.has_edge(a,v) and graph.has_edge(v,b))
        adj+=offset
        if fresh: distinct_adjust+=offset
    del data
    total=adj
    unique=distinct_adjust
    pairs=[]
    for dest in sorted(graph):
        file=OUT/'E1'/d/'counts'/f'{paths.ids[dest]}.json'
        if file.exists():
            part=read_sealed(file)
            require(part['dataset']==h and part['dest']==dest,file)
        else:
            part=dict(dataset=h,dest=dest,items=[])
            for a,b in sorted(uses):
                if b!=dest:continue
                n=paths.total(a,b)
                part['items'].append([a,b,n,uses[a,b],distinct[a,b]])
            save(file,part)
        for a,b,n,m,j in part['items']:
            total+=m*n
            unique+=j*n
            pairs.append((a,b,n,m,j))
        paths.count.cache_clear()
    reference=hist['E1']
    require(len(pairs)==len(uses) and (total>=reference['expected'] if reference['lower_bound'] else total==reference['expected']),d)
    result=dict(dataset=h,nodes=sorted(graph),edges=sorted(graph.edges),starts=sorted(starts),total=total,
                unique_prefix_schedule=unique,unique_prefixes=len(seen),logical_prefixes=len(labels_all),adjustment=adj,
                lengths={str(k):v for k,v in Counter(labels_all).items()},pairs=pairs,calls=paths.calls,seconds=time.perf_counter()-t0,
                ram=guard(),implementation=file_hash(Path(__file__)))
    save(OUT/'E1'/d/'schedule.json',result)
    progress(f"E1 {d} · lịch chính xác {total:,} biến thể, còn {unique:,} sau khi nhóm tiền tố trùng. Chưa khử trùng giữa các phép thay thế.")


if __name__=='__main__':
    for d in sys.argv[1:] or [CM,'sepsis-v1',BP]:
        audit(d)
