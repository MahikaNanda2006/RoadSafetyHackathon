import asyncio
from contextlib import asynccontextmanager
from typing import Dict, List
from fastapi import FastAPI, WebSocket, WebSocketDisconnect, HTTPException
from fastapi.middleware.cors import CORSMiddleware
from console_monitor import log_event, print_junction_board, GREEN, YELLOW, RED, CYAN

from models import (
    Junction, SignalState, ApproachVector,
    AmbulanceTelemetry, AcousticTriggerPayload, BeatConstable
)
from engines import (
    QueueFlushEngine, ZeroInstallAlertHub,
    ChokePointEscalationEngine, CorridorRecoveryEngine, haversine_meters
)
from mqtt_bridge import SignalMQTTBridge

# --- Seed Data (Navi Mumbai Corridor Demo) ---
JUNCTIONS: Dict[str, Junction] = {
    "JNC-01": Junction(
        id="JNC-01", name="Seawoods Grand Central Crossing",
        lat=19.0222, lon=73.0185, lanes=3, saturation_flow_vps=0.6
    ),
    "JNC-02": Junction(
        id="JNC-02", name="Nerul LP Flyover Junction",
        lat=19.0330, lon=73.0195, lanes=3, saturation_flow_vps=0.55
    ),
    "JNC-03": Junction(
        id="JNC-03", name="DY Patil Hospital Trauma Gate",
        lat=19.0425, lon=73.0250, lanes=2, saturation_flow_vps=0.5
    ),
}

CONSTABLES: List[BeatConstable] = [
    BeatConstable(constable_id="PC-104", name="HC Rajesh Patil", badge="NM-4412", lat=19.0225, lon=73.0187, junction_id="JNC-01"),
    BeatConstable(constable_id="PC-209", name="ASI Sunita Deshmukh", badge="NM-3108", lat=19.0332, lon=73.0196, junction_id="JNC-02"),
]

AMBULANCES: Dict[str, AmbulanceTelemetry] = {}
alert_hub = ZeroInstallAlertHub()
escalation_engine = ChokePointEscalationEngine(CONSTABLES)
mqtt_bridge = SignalMQTTBridge()

# --- WebSocket Connection Manager for Command Dashboard ---
class DashboardManager:
    def __init__(self):
        self.active_connections: List[WebSocket] = []

    async def connect(self, ws: WebSocket):
        await ws.accept()
        self.active_connections.append(ws)

    def disconnect(self, ws: WebSocket):
        if ws in self.active_connections:
            self.active_connections.remove(ws)

    async def broadcast(self, event_type: str, data: dict):
        message = {"event": event_type, "data": data}
        for conn in list(self.active_connections):
            try:
                await conn.send_json(message)
            except Exception:
                self.disconnect(conn)

ws_manager = DashboardManager()

# --- Background Task: Corridor Recovery Tick Loop ---
async def recovery_worker():
    while True:
        restored = CorridorRecoveryEngine.tick(JUNCTIONS)
        for j in restored:
            mqtt_bridge.publish_signal_command(j)
            await ws_manager.broadcast("SIGNAL_STATE_CHANGED", j.model_dump())
        await asyncio.sleep(1.0)

@asynccontextmanager
async def lifespan(app: FastAPI):
    task = asyncio.create_task(recovery_worker())
    yield
    task.cancel()

app = FastAPI(title="Adaptive Zero-Install Ambulance Green Wave API", lifespan=lifespan)
app.add_middleware(
    CORSMiddleware, allow_origins=["*"], allow_methods=["*"], allow_headers=["*"]
)

# --- 1. Acoustic Node Webhook (Edge ESP32 / RPi Siren Detection) ---
@app.post("/api/v1/triggers/acoustic")
async def acoustic_trigger(payload: AcousticTriggerPayload):
    junction = JUNCTIONS.get(payload.junction_id)
    if not junction:
        raise HTTPException(status_code=404, detail="Junction not found")

    if not payload.doppler_approaching or payload.confidence < 0.75:
        return {"status": "IGNORED", "reason": "Siren receding or low confidence"}

    flush_sec = QueueFlushEngine.calculate_flush_seconds(
        queue_vehicles=payload.queue_density_vehicles,
        lanes=junction.lanes,
        saturation_flow_vps=junction.saturation_flow_vps
    )

    junction.state = SignalState.FLUSH
    junction.active_green_vector = payload.approach_vector
    junction.flush_duration_sec = flush_sec
    junction.recovery_ends_at = None

    mqtt_bridge.publish_signal_command(junction)
    alert_payload = alert_hub.broadcast_corridor_alert("ACOUSTIC-DETECTED", junction, flush_sec)

    await ws_manager.broadcast("SIGNAL_STATE_CHANGED", junction.model_dump())
    await ws_manager.broadcast("ZERO_INSTALL_ALERT", alert_payload)

    return {"status": "PREEMPTED", "flush_seconds": flush_sec, "junction": junction}

