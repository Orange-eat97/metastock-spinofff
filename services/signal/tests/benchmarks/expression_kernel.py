"""CPU-only synthetic explorer-2 benchmark; excludes SQL, API and persistence."""
import argparse,json,os,time
import numpy as np
from signal_service.adapters.expression_numpy import Evaluator
from signal_service.adapters.talib_indicators import TalibBackend


def node(pattern):
    close={'field':'close'}
    sma={'call':'sma','args':[close,{'literal':20}]}
    simple={'call':'gt','args':[close,sma]}
    if pattern=='simple': return simple
    fast={'call':'ema','args':[close,{'literal':12}]}
    slow={'call':'ema','args':[close,{'literal':26}]}
    crossed={'call':'cross_above','args':[fast,slow]}
    recent={'call':'recent_event','args':[crossed,{'literal':20}]}
    return {'call':'and','args':[simple,recent]}


def peak_rss_mib():
    if os.name!='nt':
        import resource
        value=resource.getrusage(resource.RUSAGE_SELF).ru_maxrss
        return value/(1024*1024 if os.uname().sysname=='Darwin' else 1024)
    import ctypes
    from ctypes import wintypes
    class Counters(ctypes.Structure):
        _fields_=[('cb',wintypes.DWORD),('PageFaultCount',wintypes.DWORD),
            ('PeakWorkingSetSize',ctypes.c_size_t),('WorkingSetSize',ctypes.c_size_t),
            ('QuotaPeakPagedPoolUsage',ctypes.c_size_t),('QuotaPagedPoolUsage',ctypes.c_size_t),
            ('QuotaPeakNonPagedPoolUsage',ctypes.c_size_t),('QuotaNonPagedPoolUsage',ctypes.c_size_t),
            ('PagefileUsage',ctypes.c_size_t),('PeakPagefileUsage',ctypes.c_size_t)]
    c=Counters(); c.cb=ctypes.sizeof(c); kernel=ctypes.WinDLL('kernel32',use_last_error=True)
    kernel.GetCurrentProcess.restype=wintypes.HANDLE
    probe=kernel.K32GetProcessMemoryInfo; probe.argtypes=[wintypes.HANDLE,ctypes.POINTER(Counters),wintypes.DWORD]; probe.restype=wintypes.BOOL
    if not probe(kernel.GetCurrentProcess(),ctypes.byref(c),c.cb): raise OSError('GetProcessMemoryInfo failed')
    return c.PeakWorkingSetSize/(1024*1024)


def fields(count,offset=0):
    x=np.arange(count,dtype=float); close=50+offset/100+x/50+3*np.sin(x/7)
    return {'open':close-.2,'high':close+1,'low':close-1,'close':close,'volume':1000+x}


def main():
    parser=argparse.ArgumentParser(); parser.add_argument('--symbols',type=int,required=True)
    parser.add_argument('--years',type=int,choices=(1,3),required=True)
    parser.add_argument('--pattern',choices=('simple','nested'),required=True); args=parser.parse_args()
    count=252*args.years; expression=node(args.pattern); backend=TalibBackend()
    start=time.perf_counter(); Evaluator(fields(count),backend,'explorer-2').evaluate(expression,'entry'); cold=time.perf_counter()-start
    start=time.perf_counter()
    for symbol in range(args.symbols): Evaluator(fields(count,symbol),backend,'explorer-2').evaluate(expression,'entry')
    seconds=time.perf_counter()-start; values=args.symbols*count
    print(json.dumps({'service':'S2','symbols':args.symbols,'years':args.years,'sessions':count,'pattern':args.pattern,
        'cold_seconds':round(cold,6),'warm_seconds':round(seconds,3),'values_per_second':round(values/seconds),
        'peak_rss_mib':round(peak_rss_mib(),2)}))


if __name__=='__main__': main()
