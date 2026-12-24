"""Engine package containing the traffic simulator, 3-lamp signal FSM, failover manager, and corridor connector."""

from .corridor_connector import CorridorConnector
from .failover_manager import FailoverManager
from .signal_fsm import SignalFSM
from .simulator import TrafficSimulator

__all__ = ["TrafficSimulator", "SignalFSM", "FailoverManager", "CorridorConnector"]
