"""Kiosk 模拟器 Web UI（v1.3 §3.2）.

以浏览器页面展示 Kiosk 从 RK 内网 Broker 订阅到的信息：
- 整车状态 local/cart/status（大徽章 + message）
- 任务事件 local/task/event（时间线，含取餐码 pickup_code）
- 时间同步 local/time/sync
- 连接 / 心跳在线状态
- 全部上行/下行消息流

启动方式：
    python -m kiosk_simulator.main --role kiosk --broker 192.168.2.2 --web --web-port 8081
"""

from __future__ import annotations

import json
import time
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from .kiosk_client import KioskSimulator


# 车态 → 徽章颜色（与云端模拟器 UI 色系对齐）
_STATE_STYLE = {
    "IDLE":         ("#10b981", "#064e3b"),
    "ORDERING":     ("#3b82f6", "#1e3a8a"),
    "MAKING":       ("#f59e0b", "#78350f"),
    "REMOTE_DRIVE": ("#a855f7", "#581c87"),
    "FAULT":        ("#ef4444", "#7f1d1d"),
}


def _state_color(state: str | None) -> tuple[str, str]:
    return _STATE_STYLE.get(state or "", ("#64748b", "#1e293b"))


def _fmt_ts(ts_ms: int | float | None) -> str:
    if not ts_ms:
        return "—"
    try:
        return time.strftime("%H:%M:%S", time.localtime(ts_ms / 1000.0))
    except Exception:
        return "—"


