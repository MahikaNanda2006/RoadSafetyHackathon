import math
import time
import uuid
from typing import Dict, List, Optional
from models import (
    Junction, SignalState, AmbulanceTelemetry,
    AcousticTriggerPayload, BeatConstable, EscalationAlert, ApproachVector
)

def haversine_meters(lat1: float, lon1: float, lat2: float, lon2: float) -> float:
    R = 6371000.0
    phi1, phi2 = math.radians(lat1), math.radians(lat2)
    dphi = math.radians(lat2 - lat1)
    dlambda = math.radians(lon2 - lon1)
    a = math.sin(dphi / 2)**2 + math.cos(phi1) * math.cos(phi2) * math.sin(dlambda / 2)**2
    return 2 * R * math.atan2(math.sqrt(a), math.sqrt(1 - a))


class QueueFlushEngine:
    """Module 2: Calculates dynamic queue-drain time (15s to 90s) instead of static distance."""
    @staticmethod
    def calculate_flush_seconds(
        queue_vehicles: int,
        lanes: int,
        saturation_flow_vps: float,
        startup_lost_time_sec: float = 4.0
    ) -> int:
        effective_flow = max(lanes * saturation_flow_vps, 0.2)
        raw_drain_time = (queue_vehicles / effective_flow) + startup_lost_time_sec
        return int(max(15, min(90, math.ceil(raw_drain_time))))


class ZeroInstallAlertHub:
    """Module 3: Dispatches corridor alerts to Navigation APIs, Fleet SDKs & VMS Boards."""
    def __init__(self):
        self.alert_log: List[dict] = []

    def broadcast_corridor_alert(self, ambulance_id: str, junction: Junction, eta_sec: int):
        payload = {
            "timestamp": time.time(),
            "ambulance_id": ambulance_id,
            "junction_id": junction.id,
            "junction_name": junction.name,
            "eta_seconds": eta_sec,
            "channels": {
                "navigation_apis": {
                    "targets": ["Google_Maps_Partner_Feed", "Mappls_Live_Incident"],
                    "geofence_radius_m": 600,
                    "banner": f"EMERGENCY CORRIDOR: Keep Left Lane Clear at {junction.name}"
                },
                "gig_fleet_sdks": {
                    "targets": ["Swiggy_Rider_SDK", "Zomato_Fleet_Push", "Uber_Ola_Driver_Alert"],
                    "audio_chime": "AMBULANCE_APPROACHING_LEFT",
                    "priority": "CRITICAL"
                },
                "roadside_vms_hardware": {
                    "led_board_text": f"<<< AMBULANCE {eta_sec}s | CLEAR RIGHT LANE >>>",
                    "directional_horn_active": True
                }
            }
        }
        self.alert_log.append(payload)
        return payload


class ChokePointEscalationEngine:
    """Module 4: Detects stalls (<10 km/h in active green zone) & dispatches Beat Constable."""
    def __init__(self, constables: List[BeatConstable]):
        self.constables = constables
        self.active_escalations: Dict[str, EscalationAlert] = {}

    def evaluate_telemetry(
        self, telemetry: AmbulanceTelemetry, junctions: Dict[str, Junction]
    ) -> Optional[EscalationAlert]:
        if telemetry.speed_kmh >= 10.0:
            # Clear active stall alert if ambulance resumes moving
            self.active_escalations.pop(telemetry.ambulance_id, None)
            return None

        # Check if ambulance is within 350m of a FLUSHED (green) junction
        for j_id in telemetry.route_junction_ids:
            junction = junctions.get(j_id)
            if not junction or junction.state != SignalState.FLUSH:
                continue

            dist = haversine_meters(telemetry.lat, telemetry.lon, junction.lat, junction.lon)
            if dist <= 350.0:
                if telemetry.ambulance_id in self.active_escalations:
                    return self.active_escalations[telemetry.ambulance_id]

                nearest_constable = min(
                    self.constables,
                    key=lambda c: haversine_meters(telemetry.lat, telemetry.lon, c.lat, c.lon)
                )
                alert = EscalationAlert(
                    alert_id=f"ESC-{uuid.uuid4().hex[:6].upper()}",
                    ambulance_id=telemetry.ambulance_id,
                    junction_id=junction.id,
                    constable=nearest_constable,
                    lat=telemetry.lat,
                    lon=telemetry.lon,
                    speed_kmh=telemetry.speed_kmh,
                    reason=f"Ambulance stalled at {telemetry.speed_kmh:.1f} km/h inside active Green Wave ({int(dist)}m from {junction.name})."
                )
                self.active_escalations[telemetry.ambulance_id] = alert
                return alert
        return None


class CorridorRecoveryEngine:
    """Module 5: Transitions cleared junctions into a 300s perpendicular compensation phase."""
    RECOVERY_DURATION_SEC = 300  # 5 minutes

    @classmethod
    def trigger_recovery(cls, junction: Junction):
        junction.state = SignalState.RECOVERY
        junction.active_green_vector = None
        junction.flush_duration_sec = 0
        junction.recovery_ends_at = time.time() + cls.RECOVERY_DURATION_SEC
        junction.perpendicular_bonus_sec = 12  # +12s green to cross-streets per cycle

    @staticmethod
    def tick(junctions: Dict[str, Junction]) -> List[Junction]:
        now = time.time()
        updated = []
        for j in junctions.values():
            if j.state == SignalState.RECOVERY and j.recovery_ends_at and now >= j.recovery_ends_at:
                j.state = SignalState.NORMAL
                j.recovery_ends_at = None
                j.perpendicular_bonus_sec = 0
                updated.append(j)
        return updated