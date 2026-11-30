from typing import Protocol
import numpy as np

class IndicatorBackend(Protocol):
    version: str
    def calculate(self, name: str, arrays: list[np.ndarray], params: list[int | float]) -> np.ndarray: ...
