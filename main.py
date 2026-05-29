#!/usr/bin/env python3
"""WebSocket server with web UI for sending messages to connected Android clients."""

import asyncio
import json
import os
from datetime import datetime

from fastapi import FastAPI, WebSocket, WebSocketDisconnect
from fastapi.responses import HTMLResponse

app = FastAPI(title="WebSocket Test Server")

connected_clients: dict[str, WebSocket] = {}
client_counter = 0


def timestamp():
    return datetime.now().strftime("%H:%M:%S")


def build_message(msg_type: str, message: str) -> str:
    return json.dumps({
        "type": msg_type,
        "message": message,
        "server_time": datetime.now().isoformat(),
        "clients_connected": len(connected_clients),
    })


# --- Web UI ---

HTML_PAGE = """
<!DOCTYPE html>
<html lang="en">
<head>
<meta charset="UTF-8">
<meta name="viewport" content="width=device-width, initial-scale=1.0">
<title>WebSocket Server Console</title>
<style>
  * { margin: 0; padding: 0; box-sizing: border-box; }
  body { font-family: 'Segoe UI', system-ui, sans-serif; background: #0f1117; color: #e1e4e8; height: 100vh; display: flex; flex-direction: column; }
  header { background: #161b22; padding: 16px 24px; border-bottom: 1px solid #30363d; display: flex; align-items: center; justify-content: space-between; }
  header h1 { font-size: 18px; font-weight: 600; }
  #client-count { background: #238636; padding: 4px 12px; border-radius: 12px; font-size: 13px; }
  #log { flex: 1; overflow-y: auto; padding: 16px 24px; font-family: 'Fira Code', monospace; font-size: 13px; line-height: 1.6; }
  .log-entry { padding: 2px 0; }
  .log-time { color: #6e7681; }
  .log-info { color: #58a6ff; }
  .log-sent { color: #3fb950; }
  .log-received { color: #d2a8ff; }
  .log-error { color: #f85149; }
  .log-connect { color: #f0883e; }
  .bottom { background: #161b22; padding: 16px 24px; border-top: 1px solid #30363d; display: flex; gap: 12px; }
  input { flex: 1; background: #0d1117; border: 1px solid #30363d; color: #e1e4e8; padding: 10px 14px; border-radius: 8px; font-size: 14px; outline: none; }
  input:focus { border-color: #58a6ff; }
  button { background: #238636; color: white; border: none; padding: 10px 24px; border-radius: 8px; font-size: 14px; cursor: pointer; font-weight: 500; }
  button:hover { background: #2ea043; }
  button:disabled { background: #30363d; cursor: not-allowed; }
  #ws-url { background: #161b22; padding: 8px 24px; font-size: 12px; color: #6e7681; border-bottom: 1px solid #30363d; }
  #ws-url code { color: #58a6ff; }
</style>
</head>
<body>
  <header>
    <h1>WebSocket Server Console</h1>
    <span id="client-count">0 clients</span>
  </header>
  <div id="ws-url">Android clients connect to: <code id="ws-endpoint"></code></div>
  <div id="log"></div>
  <div class="bottom">
    <input id="msg" type="text" placeholder="Type a message to send to all clients..." autocomplete="off" />
    <button id="send-btn" onclick="sendMessage()">Send</button>
  </div>

<script>
  const log = document.getElementById('log');
  const msgInput = document.getElementById('msg');
  const clientCount = document.getElementById('client-count');
  const wsEndpoint = document.getElementById('ws-endpoint');

  const proto = location.protocol === 'https:' ? 'wss' : 'ws';
  const adminUrl = `${proto}://${location.host}/ws/admin`;
  const clientUrl = `${proto}://${location.host}/ws/client`;
  wsEndpoint.textContent = clientUrl;

  let ws;

  function addLog(text, cls = 'info') {
    const time = new Date().toLocaleTimeString();
    const div = document.createElement('div');
    div.className = 'log-entry';
    div.innerHTML = `<span class="log-time">[${time}]</span> <span class="log-${cls}">${text}</span>`;
    log.appendChild(div);
    log.scrollTop = log.scrollHeight;
  }

  function connect() {
    ws = new WebSocket(adminUrl);
    ws.onopen = () => addLog('Connected to server console', 'connect');
    ws.onmessage = (e) => {
      const data = JSON.parse(e.data);
      if (data.type === 'client_update') {
        clientCount.textContent = data.count + ' client' + (data.count !== 1 ? 's' : '');
      } else if (data.type === 'client_connected') {
        addLog(`Client connected: ${data.client_id}`, 'connect');
        clientCount.textContent = data.count + ' client' + (data.count !== 1 ? 's' : '');
      } else if (data.type === 'client_disconnected') {
        addLog(`Client disconnected: ${data.client_id}`, 'error');
        clientCount.textContent = data.count + ' client' + (data.count !== 1 ? 's' : '');
      } else if (data.type === 'client_message') {
        addLog(`From ${data.client_id}: ${data.message}`, 'received');
      } else if (data.type === 'sent') {
        addLog(`Sent to ${data.count} client(s): ${data.message}`, 'sent');
      }
    };
    ws.onclose = () => { addLog('Disconnected. Reconnecting...', 'error'); setTimeout(connect, 2000); };
  }

  function sendMessage() {
    const text = msgInput.value.trim();
    if (!text || !ws) return;
    ws.send(JSON.stringify({ action: 'send', message: text }));
    msgInput.value = '';
  }

  msgInput.addEventListener('keydown', (e) => { if (e.key === 'Enter') sendMessage(); });
  connect();
</script>
</body>
</html>
"""


