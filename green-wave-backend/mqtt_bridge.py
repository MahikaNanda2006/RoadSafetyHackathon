import json
import logging
import paho.mqtt.client as mqtt
from models import Junction
from console_monitor import log_event, MAGENTA

logger = logging.getLogger("MQTTBridge")
TOPIC_PREFIX = "greenwave/navimumbai/v1"

class SignalMQTTBridge:
    def __init__(self, broker: str = "broker.hivemq.com", port: int = 1883):
        self.broker = broker
        self.port = port
        self.connected = False
        self.client = mqtt.Client(mqtt.CallbackAPIVersion.VERSION2)
        try:
            self.client.connect(self.broker, self.port, keepalive=60)
            self.client.loop_start()
            self.connected = True
            log_event("MQTT BRIDGE", "Connected to Public Broker", {"Broker": f"{broker}:{port}", "Namespace": TOPIC_PREFIX}, MAGENTA)
        except Exception as e:
            logger.warning(f"MQTT broker offline ({e}). Running in simulated hardware mode.")

    def publish_signal_command(self, junction: Junction):
        topic = f"{TOPIC_PREFIX}/junction/{junction.id}/command"
        payload = {
            "junction_id": junction.id,
            "mode": junction.state.value,
            "green_vector": junction.active_green_vector.value if junction.active_green_vector else "AUTO_CYCLE",
            "flush_duration_sec": junction.flush_duration_sec,
            "perpendicular_bonus_sec": junction.perpendicular_bonus_sec
        }
        serialized = json.dumps(payload)
        if self.connected:
            self.client.publish(topic, serialized, qos=1)
        log_event("MQTT TX -> ESP32", f"Command Dispatched to {junction.id}", payload, MAGENTA)