"""Separate, bounded AE engine. Logical votes stay distinct from model calls."""
from common import *
from bounded import load_net,forward
from collections import defaultdict
from contextlib import closing
import math
import random
import numpy as np
import torch
from nhom19_process_xai.experiments.e1_streaming import decode


def cohort(d,b,folder,baseline=True):
    """Group prefixes only after BE selection. Mask seeds can differ even for identical tokens."""
    path=folder/'BE.json'
    be,h=big_read(path,[('prefix_records',4)],lambda k,r:(r['prefix_id'],tuple(r['relevant']),tuple(r['predictions'])))
    data,h2=prepared(d)
    require(h2==b['dataset_sha256'] and be['identity']['checkpoint']==b['checkpoint'] and
            be['identity']['class_order']==b['class_order'],d)
    if baseline:require(h==b['BE']['payload_sha256'],path)
    test={p['prefix_id']:tuple(p['activities']) for p in data['prefixes']['test']}
    require(sorted(k for k,_,_ in be['prefix_records'])==sorted(test),d)
    sources=sorted({a for row in test.values() for a in row})
    grouped=defaultdict(list)
    for pid,rel,targets in be['prefix_records']:
        grouped[test[pid],rel,targets].append(pid)
    total=sum(len(pids)*(2<<sum(a in rel for a in labels)) for (labels,rel,_),pids in grouped.items())
    if baseline:require(total==b['AE']['expected'],d)
    return list(grouped.items()),sources,total,h


def draws(k,budget,seed):
    """Without replacement within subset-size strata. No int64 conversion of 2**k."""
    rnd=random.Random(seed)
    result=[]
    for size in range(k+1):
        N=math.comb(k,size)
        n=min(N,budget)
        if n==N:
            from itertools import combinations
            subset=[sum(1<<i for i in row) for row in combinations(range(k),size)]
        else:
            subset=set()
            while len(subset)<n:
                subset.add(sum(1<<i for i in rnd.sample(range(k),size)))
        result.extend((code,N/n) for code in sorted(subset))
    return result


def bits(codes,k):
    if k<63:
        return ((np.asarray(codes,dtype=np.int64)[:,None] >> np.arange(k))&1).astype(bool)
    n=(k+7)//8
    payload=b''.join(code.to_bytes(n,'little') for code in codes)
    return np.unpackbits(np.frombuffer(payload,dtype='u1').reshape(len(codes),n),axis=1,bitorder='little')[:,:k].astype(bool)