_PAGE = r"""<!DOCTYPE html>
<html lang="zh-CN">
<head>
<meta charset="utf-8">
<title>Kiosk 本地通信监视器</title>
<style>
  * { box-sizing: border-box; }
  body { margin:0; background:#0b1220; color:#e2e8f0; font-family:"Segoe UI",system-ui,sans-serif; }
  header { background:#1e293b; padding:14px 22px; border-bottom:1px solid #334155;
           display:flex; align-items:center; gap:18px; flex-wrap:wrap; }
  header h1 { font-size:17px; margin:0; }
  .sub { color:#94a3b8; font-size:12px; }
  .badge { display:inline-block; padding:2px 10px; border-radius:10px; font-size:12px; font-weight:600; }
  .badge.on  { background:#064e3b; color:#6ee7b7; }
  .badge.off { background:#7f1d1d; color:#fca5a5; }
  .wrap { display:grid; grid-template-columns: 1fr 1fr; gap:14px; padding:14px 22px; }
  .card { background:#0f172a; border:1px solid #334155; border-radius:8px; padding:14px 16px; }
  .card h2 { font-size:13px; color:#94a3b8; margin:0 0 10px; letter-spacing:.5px; text-transform:uppercase; }
  .hero { text-align:center; padding:24px 10px; }
  .state { font-size:52px; font-weight:800; letter-spacing:2px; }
  .state-msg { font-size:15px; color:#cbd5e1; margin-top:6px; }
  .state-time { font-size:12px; color:#64748b; margin-top:4px; }
  table { width:100%; border-collapse:collapse; font-size:12px; }
  th,td { padding:6px 8px; border-bottom:1px solid #1e293b; text-align:left; }
  th { color:#64748b; font-weight:600; }
  .flow { max-height:420px; overflow-y:auto; font-family:Consolas,monospace; font-size:11px; }
  .flow .row { padding:4px 6px; border-bottom:1px solid #1e293b; }
  .flow .rx { color:#7dd3fc; } .flow .tx { color:#fcd34d; }
  .flow .t { color:#64748b; }
  pre { background:#0b1220; padding:8px; border-radius:5px; font-size:11px;
        overflow:auto; margin:4px 0 0; color:#cbd5e1; }
  .pill { display:inline-block; padding:1px 8px; border-radius:9px; font-size:11px; font-weight:600; }
  .footer { padding:8px 22px 20px; color:#64748b; font-size:11px; }
  .empty { color:#475569; font-size:12px; padding:10px 4px; }
</style>
</head>
<body>
<header>
  <h1>📺 Kiosk 本地通信监视器</h1>
  <span class="sub" id="broker">broker: —</span>
  <span class="badge off" id="conn">未连接</span>
  <span class="badge off" id="hb">心跳 ALIVE</span>
</header>

<div class="wrap">
  <div class="card hero">
    <h2>整车状态 local/cart/status</h2>
    <div class="state" id="st_state" style="color:#64748b">—</div>
    <div class="state-msg" id="st_msg">等待数据…</div>
    <div class="state-time" id="st_time"></div>
  </div>

  <div class="card">
    <h2>时间同步 local/time/sync</h2>
    <div id="time_sync"><div class="empty">等待数据…</div></div>
  </div>

  <div class="card" style="grid-column: span 2;">
    <h2>任务事件时间线 local/task/event</h2>
    <table>
      <thead><tr><th>时间</th><th>task_id</th><th>action_id</th><th>status</th><th>进度</th><th>取餐码</th></tr></thead>
      <tbody id="task_tbody"><tr><td colspan="6" class="empty">暂无任务事件</td></tr></tbody>
    </table>
  </div>

  <div class="card" style="grid-column: span 2;">
    <h2>消息流（上行 TX / 下行 RX）</h2>
    <div class="flow" id="flow"></div>
  </div>
</div>

<div class="footer">每秒轮询 /api/poll · 仅展示 Kiosk 角色订阅到的 RK 内网消息，点单下单由云端模拟器下发</div>

<script>
let pollErr = 0;
function fmtTs(ms){ if(!ms) return '—'; const d=new Date(ms); return d.toTimeString().slice(0,8); }
function esc(s){ return String(s??'').replace(/[&<>"]/g, c=>({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;'}[c])); }
function pill(status){
  const map={QUEUED:'#64748b',EXECUTING:'#f59e0b',MAKING:'#f59e0b',
             PRODUCED:'#10b981',UNLOCKED:'#3b82f6',DOOR_CLOSED:'#0ea5e9',
             PICKED_UP:'#8b5cf6',FAILED:'#ef4444',CANCELLED:'#64748b',EXPIRED:'#64748b'};
  const c = map[status] || '#64748b';
  return `<span class="pill" style="background:${c};color:#0b1220">${esc(status)}</span>`;
}
async function poll(){
  try{
    const r = await fetch('/api/poll');
    const d = await r.json();
    pollErr = 0;
    document.getElementById('broker').textContent = 'broker: ' + (d.broker || '—') + ':' + (d.port||'');
    const conn = document.getElementById('conn');
    conn.textContent = d.connected ? '已连接' : '未连接';
    conn.className = 'badge ' + (d.connected ? 'on' : 'off');
    const hb = document.getElementById('hb');
    hb.textContent = d.hb_alive ? '心跳 ALIVE' : '心跳断开';
    hb.className = 'badge ' + (d.hb_alive ? 'on' : 'off');

    // 车态
    const st = d.cart_state;
    const stEl = document.getElementById('st_state');
    if (st){
      const colors = (d._state_color || ['#64748b','#1e293b']);
      stEl.textContent = st.state || '—';
      stEl.style.color = colors[0];
      stEl.style.textShadow = '0 0 22px ' + colors[1];
      document.getElementById('st_msg').textContent = st.message || '';
      document.getElementById('st_time').textContent = fmtTs(st.timestamp);
    }

    // 时间同步
    const ts = d.time_sync;
    const tsEl = document.getElementById('time_sync');
    if (ts){
      tsEl.innerHTML = `<pre>${esc(JSON.stringify(ts, null, 2))}</pre>`;
    }

    // task 时间线（v1.3 从 tasks[].actions[] 嵌套结构渲染）
    const TASK_STATUS_CN = {QUEUED:'排队中',EXECUTING:'制作中',MAKING:'制作中',PRODUCED:'已完成',
                           UNLOCKED:'已解锁',DOOR_CLOSED:'门已关',PICKED_UP:'已取餐',
                           FAILED:'失败',CANCELLED:'已取消',EXPIRED:'已过期',UNKNOWN:'未知'};
    const tasks = d.tasks || {};
    const allRows = [];
    for (const [tid, t] of Object.entries(tasks)) {
      const ev = t.event_version;
      const ts = t.updated_ts;
      for (const [aid, a] of Object.entries(t.actions || {})) {
        const cn = TASK_STATUS_CN[a.status] || a.status || '';
        const pick = a.pickup_code ?? '—';
        const prog = (a.progress != null) ? `${a.progress}%` : '';
        allRows.push({
          ts: ts, tid, ev, aid, status: a.status, cn, prog, pick,
          final: !!a.is_final,
        });
      }
    }
    // 按更新时间倒序，最新在上
    allRows.sort((x,y) => (y.ts||0) - (x.ts||0));
    const tb = document.getElementById('task_tbody');
    if (allRows.length){
      tb.innerHTML = allRows.map(r => {
        const fmts = fmtTs(r.ts);
        return `<tr ${r.final ? 'style="background:#064e3b33"' : ''}>
          <td>${fmts}</td>
          <td>${esc(r.tid)}<div style="color:#64748b;font-size:11px">ev=${r.ev}</div></td>
          <td>${esc(r.aid)}</td>
          <td>${pill(r.status)} <span style="color:#94a3b8;font-size:11px">${esc(r.cn)}</span></td>
          <td>${esc(r.prog)}</td>
          <td><span style="font-family:Consolas,monospace;font-weight:700;color:#fbbf24;font-size:15px">${esc(r.pick)}</span></td>
        </tr>`;
      }).join('');
    } else {
      tb.innerHTML = '<tr><td colspan="6" class="empty">暂无任务事件</td></tr>';
    }

    // 消息流（最新在下，自动滚到底）
    const flow = document.getElementById('flow');
    const msgs = d.messages || [];
    flow.innerHTML = msgs.map(m => {
      const dir = m.direction === 'TX' ? 'tx' : 'rx';
      const arrow = m.direction === 'TX' ? '↑' : '↓';
      const t = new Date((m.ts||0)*1000).toTimeString().slice(0,8);
      return `<div class="row"><span class="t">${t}</span> ` +
             `<span class="${dir}">${arrow} ${esc(m.topic)}</span> ` +
             `<span style="color:#94a3b8">${esc(JSON.stringify(m.payload))}</span></div>`;
    }).join('');
    flow.scrollTop = flow.scrollHeight;
  } catch(e){
    pollErr++;
    if (pollErr < 3) console.warn('poll failed', e);
  }
}
setInterval(poll, 1000);
poll();
</script>
</body>
</html>
"""


def run_web(kiosk: "KioskSimulator", port: int = 8081, host: str = "127.0.0.1") -> None:
    try:
        from flask import Flask, jsonify
    except ImportError as e:
        raise ImportError("Web UI 需要 flask（pip install flask flask-cors）") from e

    app = Flask(__name__)

    @app.route("/")
    def index():
        return _PAGE

    @app.get("/api/poll")
    def poll():
        state = kiosk.cart_state or {}
        color = _state_color(state.get("state"))
        return jsonify({
            "broker": kiosk.broker,
            "port": kiosk.port,
            "connected": kiosk.is_connected(),
            "hb_alive": kiosk.is_heartbeat_alive(),
            "cart_state": kiosk.cart_state,
            "tasks": kiosk.get_tasks(),
            "completed": kiosk.get_completed(),
            "time_sync": kiosk.latest_time_sync,
            "messages": kiosk.get_messages(limit=80),
            "_state_color": color,
        })

    app.run(host=host, port=port, debug=False, threaded=True)
