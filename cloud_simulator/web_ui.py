"""Flask Web UI —— 实时监控 + 快捷下发指令（可选模块，仅 --web 模式导入）.

访问 http://localhost:{port}
依赖：flask、flask-cors（未安装时 main.py 会提示）
"""

from __future__ import annotations

import threading
import time
import uuid

from .logger import logger
from .cloud_simulator import CloudSimulator


# ---------------------------------------------------------------------------
# 极简单页 HTML（无外部依赖）
# ---------------------------------------------------------------------------

_PAGE = r"""
<!doctype html>
<html lang="zh">
<head>
<meta charset="utf-8">
<title>云端模拟器 · CT003</title>
<style>
  body { font-family: -apple-system, "Segoe UI", "Microsoft YaHei", sans-serif;
         margin:0; background:#0f172a; color:#e2e8f0; }
  .wrap { display:grid; grid-template-columns:260px 1fr; min-height:100vh; }
  nav { background:#1e293b; padding:18px; border-right:1px solid #334155; }
  main { padding:20px 28px; overflow:auto; }
  h1 { font-size:17px; color:#38bdf8; margin:0 0 12px; }
  h2 { font-size:13px; color:#94a3b8; margin:20px 0 8px; text-transform:uppercase; letter-spacing:1px; }
  button { background:#0ea5e9; color:#fff; border:0; padding:7px 12px; border-radius:5px;
           cursor:pointer; margin:3px 0; width:100%; font-size:13px; }
  button:hover { background:#0284c7; }
  button.danger { background:#dc2626; } button.danger:hover{ background:#b91c1c; }
  button.warn { background:#d97706; } button.warn:hover{ background:#b45309; }
  pre { background:#0b1220; padding:10px; border-radius:6px; overflow:auto;
        max-height:360px; font-size:11px; line-height:1.45; }
  table { width:100%; border-collapse:collapse; font-size:12px; }
  th,td { padding:6px 8px; border-bottom:1px solid #334155; text-align:left; }
  .dot { display:inline-block; width:9px; height:9px; border-radius:50%; margin-right:5px; }
  .ok { color:#22c55e } .warn { color:#f59e0b } .err { color:#ef4444 } .mq { color:#38bdf8 }
  .badge { background:#334155; padding:1px 7px; border-radius:10px; font-size:11px; }
</style>
</head>
<body>
<div class="wrap">
  <nav>
    <h1>☁️ CT003 云端模拟器</h1>
    <div style="font-size:12px; margin-bottom:4px;">cart_id: <span id="cart_id">--</span></div>
    <div style="font-size:12px;">连接: <span id="conn_state" class="warn">连接中…</span></div>
    <div style="font-size:12px;">系统: <span id="sys_state" class="badge">--</span></div>
    <div style="font-size:12px;">电量: <span id="soc">--</span></div>
    <div style="font-size:12px;">位置: <a id="loc_link" href="#" target="_blank" style="color:#22d3ee;text-decoration:none;">--</a></div>
    <div style="font-size:12px; word-break:break-all;">前缀: <code id="topic_prefix" style="color:#38bdf8">--</code></div>
    <div style="font-size:12px; word-break:break-all;">OTA前缀: <code id="ota_prefix" style="color:#a78bfa">--</code></div>
    <div style="font-size:12px;">远控: <span id="remote_state" class="badge">--</span></div>

    <h2>订单履约</h2>
    <button onclick="sendCmd('order')">📦 下发演示订单</button>
    <button class="danger" onclick="sendCmd('cancel')">❌ 取消 TASK-001</button>
    <button onclick="sendCmd('query')">🔍 查询 TASK-001</button>

    <h2>远控与设备</h2>
    <button class="warn" onclick="sendCmd('drive')">🚗 远控直行 3s</button>
    <button onclick="sendCmd('set-temp')">🌡️ 冰箱设 4.5℃</button>
    <button class="warn" onclick="sendCmd('force-unlock')">🔓 强制开 B柜</button>
    <button onclick="sendCmd('stop')">⏹ 停止咖啡机</button>

    <h2>配置与升级</h2>
    <button onclick="sendCmd('config')">⚙️ 动态配置</button>
    <label style="font-size:11px;color:#94a3b8;">应用层 OTA 版本：</label>
    <select id="ota_version_select" style="width:100%;padding:5px;margin:2px 0 6px;background:#0f172a;color:#e2e8f0;border:1px solid #334155;border-radius:4px;font-size:12px;">
      <option value="">加载中...</option>
    </select>
    <button class="warn" onclick="sendAppOta()">📲 应用层 OTA（真实 manifest）</button>
    <button onclick="sendCmd('chassis-ota')">🛠️ 底盘 OTA</button>
  </nav>

  <main>
    <h2>📍 实时位置</h2>
    <div style="background:#0b1220;border:1px solid #334155;border-radius:6px;padding:10px 12px;display:flex;gap:14px;align-items:stretch;">
      <div style="font-size:13px;line-height:1.9;white-space:nowrap;">
        纬度: <code id="loc_lat" style="color:#22d3ee">--</code><br>
        经度: <code id="loc_lng" style="color:#22d3ee">--</code><br>
        <a id="loc_map_link" href="#" target="_blank" style="color:#38bdf8;font-size:12px;">🗺 打开地图 →</a>
      </div>
      <div id="amap_container" style="flex:1;width:100%;min-height:200px;border-radius:4px;background:#0f172a;overflow:hidden;"></div>
    </div>

    <h2>📲 OTA 升级进度</h2>
    <div id="ota_progress_card" style="background:#0b1220;border:1px solid #334155;border-radius:6px;padding:10px 12px;font-size:13px;line-height:1.8;">
      暂无 OTA 任务<span style="color:#64748b;">（点击左侧「应用层 OTA」下发真实 manifest）</span>
    </div>

    <h2>📡 实时消息流（最近 200 条）</h2>
    <pre id="msg_log">等待消息…</pre>

    <h2>📋 任务清单</h2>
    <table>
      <thead><tr><th>task_id</th><th>order_id</th><th>state</th><th>final</th><th>last_event</th></tr></thead>
      <tbody id="task_body"></tbody>
    </table>

    <h2>🎛️ 设备指令流水（msg_id ↔ ACK）</h2>
    <table>
      <thead><tr><th>command</th><th>target/module</th><th>session</th><th>ACK</th><th>error</th></tr></thead>
      <tbody id="device_body"></tbody>
    </table>

    <h2>🚗 最新 state/report</h2>
    <pre id="state_report">等待上报…</pre>
  </main>
</div>

<script>
const logEl = document.getElementById('msg_log');
const cs = document.getElementById('conn_state');
const ss = document.getElementById('sys_state');
const soc = document.getElementById('soc');
const srEl = document.getElementById('state_report');

// ===== 高德地图（Key 与安全密钥由后端注入，未配置时降级为坐标+链接）=====
const AMAP_KEY = '__AMAP_KEY__';
const AMAP_SECURITY_CODE = '__AMAP_SECURITY_CODE__';
if (AMAP_SECURITY_CODE) { window._AMapSecurityConfig = { securityJsCode: AMAP_SECURITY_CODE }; }

let _amapPromise = null;
function loadAMap() {
  // 单例 Loader：已加载直接 resolve；否则动态建 script，onload/onerror 确定性回调
  if (window.AMap) return Promise.resolve(window.AMap);
  if (_amapPromise) return _amapPromise;
  if (!AMAP_KEY) return Promise.reject(new Error('NO_AMAP_KEY'));
  _amapPromise = new Promise((resolve, reject) => {
    const s = document.createElement('script');
    s.src = `https://webapi.amap.com/maps?v=2.0&key=${AMAP_KEY}&plugin=AMap.Scale`;
    s.onload = () => { window.AMap ? resolve(window.AMap) : reject(new Error('AMAP_LOAD_FAILED')); };
    s.onerror = () => { _amapPromise = null; reject(new Error('AMAP_SCRIPT_ERROR')); };
    document.head.appendChild(s);
  });
  return _amapPromise;
}

let _amapMap = null, _amapMarker = null;
function updateAmapMarker(lat, lng) {
  loadAMap().then(AMap => {
    if (!_amapMap) {
      _amapMap = new AMap.Map('amap_container', { zoom: 17, center: [lng, lat], viewMode: '2D' });
      _amapMap.addControl(new AMap.Scale());
      _amapMarker = new AMap.Marker({ position: [lng, lat], map: _amapMap });
    } else {
      _amapMap.setCenter([lng, lat], false, 300);   // 平滑移动，不重建地图（避免闪烁）
      _amapMarker.setPosition([lng, lat]);
    }
  }).catch(err => {
    const c = document.getElementById('amap_container');
    if (c && !c.dataset.warned) {
      c.dataset.warned = '1';
      const reason = err.message === 'NO_AMAP_KEY'
        ? '未配置高德 Key（启动时加 --amap-key，或设置环境变量 AMAP_KEY）'
        : '脚本加载失败（检查网络 / Key 域名白名单）';
      c.innerHTML = `<div style="color:#f59e0b;padding:34px 12px;text-align:center;font-size:13px;line-height:1.9;">⚠️ 高德地图未加载<br><span style="color:#94a3b8;font-size:12px;">${reason}</span></div>`;
    }
  });
}

function append(direction, topic, payload) {
  const color = direction === 'TX' ? '#f97316' : '#22c55e';
  const t = new Date().toLocaleTimeString();
  const line = `${t} <span style="color:${color}">[${direction}]</span> <span class="mq">${topic}</span>\n` +
               JSON.stringify(payload, null, 2);
  const block = document.createElement('div');
  block.innerHTML = line;
  logEl.prepend(block);
  while (logEl.childElementCount > 200) logEl.lastElementChild.remove();
}

async function sendCmd(cmd) {
  const r = await fetch('/api/cmd/' + cmd, {method:'POST'});
  const j = await r.json();
  if (j.topic) append('TX', j.topic, j.payload || {});
}

async function sendAppOta() {
  const sel = document.getElementById('ota_version_select');
  const v = sel.value;
  if (!v) { alert('请先在下拉框选择 OTA 版本'); return; }
  const r = await fetch('/api/cmd/app-ota?version=' + encodeURIComponent(v), {method:'POST'});
  const j = await r.json();
  if (j.error) { alert('OTA 下发失败: ' + j.error); return; }
  append('TX', j.topic, j.payload || {});
}

async function poll() {
  try {
    const r = await fetch('/api/poll');
    const j = await r.json();
    document.getElementById('cart_id').textContent = j.cart_id;
    if (j.connected) { cs.innerHTML='<span class="dot" style="background:#22c55e"></span>已连接'; cs.className='ok'; }
    else { cs.innerHTML='<span class="dot" style="background:#ef4444"></span>未连接'; cs.className='err'; }

    if (j.state_report) {
      ss.textContent = j.state_report.system_state || '--';
      soc.textContent = (j.state_report.battery||{}).soc + '%';
      srEl.textContent = JSON.stringify(j.state_report, null, 2);

      // 位置信息渲染（来自 state/report.location）
      const loc = j.state_report.location || {};
      const latEl = document.getElementById('loc_lat');
      const lngEl = document.getElementById('loc_lng');
      const mapLink = document.getElementById('loc_map_link');
      const leftLink = document.getElementById('loc_link');
      if (loc.latitude != null && loc.longitude != null) {
        const lat = Number(loc.latitude).toFixed(6);
        const lng = Number(loc.longitude).toFixed(6);
        latEl.textContent = lat; lngEl.textContent = lng;
        // 高德 uri 免 Key，国内打开快；嵌入地图由 updateAmapMarker 负责
        const amapUri = `https://uri.amap.com/marker?position=${lng},${lat}&name=${encodeURIComponent(j.cart_id||'cart')}&src=cloudsim&coordinate=gaode`;
        mapLink.href = amapUri; leftLink.href = amapUri;
        leftLink.textContent = `${lat}, ${lng}`;
        updateAmapMarker(lat, lng);
      } else {
        latEl.textContent = '--'; lngEl.textContent = '--';
        leftLink.textContent = '--'; leftLink.removeAttribute('href');
      }
    }
    for (const m of j.new_messages || []) append(m.direction, m.topic, m.payload);

    const tbody = document.getElementById('task_body');
    tbody.innerHTML = j.tasks.map(t =>
      `<tr><td>${t.task_id}</td><td>${t.order_id}</td><td>${t.state}</td>` +
      `<td>${t.final_status}</td><td>${t.last_event||''}</td></tr>`
    ).join('');

    document.getElementById('topic_prefix').textContent = j.topic_prefix || '(empty)';
    document.getElementById('ota_prefix').textContent = j.ota_prefix || '(empty)';
    const rs = j.remote_state || {};
    const re = document.getElementById('remote_state');
    re.textContent = rs.active ? `ACTIVE ${rs.session_id||''}` : (rs.last_cmd || '空闲');
    re.style.color = rs.active ? '#22c55e' : '#94a3b8';

    const db = document.getElementById('device_body');
    db.innerHTML = (j.device_log || []).slice().reverse().map(d => {
      const ack = d.ack_status ? d.ack_status : '<span class="warn">PENDING</span>';
      const err = d.ack_error ? `<span class="err">${d.ack_error}</span>` : '';
      return `<tr><td>${d.command||''}</td><td>${d.target||''}/${d.module_id||''}</td>` +
             `<td>${d.session_id||''}</td><td>${ack}</td><td>${err}</td></tr>`;
    }).join('');

    // OTA：填充版本下拉（仅变化时重建，避免闪烁）+ 渲染升级进度
    const otaSel = document.getElementById('ota_version_select');
    const otaVersions = j.ota_versions || [];
    if (otaVersions.length && otaSel.options.length !== otaVersions.length) {
      const cur = otaSel.value;
      otaSel.innerHTML = '';
      for (const v of otaVersions) {
        const opt = document.createElement('option');
        opt.value = v.version;
        opt.textContent = `v${v.version}  (${v.size_mb} MB, ${v.package_name})`;
        otaSel.appendChild(opt);
      }
      if (cur && otaVersions.some(x => x.version === cur)) otaSel.value = cur;
    }
    const otaCard = document.getElementById('ota_progress_card');
    const os = j.ota_status;
    if (os) {
      const stage = os.stage || '?';
      const prog = os.progress != null ? os.progress + '%' : '';
      const result = os.result ? ` → <span class="${os.result==='success'?'ok':'err'}">${os.result}</span>` : '';
      const ver = os.target_version ? `v${os.target_version}` : '';
      const task = os.ota_task_id || '';
      otaCard.innerHTML = `<b>任务</b> ${task} &nbsp; <b>目标</b> ${ver}<br><b>阶段</b> <span style="color:#38bdf8">${stage}</span> ${prog}${result}`;
    } else {
      otaCard.innerHTML = `暂无 OTA 任务<span style="color:#64748b;">（点击左侧「应用层 OTA」下发真实 manifest）</span>`;
    }
  } catch(e) { /* 忽略轮询瞬时错误 */ }
}
setInterval(poll, 1000);
poll();
</script>
</body>
</html>
"""