# --- 2. Ambulance PWA / GPS Telemetry Ingestion ---
@app.post("/api/v1/telemetry/ambulance")
async def ingest_ambulance_telemetry(telemetry: AmbulanceTelemetry):
    AMBULANCES[telemetry.ambulance_id] = telemetry
    await ws_manager.broadcast("AMBULANCE_POSITION", telemetry.model_dump())

    # Module 4: Check for Choke-Point Stall (< 10 km/h inside Green Zone)
    escalation = escalation_engine.evaluate_telemetry(telemetry, JUNCTIONS)
    if escalation:
        await ws_manager.broadcast("CONSTABLE_ESCALATION", escalation.model_dump())

    # Evaluate upcoming route junctions for Preemption or Clearance -> Recovery
    for j_id in telemetry.route_junction_ids:
        junction = JUNCTIONS.get(j_id)
        if not junction:
            continue

        dist_m = haversine_meters(telemetry.lat, telemetry.lon, junction.lat, junction.lon)
        speed_mps = max(telemetry.speed_kmh / 3.6, 4.0)
        eta_sec = int(dist_m / speed_mps)

        # Trigger Flush if ambulance is within 750m upstream and junction is NORMAL
        if 40 < dist_m <= 750 and junction.state == SignalState.NORMAL and telemetry.siren_active:
            # Estimate queue density (in production, fetched from Google/Mappls Traffic API)
            simulated_queue = 42
            flush_sec = QueueFlushEngine.calculate_flush_seconds(
                simulated_queue, junction.lanes, junction.saturation_flow_vps
            )
            junction.state = SignalState.FLUSH
            junction.active_green_vector = telemetry.heading
            junction.flush_duration_sec = flush_sec

            mqtt_bridge.publish_signal_command(junction)
            alert_payload = alert_hub.broadcast_corridor_alert(telemetry.ambulance_id, junction, eta_sec)
            await ws_manager.broadcast("SIGNAL_STATE_CHANGED", junction.model_dump())
            await ws_manager.broadcast("ZERO_INSTALL_ALERT", alert_payload)

        # Module 5: Ambulance cleared intersection (< 25m pass-through) -> Start 5-min Recovery
        elif dist_m <= 25 and junction.state == SignalState.FLUSH:
            CorridorRecoveryEngine.trigger_recovery(junction)
            mqtt_bridge.publish_signal_command(junction)
            await ws_manager.broadcast("SIGNAL_STATE_CHANGED", junction.model_dump())

    return {
        "status": "OK",
        "active_escalation": escalation.model_dump() if escalation else None
    }

# --- 3. ICCC Control Room Manual Override ---
@app.post("/api/v1/iccc/override/{junction_id}")
async def iccc_manual_override(junction_id: str, state: SignalState, vector: ApproachVector = ApproachVector.NORTH):
    junction = JUNCTIONS.get(junction_id)
    if not junction:
        raise HTTPException(status_code=404, detail="Junction not found")

    if state == SignalState.RECOVERY:
        CorridorRecoveryEngine.trigger_recovery(junction)
    else:
        junction.state = state
        junction.active_green_vector = vector if state == SignalState.FLUSH else None
        junction.flush_duration_sec = 60 if state == SignalState.FLUSH else 0

    mqtt_bridge.publish_signal_command(junction)
    await ws_manager.broadcast("SIGNAL_STATE_CHANGED", junction.model_dump())
    return junction

# --- 4. Dashboard State Snapshot & Live WebSocket ---
@app.get("/api/v1/state")
async def get_system_state():
    return {
        "junctions": list(JUNCTIONS.values()),
        "ambulances": list(AMBULANCES.values()),
        "active_escalations": list(escalation_engine.active_escalations.values()),
        "recent_zero_install_alerts": alert_hub.alert_log[-10:]
    }

@app.websocket("/ws/dashboard")
async def dashboard_ws(websocket: WebSocket):
    await ws_manager.connect(websocket)
    try:
        while True:
            await websocket.receive_text()
    except WebSocketDisconnect:
        ws_manager.disconnect(websocket)