class Engine:
    def __init__(self,b,sources,device):
        self.device=device
        self.net=load_net(b,device)
        self.cpu=load_net(b,'cpu') if device=='cuda' else self.net
        self.inputs=b['vocabulary']['inputs']
        self.sources=sources
        self.targets=b['class_order']
        self.shape=(2,len(self.targets),len(sources))
        self.calls=0
        self.fallback=0
        self.original={}

    def setup(self,key):
        labels,rel,targets=key
        self.labels=labels
        self.token=tuple(self.inputs.get(a,1) for a in labels)
        self.pos=np.array([i for i,a in enumerate(labels) if a in rel],dtype=int)
        self.k=len(self.pos)
        self.onehot=np.array([[x==s for s in self.sources] for x in labels],dtype=float)
        if self.token not in self.original:
            self.original[self.token]=forward(self.cpu,[self.token],1)[self.token]
        self.prob,mass=self.original[self.token]
        self.mass=mass/mass.sum()
        self.tgt=np.array([self.targets.index(a) for a in targets],dtype=int)
        require(set(targets)=={a for a,p in zip(self.targets,self.prob) if p>.1},'prediction threshold')

    @torch.inference_mode()
    def scores(self,visible,weight):
        # Evaluate masked and visible sides independently, then sum by source.
        y=np.zeros((2,len(self.targets),len(self.sources)),dtype=float)
        if not len(self.tgt):return y
        ids=np.where(visible,np.asarray(self.token),0)
        token=torch.as_tensor(ids,dtype=torch.int64,device=self.device)
        out=self.net(token,token!=0)
        self.calls+=len(ids)
        p=out.probabilities.cpu().numpy().astype(float)
        w=out.attention_raw.sum((1,2),dtype=torch.float64).cpu().numpy()
        require(abs(p.sum(1)-1).max()<1e-6 and np.isfinite(w).all(),'masked input')
        # Avoid batch-dependent sign flips near the historical 0.05 boundary.
        close_border=np.any(abs(abs(p[:,self.tgt]-self.prob[self.tgt])-.05)<1e-5,axis=1)
        for i in np.flatnonzero(close_border):
            key=tuple(ids[i].tolist())
            p[i],w[i]=forward(self.cpu,[key],1)[key]
            self.fallback+=1
        w/=np.where(w.sum(1,keepdims=True)>0,w.sum(1,keepdims=True),1)
        masked=(~visible*self.mass)@self.onehot
        kept=(visible*self.mass)@self.onehot
        changed=(visible*w)@self.onehot
        for t in self.tgt:
            diff=np.abs(p[:,t]-self.prob[t])
            close=diff<=.05
            left=self.prob[t]*masked*weight[:,None]
            right=np.where(close[:,None],self.prob[t]*changed,np.abs(kept-changed)*diff[:,None])*weight[:,None]
            y[0,t]=left[~close].sum(0)+right.sum(0)
            y[1,t]=-left[close].sum(0)
        return y

    def part(self,codes,weights,mirror=False):
        n=len(self.labels)
        selected=bits(codes,self.k)
        chosen=np.zeros((len(codes),n),dtype=bool)
        chosen[:,self.pos]=selected
        w=np.asarray(weights,dtype=float)
        most=self.scores(chosen,w)
        # In a full traversal the complementary order is a bijection only if k=n.
        few=most.copy() if mirror else self.scores(~chosen,w)
        return np.stack([most,few])

    def interval(self,start,end,batch=256):
        require(0<=start<end<=1<<self.k and end-start<=65536,'unbounded interval')
        ans=np.zeros((2,*self.shape))
        batch=min(batch,max(1,1250000//len(self.labels)**2))
        for i in range(start,end,batch):
            codes=range(i,min(end,i+batch))
            ans+=self.part(codes,np.ones(len(codes)),self.k==len(self.labels))
        return ans

    def sample(self,budget,seed):
        items=draws(self.k,budget,seed)
        batch=min(256,max(1,1250000//len(self.labels)**2))
        ans=np.zeros((2,*self.shape))
        for i in range(0,len(items),batch):
            codes,weights=zip(*items[i:i+batch])
            ans+=self.part(codes,weights)
        require(math.isclose(sum(w for _,w in items),2**self.k,rel_tol=1e-10),'inclusion weights')
        return ans,len(items)


def finish(votes,sources,targets):
    require(np.isfinite(votes).all() and (votes[:,0]>=0).all() and (votes[:,1]<=0).all(),'vote signs')
    raw=votes.sum(1)
    total=raw.sum(-1)
    abs_mass=(votes[:,0]-votes[:,1]).sum(-1)
    norm=np.divide(raw,total[:,:,None],out=np.zeros_like(raw),where=total[:,:,None]>1e-12)
    edges=sorted((sources[i],targets[j]) for j,i in zip(*np.where((norm>.1).any(0))))
    unstable=np.argwhere((abs(total)<=.01*abs_mass)&(abs_mass>0))
    near=np.argwhere(abs(norm-.1)<=.01)
    return dict(raw=raw.tolist(),positive=votes[:,0].tolist(),negative=votes[:,1].tolist(),totals=total.tolist(),
        absolute_mass=abs_mass.tolist(),normalized=norm.tolist(),edges=[list(x) for x in edges],
        unstable=unstable.tolist(),near_threshold=near.tolist(),sources=sources,targets=targets)


def compare(test,truth):
    a,b=[set(map(tuple,x['edges'])) for x in (test,truth)]
    x,y=[np.array(t['raw']) for t in (test,truth)]
    total=np.array(truth['totals'])
    base=np.array(truth['absolute_mass'])
    return dict(edge_precision=len(a&b)/len(a) if a else None,edge_recall=len(a&b)/len(b) if b else None,
        edge_f1=2*len(a&b)/(len(a)+len(b)) if a or b else None,jaccard=len(a&b)/len(a|b) if a or b else 1.,
        relative_L1=float(abs(x-y).sum()/max(1e-15,abs(y).sum())),
        raw_max=float(abs(x-y).max()),normalized_max=float(abs(np.array(test['normalized'])-np.array(truth['normalized'])).max()),
        sign_gate_changes=int(np.sum((np.array(test['totals'])>1e-12)!=(total>1e-12))))


def original_graph(path):
    data=read_sealed(path)
    x=data['matrices']
    return dict(edges=data['edges'],sources=data['sources'],targets=data['targets'],
        raw=[x[s]['raw'] for s in ('most','few')],normalized=[x[s]['normalized'] for s in ('most','few')],
        totals=[x[s]['row_totals'] for s in ('most','few')],
        absolute_mass=[(np.asarray(x[s]['positive'])-np.asarray(x[s]['negative'])).sum(-1).tolist() for s in ('most','few')])