def run_web(sim: CloudSimulator, port: int = 8080,
            amap_key: str | None = None, amap_security_code: str | None = None) -> None:
    """启动 Flask 服务器（阻塞）.

    amap_key / amap_security_code：高德地图 JS API 2.0 密钥，注入到前端模板。
    未配置时前端自动降级为「经纬度展示 + 高德 uri 链接」，嵌入地图不显示。
    """
    try:
        from flask import Flask, jsonify, request
        from flask_cors import CORS
    except ImportError as e:
        raise ImportError("Web UI 需要 flask 和 flask-cors") from e

    app = Flask(__name__)
    CORS(app)

    new_msgs: list[dict] = []
    lock = threading.Lock()

    # hook 内部 _log，把每条消息推入前端队列
    _orig_log = sim._log

    def _hook_log(direction, topic, payload):
        _orig_log(direction, topic, payload)
        with lock:
            new_msgs.append({"direction": direction, "topic": topic, "payload": payload})
            if len(new_msgs) > 300:
                del new_msgs[:100]

    sim._log = _hook_log

    @app.route("/")
    def index():
        # 注入高德 Key（未配置则占位符替换为空，前端自动降级为坐标+链接）
        return (_PAGE
                .replace('__AMAP_KEY__', amap_key or '')
                .replace('__AMAP_SECURITY_CODE__', amap_security_code or ''))

    @app.get("/api/poll")
    def poll():
        with lock:
            msgs = list(new_msgs)
            new_msgs.clear()
        return jsonify({
            "cart_id": sim.cart_id,
            "topic_prefix": sim.get_topic_prefix(),
            "ota_prefix": sim.get_ota_prefix(),
            "connected": sim.client.is_connected(),
            "state_report": sim.get_state_report(),
            "tasks": sim.list_tasks(),
            "remote_state": sim.get_remote_state(),
            "device_log": sim.get_device_log(limit=30),
            "last_config_ack": sim.get_last_config_ack(),
            "last_ota_ack": sim.get_last_ota_ack(),
            "ota_versions": sim.list_ota_versions(),
            "ota_status": sim.get_ota_status(),
            "ota_base_url": sim.get_ota_base_url(),
            "new_messages": msgs,
        })

    @app.post("/api/cmd/<name>")
    def cmd(name):
        if name == "order":
            ts = int(time.time())
            order = sim.place_order(
                f"ORD-{ts}", f"TASK-{ts}",
                [
                    {
                        "action_id": "ACT-001",
                        "order_item_id": "ITEM-001",
                        "sku": "COFFEE_LATTE_L_HOT",
                        "target": "COFFEE_MACHINE",
                        "module_id": "COFFEE-01",
                        "action_type": "MAKE",
                        "params": {
                            "recipe_version": "v2.1", "pickup_code": "0088",
                            "qty": 1, "sugar": 0, "ice": "NO_ICE",
                            "cup_ml": 300, "temperature_mode": "HOT",
                        },
                    },
                    {
                        "action_id": "ACT-002",
                        "order_item_id": "ITEM-002",
                        "sku": "MERCH_CUP_01",
                        "target": "MERCHANDISE_CABINET",
                        "cabinet_id": "MERCH-01",
                        "action_type": "UNLOCK",
                        "params": {
                            "duration_sec": 60,
                            "authorized_rfid_list": ["RFID_M_001"],
                            "qty": 1,
                            "transaction_id": f"TXN-{uuid.uuid4().hex[:8]}",
                        },
                    },
                ],
                pickup_code="0088",
            )
            return jsonify({"topic": "cmd/order", "payload": order})

        if name == "cancel":
            p = sim.cancel_task("TASK-001")
            return jsonify({"topic": "cmd/cancel", "payload": p})

        if name == "query":
            p = sim.query_task("TASK-001")
            return jsonify({"topic": "cmd/query", "payload": p})

        if name == "drive":
            sim.enter_remote()

            def _drive():
                time.sleep(1)
                for _ in range(15):
                    try:
                        sim.drive_step(linear_x=0.2)
                    except RuntimeError:
                        break
                    time.sleep(0.2)
                try:
                    sim.drive_step(enable=False)
                    time.sleep(0.3)
                    sim.exit_remote()
                except RuntimeError:
                    pass

            threading.Thread(target=_drive, daemon=True).start()
            return jsonify({"topic": "cmd/device", "payload": {"note": "enter_remote 已发出"}})

        if name == "set-temp":
            p = sim.set_temperature("DRINK_FRIDGE", "FRIDGE-01", 4.5)
            return jsonify({"topic": "cmd/device", "payload": p})

        if name == "force-unlock":
            p = sim.force_unlock("MERCHANDISE_CABINET", "MERCH-01")
            return jsonify({"topic": "cmd/device", "payload": p})

        if name == "stop":
            p = sim.stop_device("COFFEE_MACHINE", "COFFEE-01")
            return jsonify({"topic": "cmd/device", "payload": p})

        if name == "config":
            p = sim.send_config(
                f"CFG-{uuid.uuid4().hex[:8]}", "v1.0",
                {"heartbeat_interval_sec": 30,
                 "allowed_skus": ["COFFEE_LATTE_L_HOT"]},
            )
            return jsonify({"topic": "config/update", "payload": p})

        if name == "app-ota":
            available = sim.list_ota_versions()
            version = request.args.get("version") or (available[-1]["version"] if available else None)
            if not version:
                return jsonify({"error": "无可用 OTA 版本（ota-packages 目录无 manifest）"}), 400
            try:
                p = sim.trigger_app_ota_from_manifest(version)
            except Exception as e:
                return jsonify({"error": str(e)}), 500
            return jsonify({"topic": "ota/app/version", "payload": p, "version": version})

        if name == "chassis-ota":
            p = sim.trigger_chassis_ota(
                f"OTA-CH-{uuid.uuid4().hex[:6].upper()}",
                "STM32G474", "v1.1.5",
                "https://ota.example.com/fw.bin",
                "e5f6g7h8i9j0", "MEQCIF...",
            )
            return jsonify({"topic": "ota/chassis/version", "payload": p})

        return jsonify({"error": "unknown cmd"}), 404

    logger.info(f"\n🌐 Web UI 已启动: http://localhost:{port}  (Ctrl+C 退出)\n")
    app.run(host="0.0.0.0", port=port, debug=False, use_reloader=False)
