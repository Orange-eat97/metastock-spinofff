from collections import Counter
from ..domain.execution import Fault,check_costs

def simulate(run_id,payload,reader,repository,simulator):
    check_costs(payload.execution)
    manifest=reader.admit(payload)
    counts=Counter(succeeded=0,unavailable=0)
    reasons=Counter()
    for instrument,data,error in reader.batches(payload,manifest):
        if error:
            if payload.execution.research_mode == "price_series":
                evidence = manifest["instrument_inputs"][str(instrument)]
                repository.unavailable(run_id,instrument,error.code,payload.execution.initial_cash,
                                       warnings=evidence["warnings"],basis=evidence["price_basis"])
            else:
                repository.unavailable(run_id,instrument,error.code,payload.execution.initial_cash)
            counts["unavailable"]+=1
            reasons[error.code]+=1
        else:
            bars,entries,exits,warnings,basis=data
            result=simulator.run(bars,entries,exits,payload.execution,run_id,instrument)
            result.warnings.extend(warnings)
            repository.stage(run_id,instrument,result,basis)
            counts["succeeded"]+=1
        repository.heartbeat(run_id)
    if sum(counts.values())!=len(manifest["universe"]):
        raise RuntimeError("Instrument count mismatch")
    summary=dict(counts,unavailable_reasons=dict(reasons),partial=bool(counts["unavailable"]))
    if not counts["succeeded"]:
        raise Fault("ALL_INSTRUMENTS_UNAVAILABLE","No eligible instruments: "+str(dict(reasons)))
    repository.publish(run_id,payload,manifest,summary)