@app.get("/", response_class=HTMLResponse)
async def index():
    return HTML_PAGE


# --- Admin WebSocket (browser UI) ---

admin_clients: set[WebSocket] = set()


async def notify_admins(data: dict):
    if admin_clients:
        msg = json.dumps(data)
        await asyncio.gather(
            *[a.send_text(msg) for a in admin_clients],
            return_exceptions=True,
        )


@app.websocket("/ws/admin")
async def admin_ws(websocket: WebSocket):
    await websocket.accept()
    admin_clients.add(websocket)
    # Send current client count
    await websocket.send_json({"type": "client_update", "count": len(connected_clients)})
    try:
        while True:
            data = await websocket.receive_json()
            if data.get("action") == "send":
                message = data["message"]
                msg = build_message("server_message", message)
                count = 0
                for cid, client in list(connected_clients.items()):
                    try:
                        await client.send_text(msg)
                        count += 1
                    except Exception:
                        pass
                await notify_admins({"type": "sent", "message": message, "count": count})
    except WebSocketDisconnect:
        pass
    finally:
        admin_clients.discard(websocket)


# --- Android Client WebSocket ---

@app.websocket("/ws/client")
async def client_ws(websocket: WebSocket):
    global client_counter
    await websocket.accept()
    client_counter += 1
    client_id = f"client-{client_counter}"
    connected_clients[client_id] = websocket
    print(f"[{timestamp()}] {client_id} connected ({len(connected_clients)} total)")
    await notify_admins({"type": "client_connected", "client_id": client_id, "count": len(connected_clients)})

    try:
        while True:
            message = await websocket.receive_text()
            print(f"[{timestamp()}] {client_id}: {message}")
            # Notify admin UI
            await notify_admins({"type": "client_message", "client_id": client_id, "message": message})
            # Echo back to client
            response = json.dumps({
                "type": "echo",
                "original": message,
                "server_time": datetime.now().isoformat(),
                "clients_connected": len(connected_clients),
            })
            await websocket.send_text(response)
    except WebSocketDisconnect:
        pass
    finally:
        connected_clients.pop(client_id, None)
        print(f"[{timestamp()}] {client_id} disconnected ({len(connected_clients)} total)")
        await notify_admins({"type": "client_disconnected", "client_id": client_id, "count": len(connected_clients)})


# --- Heartbeat ---

@app.on_event("startup")
async def start_heartbeat():
    asyncio.create_task(heartbeat_loop())


async def heartbeat_loop():
    while True:
        await asyncio.sleep(120)
        if connected_clients:
            msg = build_message("server_push", "heartbeat")
            print(f"[{timestamp()}] Heartbeat to {len(connected_clients)} client(s)")
            for cid, client in list(connected_clients.items()):
                try:
                    await client.send_text(msg)
                except Exception:
                    pass
