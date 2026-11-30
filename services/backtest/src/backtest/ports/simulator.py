from typing import Protocol, Sequence
from uuid import UUID
from ..domain.events import Bar, Result
from ..domain.execution import Execution

class SimulatorPort(Protocol):
    def run(self,bars:Sequence[Bar],entry_mask:Sequence[bool|None],exit_mask:Sequence[bool|None],
            config:Execution,run_id:UUID,instrument_id:int)->Result: ...
