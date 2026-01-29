import time
import random
import threading

from flask import Flask, render_template, request
from flask_socketio import SocketIO

app = Flask(__name__)
app.config["SECRET_KEY"] = "change-me"

# IMPORTANT: Use threading mode on Windows (more reliable than eventlet)
socketio = SocketIO(
    app,
    async_mode="threading",
    cors_allowed_origins="*",
    logger=True,
    engineio_logger=False
)

# --------------------
# GLOBAL STATE
# --------------------
DoorStatus = "CLOSED"
LockStatus = "LOCKED"
AlarmStatus = "OFF"
SystemState = "ON"

timer_active = False
timer_end_time = 0
Password = []

# --------------------
# ROUTES
# --------------------
@app.route("/")
def index():
    return render_template("index.html")

# --------------------
# CONNECTION LOGGING
# --------------------
def get_client_ip():
    xf = request.headers.get("X-Forwarded-For")
    if xf:
        return xf.split(",")[0].strip()
    return request.remote_addr

@socketio.event
def connect():
    print(f"[CONNECT] sid={request.sid} ip={get_client_ip()}")

@socketio.event
def disconnect():
    print(f"[DISCONNECT] sid={request.sid} ip={get_client_ip()}")

@socketio.event
def IdentifyClient(data):
    name = (data or {}).get("name", "Unknown")
    ip = get_client_ip()

    if name.strip().lower() == "benedict":
        print(f"🔥🔥🔥 [BENEDICT CONNECTED] sid={request.sid} ip={ip} 🔥🔥🔥")
    else:
        print(f"[IDENTIFY] name={name} sid={request.sid} ip={ip}")

    socketio.emit("IdentifyAck", {"ok": True, "name": name}, to=request.sid)

# --------------------
# HELPERS
# --------------------
def log_activity(message: str):
    timestamp = time.strftime("%H:%M:%S")
    socketio.emit("Web_Log_Update", {"data": f"[{timestamp}] {message}"})
    print("LOG:", message)

def update_status():
    socketio.emit("Web_Status_Update", {
        "door": DoorStatus,
        "lock": LockStatus,
        "alarm": AlarmStatus,
        "system": SystemState
    })

def send_to_bbb(cmd: str, extra: dict | None = None):
    payload = {"cmd": cmd}
    if extra:
        payload.update(extra)

    socketio.emit("BBB_Command_Update", payload)
    socketio.emit("BBBW_AlertCommand", payload)

# --------------------
# EVENTS
# --------------------
@socketio.event
def SensorEvent(data):
    print("SensorEvent:", data)
    socketio.emit("Web_SensorEvent", data)

@socketio.event
def AlertCommand(command):
    print("AlertCommand from Web:", command)
    socketio.emit("BBBW_AlertCommand", command)

    if isinstance(command, dict) and "cmd" in command:
        send_to_bbb(command["cmd"])

@socketio.event
def DoorUnlock(RxData):
    global LockStatus, timer_active, timer_end_time, AlarmStatus
    LockStatus = "UNLOCKED"
    AlarmStatus = "OFF"
    send_to_bbb("MUTE_ALARM")
    log_activity("Valid Key: Door Unlocked (10s timer)")
    timer_active = True
    timer_end_time = time.time() + 10
    update_status()

@socketio.event
def DoorChecker(RxData):
    global DoorStatus, AlarmStatus, LockStatus
    raw = RxData.get("data")

    if raw == 0:
        DoorStatus = "OPEN"
        if SystemState == "ON" and LockStatus == "LOCKED" and timer_active is False:
            AlarmStatus = "ON"
            log_activity("ALARM: Illegal entry detected!")
            send_to_bbb("UNMUTE_ALARM")
        else:
            log_activity("Door Opened (Authorized)")
    else:
        DoorStatus = "CLOSED"
        if not timer_active:
            LockStatus = "LOCKED"
            send_to_bbb("UNMUTE_ALARM")
            log_activity("Door Closed. System Re-Locked.")
        else:
            log_activity("Door Closed (Timer still running)")

    update_status()

@socketio.event
def Browser_Command_Event(RxData):
    global AlarmStatus, SystemState, Password
    command = RxData.get("cmd")

    if command == "MUTE_ALARM":
        AlarmStatus = "MUTED"
        log_activity("Alarm Muted via Web")
        send_to_bbb("MUTE_ALARM")

    elif command == "UNMUTE_ALARM":
        AlarmStatus = "OFF"
        log_activity("Alarm Reset via Web")
        send_to_bbb("UNMUTE_ALARM")

    elif command == "ARM_SYSTEM":
        SystemState = "ON"
        log_activity("System ARMED")
        send_to_bbb("SYSTEM_ON")

    elif command == "DISARM_SYSTEM":
        SystemState = "OFF"
        AlarmStatus = "OFF"
        log_activity("System DISARMED")
        send_to_bbb("SYSTEM_OFF")

    elif command == "BOOK_PASS":
        Password = [random.randrange(1, 6) for _ in range(4)]
        log_activity(f"New Password Generated: {Password}")
        send_to_bbb("NEW_PASS", {"pass": Password})

    update_status()

# --------------------
# TIMER MONITOR (threading)
# --------------------
def countdown_monitor():
    global timer_active, AlarmStatus, LockStatus
    while True:
        if timer_active and time.time() >= timer_end_time:
            timer_active = False
            if DoorStatus == "OPEN":
                AlarmStatus = "ON"
                log_activity("Time Limit Exceeded! Alarm ON")
                send_to_bbb("UNMUTE_ALARM")
            else:
                LockStatus = "LOCKED"
                log_activity("Timer Expired. Door Relocked.")
                send_to_bbb("UNMUTE_ALARM")
            update_status()
        time.sleep(0.5)

# --------------------
# START SERVER
# --------------------
if __name__ == "__main__":
    threading.Thread(target=countdown_monitor, daemon=True).start()

    # Bind to all interfaces so other devices can connect
    print("Server running on http://0.0.0.0:5000 (use your PC IP in browser)")
    socketio.run(app, host="0.0.0.0", port=5000, allow_unsafe_werkzeug=True)
