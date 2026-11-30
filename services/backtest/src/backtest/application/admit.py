from ..domain.execution import canonical,digest,check_costs

def admit(envelope,reader,repository):
    old=repository.replay(envelope.idempotency_key,digest(canonical(envelope.payload)))
    if old:
        return old
    check_costs(envelope.payload.execution)
    reader.admit(envelope.payload)
    return repository.submit(envelope)
