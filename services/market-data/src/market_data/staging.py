from collections import defaultdict
from .domain import Fault, bar, day, identity, sessions

def stage(rows,exchange,source,basis,requested=None, now=None):
    groups=defaultdict(list); errors=defaultdict(int); clean={}; rejected=set(); scopes={}
    for r in rows:
        try:
            i=identity(r,exchange,source); d=day(r['date']); groups[i['stable_key']].append((i,d,r))
        except (Fault,KeyError,TypeError): errors['INVALID_IDENTITY_OR_DATE']+=1
    if requested:
        tickers,start,end=requested
        for t in tickers:
            i=identity({'ticker':t},exchange,source); groups.setdefault(i['stable_key'],[])
    for key,group in groups.items():
        i=group[0][0] if group else next(identity({'ticker':t},exchange,source) for t in tickers if identity({'ticker':t},exchange,source)['stable_key']==key)
        start,end=(requested[1:]) if requested else (min(x[1] for x in group),max(x[1] for x in group))
        cal=sessions(exchange,start,end,now); scopes[key]=dict(i,start=start,end=end,sessions=cal,source=source,price_basis=basis)
        for ident,d,r in group:
            k=(key,d)
            try:
                if ident!=i: raise Fault('AMBIGUOUS_IDENTITY','Multiple tickers for one identity')
                b=bar(r,ident,source,basis,cal)
                if k in rejected: continue
                if k in clean and clean[k]!=b: raise Fault('CONFLICTING_DUPLICATE','Conflicting duplicate')
                clean[k]=b
            except (Fault,KeyError,TypeError) as e:
                errors[e.error['code'] if isinstance(e,Fault) else 'INVALID_ROW']+=1; rejected.add(k); clean.pop(k,None)
    counts={key:sum(k[0]==key for k in clean) for key in scopes}
    missing=sum(len(s['sessions'])-counts[k] for k,s in scopes.items())
    return list(clean.values()),scopes,dict(accepted=len(clean),rejected=sum(errors.values()),reasons=dict(errors),missing=missing,per_symbol=counts)
