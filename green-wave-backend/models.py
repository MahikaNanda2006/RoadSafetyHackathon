from enum import Enum
from typing import List, Optional, Dict
from pydantic import BaseModel, Field
import time

class SignalState(str, Enum):
    NORMAL = "NORMAL"
    FLUSH = "FLUSH"         # Preempted Green for Ambulance
    RECOVERY = "RECOVERY"   # 5-min compensation for cross-traffic

class ApproachVector(str, Enum):
    NORTH = "NORTH"
    SOUTH = "SOUTH"
    EAST = "EAST"
    WEST = "WEST"

class Junction(BaseModel):
    id: str
    name: str
    lat: float
    lon: float
    lanes: int = 2
    saturation_flow_vps: float = 0.55  # Vehicles discharged per green second per lane
    state: SignalState = SignalState.NORMAL
    active_green_vector: Optional[ApproachVector] = None
    flush_duration_sec: int = 0
    recovery_ends_at: Optional[float] = None
    perpendicular_bonus_sec: int = 0

class AmbulanceTelemetry(BaseModel):
    ambulance_id: str
    lat: float
    lon: float
    speed_kmh: float
    heading: ApproachVector
    route_junction_ids: List[str]
    siren_active: bool = True
    timestamp: float = Field(default_factory=time.time)

class AcousticTriggerPayload(BaseModel):
    node_id: str
    junction_id: str
    approach_vector: ApproachVector
    doppler_approaching: bool
    confidence: float = Field(..., ge=0.0, le=1.0)
    queue_density_vehicles: int = 35  # Estimated backlog from camera/loop/Maps API

class BeatConstable(BaseModel):
    constable_id: str
    name: str
    badge: str
    lat: float
    lon: float
    junction_id: str
    status: str = "ON_DUTY"

class EscalationAlert(BaseModel):
    alert_id: str
    ambulance_id: str
    junction_id: str
    constable: BeatConstable
    lat: float
    lon: float
    speed_kmh: float
    reason: str
    created_at: float = Field(default_factory=time.time)