import argparse
import json
import os
import sys
from uuid import UUID
from pathlib import Path
from .engine import Engine, validate, Pending, Failed, LIMIT
from .adapters import HTTP, Postgres


def main():
    parser=argparse.ArgumentParser(prog='python -m coordinator')
    parser.add_argument('--deadline',type=float,default=60)
    sub=parser.add_subparsers(dest='command',required=True)
    for cmd in ('refresh','screen','batch-screen','backtest','forward','research'):
        help_text = {'refresh': 'ingest and publish once (mode=refresh by default)',
                     'batch-screen': 'screen stored Explorers on one pinned revision; optional one refresh'}.get(cmd)
        sub.add_parser(cmd, help=help_text).add_argument('--config',required=True)
    sub.add_parser('register').add_argument('--strategy',required=True)
    sub.add_parser('import-fixture').add_argument('--name',choices=['golden-v1'],required=True)
    sub.add_parser('inspect').add_argument('--experiment',required=True)
    p=sub.add_parser('resume'); p.add_argument('--experiment',required=True); p.add_argument('--retry-failed',action='store_true')
    a=parser.parse_args(); eid=None; store=None; client=None
    try:
        if not 0<a.deadline<=3600: raise ValueError('deadline out of range')
        if a.command in ('inspect','resume'): eid=str(UUID(a.experiment)); c=None
        else:
            if a.command=='import-fixture':
                path=os.environ.get('GOLDEN_FIXTURE_CONFIG','examples/golden-import.json')
            else: path=getattr(a,'config',None) or a.strategy
            with open(path,'rb') as f: raw=f.read(LIMIT+1)
            if len(raw)>LIMIT: raise ValueError('config too large')
            c=json.loads(raw)
            if a.command=='register': c={'strategy':c}
            mode=a.command.replace('-','_')
            if c.get('mode',mode)!=mode: raise ValueError('mode mismatch')
            c=validate(dict(c,mode=mode))
        store=Postgres(os.environ['RESEARCH_DSN'])
        if c is not None: eid=store.create(c)
        if a.command=='inspect': m=store.load(eid)
        else:
            urls={k:os.environ.get(k.upper()+'_URL','http://localhost:'+str(8001+i)) for i,k in enumerate(('market','signal','backtest','evaluation'))}
            client=HTTP(urls,a.deadline)
            m=Engine(store,client,getattr(a,'retry_failed',False)).run(eid)
        print(json.dumps(m,allow_nan=False))
        return 0 if a.command=='inspect' or m['state']=='complete' else 3
    except (ValueError,TypeError,KeyError,OSError) as e:
        print(json.dumps({'code':'INVALID_CONFIGURATION','type':type(e).__name__}),file=sys.stderr); return 2
    except Pending as e:
        print(json.dumps({'experiment_id':eid,'state':'running','code':str(e)})); return 4
    except Failed as e:
        print(json.dumps({'experiment_id':eid,'state':'failed','code':str(e)})); return 3
    except Exception as e:
        print(json.dumps({'experiment_id':eid,'code':'INFRASTRUCTURE_ERROR','type':type(e).__name__}),file=sys.stderr); return 4
    finally:
        if client: client.http.close()
        if store: store.db.close()

if __name__=='__main__': raise SystemExit(main())
