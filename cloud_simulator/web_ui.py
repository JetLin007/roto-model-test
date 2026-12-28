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
  nav { background:#1e293b; padding:18px; border-right:1px solid #334155;
        position: sticky; top: 0; align-self: start;
        height: 100vh; overflow-y: auto; box-sizing: border-box; }
  main { padding:20px 28px; }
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
  /* 行驶中按钮高亮（按住连发时） */
  button.drive-active {
    background:#f59e0b !important;
    color:#0f172a !important;
    box-shadow:0 0 0 3px rgba(245,158,11,0.35);
    transform:scale(0.96);
  }
  /* 驻车状态高亮（toggle 模式） */
  button.parking-on-active {
    background:#22c55e !important;
    color:#0f172a !important;
    box-shadow:0 0 0 3px rgba(34,197,94,0.35);
  }
  button.parking-off-active {
    background:#94a3b8 !important;
    color:#0f172a !important;
    box-shadow:0 0 0 3px rgba(148,163,184,0.35);
  }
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
    <div style="font-size:12px;">电压: <span id="voltage">--</span></div>
    <div style="font-size:12px;">电流: <span id="current_a">--</span></div>
    <div style="font-size:12px;">温度: <span id="batt_temp">--</span></div>
    <div style="font-size:12px;">健康度: <span id="health">--</span></div>
    <div style="font-size:12px;">来源: <span id="batt_source">--</span></div>
    <div style="font-size:12px;">位置: <a id="loc_link" href="#" target="_blank" style="color:#22d3ee;text-decoration:none;">--</a></div>
    <div style="font-size:12px; word-break:break-all;">前缀: <code id="topic_prefix" style="color:#38bdf8">--</code></div>
    <div style="font-size:12px; word-break:break-all;">OTA前缀: <code id="ota_prefix" style="color:#a78bfa">--</code></div>
    <div style="font-size:12px;">远控: <span id="remote_state" class="badge">--</span></div>

    <h2>订单履约</h2>
    <div id="order_catalog" style="font-size:12px;max-height:180px;overflow-y:auto;margin:4px 0;"></div>
    <button onclick="placeOrder()" style="width:100%;">📦 下发订单（已选 <span id="order_sel_count">0</span>）</button>
    <button class="danger" onclick="sendCmd('cancel')" style="width:100%;margin-top:4px;">❌ 取消 TASK-001</button>
    <button onclick="sendCmd('query')" style="width:100%;">🔍 查询 TASK-001</button>

    <h2>底盘运动控制</h2>
    <div style="display:flex;gap:4px;margin-bottom:4px;">
      <button id="remote_start_btn" class="warn" onclick="sendCmd('remote-start')" style="flex:1;">🟢 启动远控</button>
      <button class="danger" onclick="sendCmd('estop')" style="flex:1;">🛑 急停</button>
    </div>
    <div style="display:grid;grid-template-columns:repeat(3,1fr);gap:4px;margin-bottom:4px;">
      <button id="btn_LEFT"     onmousedown="driveStart('LEFT',event)"     onmouseup="driveStop()" onmouseleave="driveStop()" style="padding:10px;font-size:14px;">↶ 左转</button>
      <button id="btn_FORWARD"  onmousedown="driveStart('FORWARD',event)"  onmouseup="driveStop()" onmouseleave="driveStop()" style="padding:10px;font-size:14px;">⬆ 前进</button>
      <button id="btn_RIGHT"    onmousedown="driveStart('RIGHT',event)"    onmouseup="driveStop()" onmouseleave="driveStop()" style="padding:10px;font-size:14px;">↷ 右转</button>
      <button id="btn_STOP"     onclick="driveStop(true)"                  style="padding:10px;font-size:14px;">⏸ 停止</button>
      <button id="btn_BACKWARD" onmousedown="driveStart('BACKWARD',event)" onmouseup="driveStop()" onmouseleave="driveStop()" style="padding:10px;font-size:14px;">⬇ 后退</button>
      <button onclick="sendCmd('remote-exit')" style="padding:10px;font-size:14px;">🔚 退出</button>
    </div>
    <div style="display:flex;gap:4px;margin-bottom:4px;">
      <button id="btn_parking_on"  onclick="setParking(true)"  style="flex:1;">🅿️ 驻车</button>
      <button id="btn_parking_off" onclick="setParking(false)" style="flex:1;">🆓 解除驻车</button>
    </div>
    <div id="drive_state" style="font-size:11px;color:#64748b;margin:2px 0 6px 2px;">远控会话：<span id="session_state">未建立</span></div>

    <h2>远程开门</h2>
    <div style="display:grid;grid-template-columns:repeat(4,1fr);gap:4px;margin-bottom:4px;">
      <button class="warn" onclick="openDoor('A')" style="padding:8px;font-size:12px;">🚪 A</button>
      <button class="warn" onclick="openDoor('B')" style="padding:8px;font-size:12px;">🚪 B</button>
      <button class="warn" onclick="openDoor('C')" style="padding:8px;font-size:12px;">🚪 C</button>
      <button class="warn" onclick="openDoor('D')" style="padding:8px;font-size:12px;">🚪 D</button>
    </div>
    <div style="font-size:11px;color:#64748b;margin:0 0 6px 2px;line-height:1.5;">
      A=饮料柜 B=文创柜 C=冰柜 D=咖啡机柜
    </div>

    <h2>设备维护</h2>
    <button onclick="sendCmd('set-temp')">🌡️ 冰箱设 4.5℃</button>
    <button onclick="sendCmd('stop')">⏹ 停止咖啡机</button>

    <h2>配置与升级</h2>
    <button onclick="sendCmd('config')">⚙️ 动态配置</button>
    <label style="font-size:11px;color:#94a3b8;">应用层 OTA 版本：</label>
    <select id="ota_version_select" style="width:100%;padding:5px;margin:2px 0 6px;background:#0f172a;color:#e2e8f0;border:1px solid #334155;border-radius:4px;font-size:12px;">
      <option value="">加载中...</option>
    </select>
    <button class="warn" onclick="sendAppOta()">📲 应用层 OTA（真实 manifest）</button>
    <label style="font-size:11px;color:#94a3b8;">底盘固件版本（扫描 ota-packages/*.bin）：</label>
    <select id="chassis_fw_select" style="width:100%;padding:5px;margin:2px 0 4px;background:#0f172a;color:#e2e8f0;border:1px solid #334155;border-radius:4px;font-size:12px;" onchange="onChassisFwChange()">
      <option value="">未发现底盘固件</option>
    </select>
    <div id="chassis_fw_meta" style="font-size:11px;color:#64748b;margin:0 0 4px 2px;line-height:1.5;">—</div>
    <div style="display:flex;gap:4px;margin-bottom:4px;">
      <input id="chassis_model" value="STM32G474" placeholder="target_model" style="flex:1;padding:5px;background:#0f172a;color:#e2e8f0;border:1px solid #334155;border-radius:4px;font-size:12px;">
      <input id="chassis_ver" value="" placeholder="版本号(留空自动)" style="flex:1;padding:5px;background:#0f172a;color:#e2e8f0;border:1px solid #334155;border-radius:4px;font-size:12px;">
    </div>
    <button class="warn" onclick="sendChassisOta()">🛠️ 底盘 OTA（真实 .bin，IP 下载）</button>

    <h2>模拟异常控制</h2>
    <div style="display:flex;gap:4px;margin-bottom:4px;">
      <button id="sim_on_btn" class="danger" onclick="simOn()" style="flex:1;">🔴 开启</button>
      <button id="sim_off_btn" class="warn" onclick="simOff()" style="flex:1;">⚪ 关闭</button>
    </div>
    <div id="sim_status" style="font-size:11px;color:#64748b;margin-top:4px;line-height:1.5;">
      下发 cmd/device → 车端 sim_alarm_control_node：<br>
      开 → cmd=5 (SIM_ALARM_ON) BMS 告警全量注入<br>
      关 → cmd=6 (SIM_ALARM_OFF) 全部解除并恢复<br>
      当前状态：<span id="sim_state_text">--</span>
    </div>

    <h2>语音播报</h2>
    <textarea id="voice_text" rows="2" placeholder="输入要播报的自定义语音内容…" style="width:100%;padding:5px;margin:2px 0 4px;background:#0f172a;color:#e2e8f0;border:1px solid #334155;border-radius:4px;font-size:12px;resize:vertical;"></textarea>
    <div style="display:flex;gap:4px;margin-bottom:4px;">
      <select id="voice_priority" style="flex:1;padding:4px;background:#0f172a;color:#e2e8f0;border:1px solid #334155;border-radius:4px;font-size:11px;" title="优先级">
        <option value="">优先级默认</option>
        <option value="NORMAL">NORMAL</option>
        <option value="HIGH">HIGH</option>
      </select>
      <select id="voice_volume" style="flex:1;padding:4px;background:#0f172a;color:#e2e8f0;border:1px solid #334155;border-radius:4px;font-size:11px;" title="音量 0-10">
        <option value="">音量默认</option>
        <option value="5">5</option><option value="6">6</option><option value="7">7</option>
        <option value="8" selected>8</option><option value="9">9</option><option value="10">10</option>
      </select>
    </div>
    <select id="voice_speaker" style="width:100%;padding:4px;margin-bottom:4px;background:#0f172a;color:#e2e8f0;border:1px solid #334155;border-radius:4px;font-size:11px;" title="发音人（BY-E001 [m*]）">
      <option value="">发音人默认</option>
      <option value="3">晓玲（女声）</option>
      <option value="51">尹小坚（男声）</option>
      <option value="52">易小强（男声）</option>
      <option value="53">田蓓蓓（女声）</option>
      <option value="54">唐老鸭（效果器）</option>
      <option value="55">小燕子（女童声）</option>
    </select>
    <select id="voice_device" style="width:100%;padding:4px;margin-bottom:4px;background:#0f172a;color:#e2e8f0;border:1px solid #334155;border-radius:4px;font-size:11px;" title="目标 TTS 设备（0=第一路，1=第二路）">
      <option value="">设备 0（默认）</option>
      <option value="0">设备 0</option>
      <option value="1">设备 1</option>
    </select>
    <button onclick="sendVoice()" style="width:100%;">🔊 下发语音播报</button>
    <div style="font-size:11px;color:#64748b;margin-top:4px;line-height:1.5;">
      下发 cmd/voice → 车端 bridge 转 ROS /voice_play → driver_audio 播放
    </div>
    <button onclick="voiceQuery()" style="width:100%;margin-top:6px;">🔄 刷新语音库（QUERY）</button>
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

    <h2>🏷 RFID 盘点记录（rfid/inventory ↔ 柜门盘点）</h2>
    <div style="background:#0b1220;border:1px solid #334155;border-radius:6px;padding:10px 12px;font-size:12px;">
      <div id="rfid_latest_card" style="line-height:1.8;color:#64748b;">暂无盘点记录（等车端关门后上报 rfid/inventory）</div>
      <div style="color:#94a3b8;margin:8px 0 4px;border-top:1px solid #1e293b;padding-top:6px;">最近历史（<span id="rfid_hist_count">0</span>）</div>
      <table style="width:100%;font-size:11px;">
        <thead><tr>
          <th>时间</th><th>cabinet</th><th>task/action</th><th>txn</th><th>baseline</th><th>current</th><th>TAKEN</th><th>ADDED</th><th>verification</th>
        </tr></thead>
        <tbody id="rfid_hist_body"><tr><td colspan="9" style="color:#475569;">暂无历史</td></tr></tbody>
      </table>
    </div>

    <h2>🎙️ 语音库管理（voice/library ↔ cmd/voice_config）</h2>
    <div style="background:#0b1220;border:1px solid #334155;border-radius:6px;padding:10px 12px;font-size:12px;">
      <div style="display:flex;gap:8px;align-items:center;margin-bottom:8px;flex-wrap:wrap;">
        <button onclick="voiceQuery()" style="padding:4px 12px;">🔄 刷新（QUERY）</button>
        <button onclick="voicePlayLoop()" id="voice_play_loop_btn" style="padding:4px 12px;">🔁 循环播放一遍</button>
        <select id="voice_play_device" style="padding:3px 6px;background:#0f172a;color:#e2e8f0;border:1px solid #334155;border-radius:3px;font-size:11px;" title="循环播放目标设备">
          <option value="all">两路都播</option>
          <option value="0">dev0</option>
          <option value="1">dev1</option>
        </select>
        <span id="voice_play_progress" style="color:#f59e0b;font-size:11px;display:none;"></span>
        <span id="voice_ack_status" style="color:#64748b;font-size:11px;">未操作</span>
        <span style="margin-left:auto;color:#64748b;font-size:11px;">车端上报后自动刷新 · 表格内直接编辑 text / 勾选 enabled</span>
      </div>

      <div style="color:#94a3b8;margin:6px 0 4px;">TTS 设备（device_index → cart_485_port(N+2)）</div>
      <div id="voice_devices" style="display:flex;gap:6px;flex-wrap:wrap;margin-bottom:8px;">
        <span style="color:#475569;">暂无设备数据，点「刷新」</span>
      </div>

      <div style="color:#94a3b8;margin:6px 0 4px;">语音条目（按 scene + enabled 路由播报）</div>
      <table style="width:100%;font-size:11px;">
        <thead><tr>
          <th>id</th><th>dev</th><th>scene</th><th>text</th><th>speaker</th><th>vol</th><th>enabled</th><th>sort</th><th>操作</th>
        </tr></thead>
        <tbody id="voice_items_body"><tr><td colspan="9" style="color:#475569;">暂无条目，点下方新增或刷新</td></tr></tbody>
      </table>

      <details style="margin-top:8px;"><summary style="cursor:pointer;color:#38bdf8;">＋ 新增语音条目（ADD）</summary>
        <div style="display:flex;gap:4px;flex-wrap:wrap;margin-top:6px;align-items:center;">
          <input id="vadd_scene" placeholder="scene*" style="flex:1;min-width:80px;padding:3px;background:#0f172a;color:#e2e8f0;border:1px solid #334155;border-radius:3px;font-size:11px;">
          <input id="vadd_text" placeholder="text*" style="flex:2;min-width:130px;padding:3px;background:#0f172a;color:#e2e8f0;border:1px solid #334155;border-radius:3px;font-size:11px;">
          <select id="vadd_device" style="padding:3px;background:#0f172a;color:#e2e8f0;border:1px solid #334155;border-radius:3px;font-size:11px;" title="device_index">
            <option value="0">dev0</option><option value="1">dev1</option>
          </select>
          <select id="vadd_speaker" style="padding:3px;background:#0f172a;color:#e2e8f0;border:1px solid #334155;border-radius:3px;font-size:11px;" title="speaker（空=设备默认）">
            <option value="">默认</option>
            <option value="3">3晓玲</option><option value="51">51</option><option value="52">52</option><option value="53">53</option><option value="54">54</option><option value="55">55</option>
          </select>
          <input id="vadd_volume" type="number" min="0" max="10" placeholder="vol" style="width:48px;padding:3px;background:#0f172a;color:#e2e8f0;border:1px solid #334155;border-radius:3px;font-size:11px;">
          <label style="font-size:11px;color:#94a3b8;"><input type="checkbox" id="vadd_enabled" checked> enabled</label>
          <input id="vadd_sort" type="number" value="1" style="width:42px;padding:3px;background:#0f172a;color:#e2e8f0;border:1px solid #334155;border-radius:3px;font-size:11px;" title="sort_order">
          <button onclick="voiceAdd()" style="padding:3px 10px;">新增</button>
        </div>
      </details>

      <details style="margin-top:6px;"><summary style="cursor:pointer;color:#f59e0b;">⚠ 全量替换/清空（REPLACE，事务保证）</summary>
        <div style="margin-top:6px;">
          <select id="vrep_device" style="padding:3px;background:#0f172a;color:#e2e8f0;border:1px solid #334155;border-radius:3px;font-size:11px;">
            <option value="0">只替换 dev0</option>
            <option value="1">只替换 dev1</option>
            <option value="255">清空全库（255）</option>
          </select>
          <textarea id="vrep_items" rows="2" placeholder='items JSON，例：[{"scene":"boot","text":"系统启动"}]；清空传 []' style="width:100%;margin-top:4px;padding:3px;background:#0f172a;color:#e2e8f0;border:1px solid #334155;border-radius:3px;font-size:11px;font-family:monospace;"></textarea>
          <button onclick="voiceReplace()" style="margin-top:4px;padding:3px 10px;">执行 REPLACE</button>
        </div>
      </details>
    </div>

    <h2>🚨 告警</h2>
    <div style="background:#0b1220;border:1px solid #334155;border-radius:6px;padding:10px 12px;font-size:12px;">
      <div style="margin-bottom:6px;color:#f87171;font-weight:bold;">当前活跃（<span id="active_alarm_count">0</span>）</div>
      <div id="active_alarms_list" style="color:#fca5a5;line-height:1.7;">暂无活跃告警</div>
      <div style="margin:8px 0 4px;color:#94a3b8;border-top:1px solid #1e293b;padding-top:6px;">最近历史</div>
      <div id="alarm_history_list" style="color:#94a3b8;max-height:180px;overflow-y:auto;line-height:1.7;">暂无告警记录</div>
    </div>

    <h2>📡 实时消息流（最近 200 条）</h2>
    <pre id="msg_log">等待消息…</pre>

    <h2>📋 任务清单</h2>
    <table>
      <thead><tr><th>task_id</th><th>order_id</th><th>state</th><th>final</th><th>last_event</th><th>异常</th></tr></thead>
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

let _catalogLoaded = false;
async function loadCatalog() {
  try {
    const r = await fetch('/api/catalog');
    const cats = await r.json();
    const box = document.getElementById('order_catalog');
    if (!box) return;
    box.innerHTML = cats.map(c => `
      <div style="margin-bottom:5px;">
        <div style="color:#94a3b8;font-weight:bold;margin:2px 0 1px;">${c.name}</div>
        ${c.skus.map(s => `
          <label style="display:block;padding:1px 0;color:#cbd5e1;cursor:pointer;">
            <input type="checkbox" data-category="${c.key}" data-sku="${s.sku}" onchange="updateOrderSelCount()"> ${s.name}
          </label>`).join('')}
      </div>`).join('');
  } catch (e) { /* 静默：catalog 拉取失败不影响其他功能 */ }
}
function updateOrderSelCount() {
  const n = document.querySelectorAll('#order_catalog input[type=checkbox]:checked').length;
  const el = document.getElementById('order_sel_count');
  if (el) el.textContent = n;
}
async function placeOrder() {
  const checks = document.querySelectorAll('#order_catalog input[type=checkbox]:checked');
  const items = [];
  checks.forEach(c => items.push({category: c.dataset.category, sku: c.dataset.sku}));
  if (!items.length) { alert('请先勾选要下单的商品'); return; }
  const r = await fetch('/api/cmd/order', {
    method: 'POST',
    headers: {'Content-Type': 'application/json'},
    body: JSON.stringify({items: items}),
  });
  const j = await r.json();
  if (j.error) { alert('下单失败: ' + j.error); return; }
  append('TX', j.topic, j.payload || {});
  checks.forEach(c => c.checked = false);
  updateOrderSelCount();
}
async function sendCmd(cmd) {
  const r = await fetch('/api/cmd/' + cmd, {method:'POST'});
  const j = await r.json();
  if (j.topic) append('TX', j.topic, j.payload || {});
}

// 远控运动控制：按住 10Hz 连续下发速度帧，松开立即发 STOP
let _driveTimer = null;
let _driveDir = null;

async function _driveOnce(direction) {
  const r = await fetch('/api/cmd/drive-step', {
    method:'POST',
    headers:{'Content-Type':'application/json'},
    body: JSON.stringify({direction: direction})
  });
  const j = await r.json();
  if (j.topic) append('TX', j.topic, j.payload || {});
  if (j.error) { driveStop(true); alert(j.error); }
}

function driveStart(direction, evt) {
  if (evt) evt.preventDefault();
  if (_driveTimer) return;  // 已在连发中
  _driveDir = direction;
  // 立即发第一帧（无延迟）
  _driveOnce(direction);
  // 10Hz 连续下发（每 100ms 一帧）
  _driveTimer = setInterval(() => _driveOnce(direction), 100);
  // 按钮高亮反馈
  const btn = document.getElementById('btn_' + direction);
  if (btn) btn.classList.add('drive-active');
}

function driveStop(sendStopFrame) {
  if (_driveTimer) { clearInterval(_driveTimer); _driveTimer = null; }
  // 清除所有高亮
  ['FORWARD','BACKWARD','LEFT','RIGHT'].forEach(d => {
    const b = document.getElementById('btn_' + d);
    if (b) b.classList.remove('drive-active');
  });
  // 松开/点停止按钮时，发一帧零速度
  if (sendStopFrame !== false && _driveDir) {
    _driveOnce('STOP');
  }
  _driveDir = null;
}

// 驻车 toggle：点哪个亮哪个，互斥
async function setParking(enable) {
  const cmd = enable ? 'parking-on' : 'parking-off';
  const r = await fetch('/api/cmd/' + cmd, {method:'POST'});
  const j = await r.json();
  if (j.topic) append('TX', j.topic, j.payload || {});
  // 按钮高亮互斥
  const onBtn  = document.getElementById('btn_parking_on');
  const offBtn = document.getElementById('btn_parking_off');
  onBtn.classList.remove('parking-on-active');
  offBtn.classList.remove('parking-off-active');
  if (enable) onBtn.classList.add('parking-on-active');
  else        offBtn.classList.add('parking-off-active');
}

async function openDoor(door) {
  const r = await fetch('/api/cmd/open-door', {
    method:'POST',
    headers:{'Content-Type':'application/json'},
    body: JSON.stringify({door: door})
  });
  const j = await r.json();
  if (j.topic) append('TX', j.topic, j.payload || {});
  if (j.error) alert(j.error);
}

async function simOn() {
  // 开启模拟告警：单发 cmd/device(command=5 SIM_ALARM_ON)，命令流水由 poll 自动带回
  await fetch('/api/cmd/sim-on', {method:'POST'});
}
async function simOff() {
  // 关闭模拟告警：单发 cmd/device(command=6 SIM_ALARM_OFF)，命令流水由 poll 自动带回
  await fetch('/api/cmd/sim-off', {method:'POST'});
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

async function sendChassisOta() {
  const sel = document.getElementById('chassis_fw_select');
  const f = sel.value;
  if (!f) { alert('未发现底盘固件 .bin，请先放入 ota-packages/ 目录'); return; }
  const model = document.getElementById('chassis_model').value.trim() || 'STM32G474';
  const ver = document.getElementById('chassis_ver').value.trim();
  const q = new URLSearchParams({filename: f, model: model});
  if (ver) q.set('version', ver);
  const r = await fetch('/api/cmd/chassis-ota?' + q.toString(), {method:'POST'});
  const j = await r.json();
  if (j.error) { alert('底盘 OTA 下发失败: ' + j.error); return; }
  append('TX', j.topic, j.payload || {});
}

// 底盘固件下拉选中联动：自动填充 target_version + 展示元信息
let chassisFwList = [];
function onChassisFwChange() {
  const sel = document.getElementById('chassis_fw_select');
  const meta = document.getElementById('chassis_fw_meta');
  const verInput = document.getElementById('chassis_ver');
  const fw = chassisFwList.find(x => x.filename === sel.value);
  if (!fw) {
    meta.textContent = '—';
    return;
  }
  // 自动填充版本号（用户可覆盖）
  verInput.value = fw.version;
  meta.innerHTML =
    `文件: <code>${fw.filename}</code><br>` +
    `大小: ${fw.size_mb} MB &nbsp; sha256: <code>${fw.sha256_short}…</code>`;
}

async function sendVoice() {
  const ta = document.getElementById('voice_text');
  const text = (ta.value || '').trim();
  if (!text) { alert('请输入语音内容'); return; }
  const volume = document.getElementById('voice_volume').value;
  const priority = document.getElementById('voice_priority').value;
  const speaker = document.getElementById('voice_speaker').value;
  const device = document.getElementById('voice_device').value;
  const body = { text };
  if (volume) body.volume = parseInt(volume, 10);
  if (priority) body.priority = priority;
  if (speaker) body.speaker = parseInt(speaker, 10);
  if (device) body.device_index = parseInt(device, 10);
  const r = await fetch('/api/cmd/voice', {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify(body),
  });
  const j = await r.json();
  if (j.error) { alert('语音下发失败: ' + j.error); return; }
  // 后端 send_voice 已 _log，poll 会自动推上来，不重复 append
  ta.value = '';
}

// ===== 语音库管理（cmd/voice_config ↔ voice/library） =====
function _speakerLabel(s) {
  if (s === null || s === undefined || s === '') return '默认';
  const m = {3:'3晓玲',51:'51尹小坚',52:'52易小强',53:'53田蓓蓓',54:'54唐老鸭',55:'55小燕子'};
  return m[s] || s;
}

async function voiceConfig(body) {
  const r = await fetch('/api/cmd/voice_config', {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify(body),
  });
  const j = await r.json();
  if (j.error) { alert('语音库操作失败: ' + j.error); return null; }
  append('TX', j.topic, j.payload || {});
  return j.payload;
}

function voiceQuery() { voiceConfig({ action: 'QUERY' }); }

function voiceAdd() {
  const scene = document.getElementById('vadd_scene').value.trim();
  const text = document.getElementById('vadd_text').value.trim();
  if (!scene || !text) { alert('scene 和 text 必填'); return; }
  const item = { scene, text };
  item.device_index = parseInt(document.getElementById('vadd_device').value, 10);
  const sp = document.getElementById('vadd_speaker').value;
  if (sp) item.speaker = parseInt(sp, 10);
  const vol = document.getElementById('vadd_volume').value;
  if (vol) item.volume = parseInt(vol, 10);
  item.enabled = document.getElementById('vadd_enabled').checked;
  const so = document.getElementById('vadd_sort').value;
  if (so) item.sort_order = parseInt(so, 10);
  voiceConfig({ action: 'ADD', item });
  document.getElementById('vadd_scene').value = '';
  document.getElementById('vadd_text').value = '';
}

function voiceUpdateItem(id, fields) {
  const item = Object.assign({ id }, fields);
  voiceConfig({ action: 'UPDATE', item });
}

function voiceInlineText(id, text) {
  text = (text || '').trim();
  if (!text) return;
  voiceUpdateItem(id, { text });
}

function voiceEditItem(item) {
  const copy = Object.assign({}, item);
  delete copy.updated_at;
  const s = prompt('编辑语音条目（修改后下发 UPDATE，只改填了的字段；port 不可改）', JSON.stringify(copy, null, 2));
  if (!s) return;
  try {
    const parsed = JSON.parse(s);
    parsed.id = item.id;
    voiceConfig({ action: 'UPDATE', item: parsed });
  } catch (e) { alert('JSON 解析失败: ' + e.message); }
}

function voiceDeleteItem(id) {
  if (!confirm('确认删除条目 id=' + id + ' ?')) return;
  voiceConfig({ action: 'DELETE', item: { id } });
}

function voiceEditDevice(dev) {
  const copy = Object.assign({}, dev);
  delete copy.port;
  delete copy.baudrate;
  const s = prompt('编辑设备默认参数（下发 UPDATE_DEVICE；port / baudrate 不可改）', JSON.stringify(copy, null, 2));
  if (!s) return;
  try {
    const parsed = JSON.parse(s);
    parsed.device_index = dev.device_index;
    delete parsed.port;
    delete parsed.baudrate;
    voiceConfig({ action: 'UPDATE_DEVICE', device: parsed });
  } catch (e) { alert('JSON 解析失败: ' + e.message); }
}

function voiceReplace() {
  const device_index = parseInt(document.getElementById('vrep_device').value, 10);
  const raw = document.getElementById('vrep_items').value.trim() || '[]';
  let items;
  try { items = JSON.parse(raw); } catch (e) { alert('items JSON 解析失败: ' + e.message); return; }
  if (!Array.isArray(items)) { alert('items 必须是数组'); return; }
  if (!confirm('确认 REPLACE device_index=' + device_index + ' 共 ' + items.length + ' 条？（255=清空全库）')) return;
  voiceConfig({ action: 'REPLACE', device_index, items });
}

function renderVoiceLibrary(j) {
  const ackEl = document.getElementById('voice_ack_status');
  if (ackEl) {
    const a = j.last_voice_config_ack;
    if (a) {
      const ok = a.status === 'SUCCESS';
      ackEl.innerHTML = (ok ? '<span style="color:#22c55e">●</span> ' : '<span style="color:#ef4444">●</span> ') +
        'ACK ' + a.status + (a.error_code ? ' err=' + a.error_code : '') +
        ' <span style="color:#475569">msg=' + String(a.ack_msg_id || '').slice(0, 8) + '</span>';
    }
  }
  const lib = j.voice_library;
  if (!lib) return;
  _voiceLibCache = { items: lib.items || [] };
  const devBox = document.getElementById('voice_devices');
  if (devBox) {
    const devs = lib.devices || [];
    if (!devs.length) { devBox.innerHTML = '<span style="color:#475569;">暂无设备</span>'; }
    else {
      devBox.innerHTML = devs.map(d => {
        const tag = d.enabled ? '<span style="color:#22c55e">●</span>' : '<span style="color:#64748b">○</span>';
        const dj = JSON.stringify(d).replace(/'/g, '&#39;');
        return '<div style="background:#0f172a;border:1px solid #334155;border-radius:4px;padding:5px 8px;min-width:150px;">' +
          '<div style="display:flex;justify-content:space-between;">' +
          '<span style="color:#38bdf8;font-weight:bold;">dev' + d.device_index + '</span><span>' + tag + '</span></div>' +
          '<div style="color:#94a3b8;font-size:10px;line-height:1.6;">' +
          'spk=' + _speakerLabel(d.default_speaker) + ' vol=' + d.default_volume + '<br>' +
          'timeout=' + d.timeout + 's<br>inter=' + d.inter_msg_ms + 'ms</div>' +
          '<button onclick=\'voiceEditDevice(' + dj + ')\' style="margin-top:3px;padding:1px 6px;font-size:10px;">编辑默认</button></div>';
      }).join('');
    }
  }
  const tb = document.getElementById('voice_items_body');
  if (tb) {
    const items = lib.items || [];
    if (!items.length) { tb.innerHTML = '<tr><td colspan="9" style="color:#475569;">暂无条目</td></tr>'; }
    else {
      tb.innerHTML = items.map(it => {
        const sp = (it.speaker === null || it.speaker === undefined) ? '<span style="color:#64748b">默认</span>' : _speakerLabel(it.speaker);
        const vol = (it.volume === null || it.volume === undefined) ? '<span style="color:#64748b">默认</span>' : it.volume;
        const ij = JSON.stringify(it).replace(/'/g, '&#39;');
        return '<tr><td>' + it.id + '</td><td>' + it.device_index + '</td>' +
          '<td><code style="color:#a5b4fc;">' + it.scene + '</code></td>' +
          '<td contenteditable="true" onblur="voiceInlineText(' + it.id + ', this.innerText)" style="cursor:text;" title="点击编辑 text，失焦自动 UPDATE">' + it.text + '</td>' +
          '<td>' + sp + '</td><td>' + vol + '</td>' +
          '<td><input type="checkbox" ' + (it.enabled ? 'checked' : '') + ' onchange="voiceUpdateItem(' + it.id + ', {enabled: this.checked})"></td>' +
          '<td>' + it.sort_order + '</td>' +
          '<td><button onclick=\'voiceEditItem(' + ij + ')\' style="padding:1px 5px;font-size:10px;">编辑</button> ' +
          '<button onclick="voiceDeleteItem(' + it.id + ')" style="padding:1px 5px;font-size:10px;color:#fca5a5;">删</button></td></tr>';
      }).join('');
    }
  }
}

// 缓存当前语音库（poll 时由 renderVoiceLibrary 更新，供循环播读取）
let _voiceLibCache = { items: [] };

// 循环播放一遍：取 enabled=true 的条目，按 sort_order 排序，逐条下发 cmd/voice
async function voicePlayLoop() {
  const btn = document.getElementById('voice_play_loop_btn');
  const prog = document.getElementById('voice_play_progress');
  const devSel = document.getElementById('voice_play_device');
  const devMode = devSel ? devSel.value : 'all';  // 'all' / '0' / '1'

  const allItems = (_voiceLibCache.items || []).filter(it => it.enabled !== false);
  // 按下拉选择过滤：all=不过滤；0/1=只播对应设备的条目
  let items = devMode === 'all'
    ? allItems
    : allItems.filter(it => (it.device_index ?? 0) === parseInt(devMode, 10));
  if (!items.length) {
    alert(`语音库 dev${devMode === 'all' ? '0/1' : devMode} 暂无 enabled 条目，请先「刷新（QUERY）」拉取`);
    return;
  }
  items.sort((a, b) => (a.sort_order ?? 0) - (b.sort_order ?? 0));

  // 预估算每条间隔并显示总时长，让用户清楚整轮要多久
  const _estMs = (t) => Math.max(3000, Math.min(15000, (t || '').length / 3.5 * 1000 + 2500));
  const total = items.length;
  const totalMs = items.reduce((s, it) => s + _estMs(it.text), 0);
  prog.style.display = 'inline';
  prog.textContent = `即将播放 ${total} 条，预计 ${(totalMs / 1000).toFixed(0)} 秒…`;

  btn.disabled = true;
  let okCount = 0;
  for (let i = 0; i < total; i++) {
    const it = items[i];
    prog.textContent = `播放中 ${i + 1}/${total}：${(it.text || '').slice(0, 14)}…`;

    const body = { text: it.text };
    if (it.speaker !== null && it.speaker !== undefined && it.speaker !== 0) body.speaker = it.speaker;
    if (it.volume !== null && it.volume !== undefined && it.volume !== 0) body.volume = it.volume;
    // 两路都播时用条目自带的 device_index；指定单路时强制覆盖为所选设备
    body.device_index = devMode === 'all' ? (it.device_index ?? 0) : parseInt(devMode, 10);
    try {
      const r = await fetch('/api/cmd/voice', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify(body),
      });
      const j = await r.json();
      if (j.error) {
        append('TX', 'cmd/voice', { text: it.text, error: j.error });
        prog.textContent = `第 ${i + 1} 条下发失败: ${j.error}`;
      } else {
        // 后端 send_voice 已 _log 该 TX，poll 会自动推上来，这里不重复 append
        okCount++;
      }
    } catch (e) {
      prog.textContent = `第 ${i + 1} 条异常: ${e}`;
    }
    // 按文本长度估算播报时长（公共广播约 3.5 字/秒），加 2.5s 缓冲；下限 3s、上限 15s
    const playMs = _estMs(it.text);
    if (i < total - 1) {
      prog.textContent = `播放中 ${i + 1}/${total}：${(it.text || '').slice(0, 14)}… (${(playMs / 1000).toFixed(1)}s)`;
      await new Promise(res => setTimeout(res, playMs));
    }
  }
  prog.textContent = `播放完成 ${okCount}/${total} 条 (dev${devMode === 'all' ? '0/1' : devMode})`;
  btn.disabled = false;
}

async function poll() {
  if (!_catalogLoaded) { _catalogLoaded = true; loadCatalog(); }
  try {
    const r = await fetch('/api/poll');
    const j = await r.json();
    document.getElementById('cart_id').textContent = j.cart_id;
    renderVoiceLibrary(j);
    if (j.connected) { cs.innerHTML='<span class="dot" style="background:#22c55e"></span>已连接'; cs.className='ok'; }
    else { cs.innerHTML='<span class="dot" style="background:#ef4444"></span>未连接'; cs.className='err'; }

    // 模拟告警开关状态（两个独立按钮，下发 cmd/device 到车端）
    const simStateText = document.getElementById('sim_state_text');
    const simOnBtn = document.getElementById('sim_on_btn');
    const simOffBtn = document.getElementById('sim_off_btn');
    if (j.sim_enabled) {
      if (simStateText) simStateText.innerHTML = '<span style="color:#ef4444;">开启中</span>';
      if (simOnBtn) simOnBtn.style.outline = '2px solid #ef4444';
      if (simOffBtn) simOffBtn.style.outline = 'none';
    } else {
      if (simStateText) simStateText.innerHTML = '<span style="color:#94a3b8;">已关闭</span>';
      if (simOffBtn) simOffBtn.style.outline = '2px solid #f59e0b';
      if (simOnBtn) simOnBtn.style.outline = 'none';
    }

    if (j.state_report) {
      ss.textContent = j.state_report.system_state || '--';
      const bat = j.state_report.battery || {};
      soc.textContent = (bat.soc ?? '--') + '%';
      // temperature 特殊值 -127=未知；health 特殊值 0xFF(255)=未知
      const tempEl = document.getElementById('batt_temp');
      const t = bat.temperature;
      tempEl.textContent = (t === undefined || t === null || t === -127) ? '--' : (Number(t).toFixed(1) + '°C');
      const vEl = document.getElementById('voltage');
      const v = bat.voltage;
      vEl.textContent = (v === undefined || v === null) ? '--' : (Number(v).toFixed(1) + ' V');
      const cEl = document.getElementById('current_a');
      const c = bat.current_a;
      cEl.textContent = (c === undefined || c === null) ? '--' : (Number(c).toFixed(2) + ' A');
      const hEl = document.getElementById('health');
      const h = bat.health;
      hEl.textContent = (h === undefined || h === null || h === 255) ? '--' : (h + '%');
      const srcEl = document.getElementById('batt_source');
      const src = bat.source;
      srcEl.textContent = (src === 0) ? 'BMS' : (src === 1) ? '估算' : (src ?? '--');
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
      `<td>${t.final_status}</td><td>${t.last_event||''}</td>` +
      `<td style="color:${t.error_summary?'#fca5a5':'#475569'};">${t.error_summary||'-'}</td></tr>`
    ).join('');

    document.getElementById('topic_prefix').textContent = j.topic_prefix || '(empty)';
    document.getElementById('ota_prefix').textContent = j.ota_prefix || '(empty)';
    const rs = j.remote_state || {};
    const re = document.getElementById('remote_state');
    re.textContent = rs.active ? `ACTIVE ${rs.session_id||''}` : (rs.last_cmd || '空闲');
    re.style.color = rs.active ? '#22c55e' : '#94a3b8';
    // 同步底盘运动控制面板的会话状态
    const sessState = document.getElementById('session_state');
    if (sessState) {
      sessState.textContent = rs.active ? `已建立 (${rs.session_id||''})` : '未建立';
      sessState.style.color = rs.active ? '#22c55e' : '#94a3b8';
    }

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
    // 底盘固件下拉：每次都刷新选项（避免"数量相等不重建"导致列表不更新）
    const fwSel = document.getElementById('chassis_fw_select');
    const fwList = j.chassis_firmwares || [];
    const prevFw = chassisFwList.length ? fwSel.value : '';
    chassisFwList = fwList;
    if (fwList.length) {
      fwSel.innerHTML = '';
      for (const f of fwList) {
        const opt = document.createElement('option');
        opt.value = f.filename;
        opt.textContent = `v${f.version}  (${f.size_mb} MB)`;
        opt.title = `${f.filename}\nsha256: ${f.sha256}`;
        fwSel.appendChild(opt);
      }
      // 保持用户已选；否则默认最新（列表末尾）
      fwSel.value = prevFw && fwList.some(x => x.filename === prevFw)
        ? prevFw
        : fwList[fwList.length - 1].filename;
      onChassisFwChange();
    } else {
      fwSel.innerHTML = '<option value="">⚠ 未发现底盘固件 (.bin/.hex)</option>';
      document.getElementById('chassis_fw_meta').textContent = '请把 .bin 放入 ota-packages/ 目录';
    }
    const otaCard = document.getElementById('ota_progress_card');
    const os = j.ota_status;
    if (os) {
      const stage = os.stage || '?';
      const prog = os.progress != null ? os.progress + '%' : '';
      const result = os.result ? ` → <span class="${os.result==='success'?'ok':'err'}">${os.result}</span>` : '';
      const ver = os.target_version ? `v${os.target_version}` : '';
      const task = os.ota_task_id || '';
      const mod = os.target_module || '?';
      const modColor = mod === 'CHASSIS' ? '#f59e0b' : '#38bdf8';
      const modLabel = mod === 'CHASSIS' ? '🛠️ 底盘' : '📲 应用';
      otaCard.innerHTML =
        `<b>任务</b> ${task} &nbsp; <b>模块</b> <span style="color:${modColor}">${modLabel}</span> ` +
        `&nbsp; <b>目标</b> ${ver}<br><b>阶段</b> <span style="color:${modColor}">${stage}</span> ${prog}${result}`;
    } else {
      otaCard.innerHTML = `暂无 OTA 任务<span style="color:#64748b;">（点击左侧「应用层 OTA」或「底盘 OTA」下发真实包）</span>`;
    }

    // RFID 盘点记录：最新详情（表格化，完整展示所有 EPC，diff 置顶优先查看）
    const rfidLatest = j.last_rfid_inventory;
    const rfidCard = document.getElementById('rfid_latest_card');
    // 轮询每秒 innerHTML 全量覆盖会破坏 <details open> 状态 → 先保存再恢复
    const prevOpenDetails = Array.from(rfidCard.querySelectorAll('details[open]'))
      .map(d => d.getAttribute('data-key') || d.querySelector('summary')?.textContent?.trim().slice(0, 16) || '');
    if (rfidLatest) {
      const baselines = rfidLatest.baseline_tags || [];
      const currents = rfidLatest.current_tags || [];
      const diffs = rfidLatest.diff_tags || [];
      const takenList = diffs.filter(d => d.status === 'TAKEN');
      const addedList = diffs.filter(d => d.status === 'ADDED');
      const vres = rfidLatest.verification_result || '?';
      const vresStyle = vres === 'MATCH' ? 'color:#22c55e'
        : vres === 'PARTIAL_MATCH' ? 'color:#f59e0b'
        : vres === 'MISMATCH' ? 'color:#ef4444' : 'color:#94a3b8';
      const vresLabel = vres === 'MATCH' ? '✅ 完全匹配'
        : vres === 'PARTIAL_MATCH' ? '⚠️ 部分匹配'
        : vres === 'MISMATCH' ? '❌ 不匹配' : vres;
      const ts = rfidLatest.timestamp ? new Date(rfidLatest.timestamp).toLocaleString() : '';

      // 单行 EPC 行
      const epcRow = (epc, idx, bg, fg) =>
        `<tr style="background:${bg};"><td style="color:#475569;padding:1px 6px;text-align:right;width:32px;">${idx}</td>` +
        `<td style="font-family:monospace;color:${fg};padding:1px 8px;letter-spacing:0.5px;">${epc}</td></tr>`;

      // 生成一个小表格块
      const epcTable = (items, headerColor, emptyHint) => {
        if (!items.length) return `<span style="color:#475569;">${emptyHint||'（空）'}</span>`;
        return `<table style="font-size:11px;border-collapse:collapse;width:100%;">` +
          items.map((e, i) => epcRow(e, i + 1, 'transparent', headerColor)).join('') +
          `</table>`;
      };
      const diffTable = (arr, status, emptyHint) => {
        if (!arr.length) return `<span style="color:#475569;">${emptyHint||'无'}</span>`;
        const bg = status === 'TAKEN' ? '#052e16' : '#450a0a';
        const fg = status === 'TAKEN' ? '#86efac' : '#fca5a5';
        return `<table style="font-size:11px;border-collapse:collapse;width:100%;">` +
          arr.map((d, i) =>
            `<tr style="background:${bg};border-bottom:1px solid #1e293b;">` +
            `<td style="color:#475569;padding:1px 6px;text-align:right;width:32px;">${i+1}</td>` +
            `<td style="font-family:monospace;color:${fg};padding:1px 8px;letter-spacing:0.5px;">${d.rfid_code}</td></tr>`
          ).join('') + `</table>`;
      };

      rfidCard.innerHTML = `
        <!-- 顶部元信息 -->
        <div style="margin-bottom:6px;padding-bottom:6px;border-bottom:1px dashed #334155;">
          <b style="color:#38bdf8;font-size:13px;">🏷 最新盘点</b>
          <span style="color:#64748b;">${ts}</span>
          <span style="margin-left:10px;"></span>cabinet=<code style="color:#a5b4fc;">${rfidLatest.cabinet_id||'?'}</code>
          <span style="margin-left:6px;"></span>txn=<code style="color:#22d3ee;">${rfidLatest.transaction_id||'?'}</code>
          <span style="margin-left:6px;"></span>task=<code style="color:#cbd5e1;">${rfidLatest.task_id||'?'}</code>
          <span style="margin-left:6px;"></span>action=<code style="color:#cbd5e1;">${rfidLatest.action_id||'?'}</code>
          <span style="margin-left:10px;"></span>verification=<b style="${vresStyle}">${vresLabel}</b>
        </div>

        <!-- 差异对比（最优先） -->
        <details open data-key="diff" style="margin-bottom:8px;">
          <summary style="cursor:pointer;color:#f87171;font-weight:bold;">
            🔍 差异 diff_tags （共 ${diffs.length} 条 · TAKEN=${takenList.length} · ADDED=${addedList.length}）
          </summary>
          <div style="display:grid;grid-template-columns:1fr 1fr;gap:10px;margin-top:6px;">
            <div>
              <div style="color:#86efac;margin-bottom:3px;font-weight:bold;">🟢 TAKEN（取走 ${takenList.length}）</div>
              ${diffTable(takenList, 'TAKEN', '无取走')}
            </div>
            <div>
              <div style="color:#fca5a5;margin-bottom:3px;font-weight:bold;">🔴 ADDED（非授权 ${addedList.length}）</div>
              ${diffTable(addedList, 'ADDED', '无异常')}
            </div>
          </div>
        </details>

        <!-- 完整标签库（可折叠） -->
        <details data-key="baseline" style="margin-bottom:6px;">
          <summary style="cursor:pointer;color:#60a5fa;">📋 baseline_tags（开门前 ${baselines.length} 张，点击展开）</summary>
          <div style="margin-top:4px;max-height:280px;overflow-y:auto;">
            ${epcTable(baselines, '#cbd5e1', 'baseline 为空')}
          </div>
        </details>
        <details data-key="current" style="margin-bottom:6px;">
          <summary style="cursor:pointer;color:#93c5fd;">📋 current_tags（关门后 ${currents.length} 张，点击展开）</summary>
          <div style="margin-top:4px;max-height:280px;overflow-y:auto;">
            ${epcTable(currents, '#93c5fd', 'current 为空')}
          </div>
        </details>
      `;
      // 恢复用户手动展开的 details 状态（避免每秒轮询 innerHTML 覆盖导致自动收起）
      rfidCard.querySelectorAll('details').forEach(d => {
        const key = d.getAttribute('data-key') || '';
        if (prevOpenDetails.includes(key)) d.setAttribute('open', '');
      });
    } else {
      rfidCard.innerHTML = '暂无盘点记录（等车端关门后上报 rfid/inventory）';
    }

    const rfidHist = j.rfid_history || [];
    document.getElementById('rfid_hist_count').textContent = rfidHist.length;
    const rfidHistBody = document.getElementById('rfid_hist_body');
    if (rfidHist.length) {
      rfidHistBody.innerHTML = rfidHist.slice().reverse().map(r => {
        const diffs = r.diff_tags || [];
        const taken = diffs.filter(d => d.status === 'TAKEN').length;
        const added = diffs.filter(d => d.status === 'ADDED').length;
        const vres = r.verification_result || '?';
        const vresStyle = vres === 'MATCH' ? 'color:#22c55e'
          : vres === 'PARTIAL_MATCH' ? 'color:#f59e0b'
          : vres === 'MISMATCH' ? 'color:#ef4444' : 'color:#94a3b8';
        const vresLabel = vres === 'MATCH' ? '✅'
          : vres === 'PARTIAL_MATCH' ? '⚠️'
          : vres === 'MISMATCH' ? '❌' : vres;
        const ts = r.timestamp ? new Date(r.timestamp).toLocaleTimeString() : '';
        return `<tr>
          <td style="color:#94a3b8;">${ts}</td>
          <td><code style="color:#a5b4fc;">${r.cabinet_id||'?'}</code></td>
          <td>${r.task_id||'?'}/${r.action_id||'?'}</td>
          <td><code style="color:#22d3ee;">${r.transaction_id||'?'}</code></td>
          <td>${(r.baseline_tags||[]).length}</td>
          <td>${(r.current_tags||[]).length}</td>
          <td style="color:#86efac;">${taken}</td>
          <td style="color:${added>0?'#fca5a5':'#64748b'};">${added}</td>
          <td style="${vresStyle}">${vresLabel}</td>
        </tr>`;
      }).join('');
    } else {
      rfidHistBody.innerHTML = '<tr><td colspan="9" style="color:#475569;">暂无历史</td></tr>';
    }

    // 告警：渲染活跃/历史（仅展示 RK 通过 MQTT 上报的告警，无手动注入入口）
    const active = j.active_alarms || [];
    document.getElementById('active_alarm_count').textContent = active.length;
    const aList = document.getElementById('active_alarms_list');
    if (active.length) {
      aList.innerHTML = active.map(a => {
        const t = a.timestamp ? new Date(a.timestamp).toLocaleTimeString() : '';
        const lv = a.level_value != null ? a.level_value : -1;
        // 按严重度着色：INFO(0)绿 / WARNING(1)黄 / CRITICAL(2)红
        const dot = lv === 0 ? '🟢' : (lv === 1 ? '🟡' : (lv === 2 ? '🔴' : '⚪'));
        const lvlCls = lv === 0 ? 'ok' : (lv === 1 ? 'warn' : 'err');
        const semColor = lv === 0 ? '#86efac' : (lv === 1 ? '#fcd34d' : (lv === 2 ? '#fca5a5' : '#e2e8f0'));
        const catTag = a.simulated
          ? '<span style="background:#475569;color:#e2e8f0;padding:1px 6px;border-radius:10px;font-size:11px;">模拟</span>'
          : (a.category ? `<span style="background:#334155;color:#cbd5e1;padding:1px 6px;border-radius:10px;font-size:11px;">${a.category}</span>` : '');
        return `<div>${dot} <b>${a.code}</b> ${catTag} <span style="color:${semColor}">${a.semantic||''}</span> <span class="${lvlCls}">[${a.level||''}]</span> <span style="color:#64748b;">${t}</span></div>`;
      }).join('');
    } else {
      aList.innerHTML = '<span style="color:#64748b;">暂无活跃告警</span>';
    }
    const hist = j.alarm_history || [];
    const hList = document.getElementById('alarm_history_list');
    if (hist.length) {
      hList.innerHTML = hist.slice().reverse().map(a => {
        const t = a.timestamp ? new Date(a.timestamp).toLocaleTimeString() : '';
        let tag, semColor = '';
        if (a.source === 'order') {
          tag = '<span style="background:#f59e0b;color:#1f2937;padding:1px 6px;border-radius:10px;font-size:11px;">订单</span>';
          semColor = a.level_value >= 2 ? '#fca5a5' : (a.level_value >= 1 ? '#fcd34d' : '#94a3b8');
        } else {
          const cleared = a.status === 1 || (a.status_name && String(a.status_name).toUpperCase().includes('CLEAR'));
          const lv = a.level_value != null ? a.level_value : -1;
          if (cleared) {
            tag = '<span class="ok">CLEARED</span>';
            semColor = '#86efac';
          } else {
            tag = lv === 0 ? '<span class="ok">ACTIVE</span>' : (lv === 1 ? '<span class="warn">ACTIVE</span>' : '<span class="err">ACTIVE</span>');
            semColor = lv === 0 ? '#86efac' : (lv === 1 ? '#fcd34d' : (lv === 2 ? '#fca5a5' : semColor));
          }
        }
        const catTag = (a.source !== 'order' && a.simulated)
          ? '<span style="background:#475569;color:#e2e8f0;padding:1px 6px;border-radius:10px;font-size:11px;">模拟</span>'
          : ((a.source !== 'order' && a.category) ? `<span style="background:#334155;color:#cbd5e1;padding:1px 6px;border-radius:10px;font-size:11px;">${a.category}</span>` : '');
        return `<div>${tag} <b>${a.code}</b> ${catTag} <span style="${semColor?('color:'+semColor):''}">${a.semantic||''}</span> <span style="color:#64748b;">${t}</span></div>`;
      }).join('');
    } else {
      hList.innerHTML = '<span style="color:#64748b;">暂无告警记录</span>';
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

    @app.get("/api/catalog")
    def catalog_list():
        from . import catalog
        return jsonify(catalog.list_catalog())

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
            "chassis_firmwares": sim.list_chassis_firmwares(),
            "ota_status": sim.get_ota_status(),
            "ota_base_url": sim.get_ota_base_url(),
            "active_alarms": sim.get_active_alarms(),
            "alarm_history": sim.get_alarm_history(limit=50),
            "sim_enabled": sim.get_sim_enabled(),
            "voice_library": sim.get_voice_library(),
            "last_voice_config_ack": sim.get_last_voice_config_ack(),
            "last_rfid_inventory": sim.get_last_rfid_inventory(),
            "rfid_history": sim.get_rfid_history(limit=50),
            "new_messages": msgs,
        })

    @app.post("/api/cmd/<name>")
    def cmd(name):
        if name == "order":
            data = request.get_json(silent=True) or {}
            selected = data.get("items") or []
            try:
                order = sim.place_selected_order(selected)
            except ValueError as e:
                return jsonify({"error": str(e)}), 400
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

        # --- 底盘运动控制（新增）---

        if name == "remote-start":
            p = sim.enter_remote()
            return jsonify({"topic": "cmd/device", "payload": p})

        if name == "remote-exit":
            try:
                p = sim.exit_remote()
                return jsonify({"topic": "cmd/device", "payload": p})
            except RuntimeError as e:
                return jsonify({"error": str(e)}), 400

        if name == "estop":
            p = sim.estop()
            return jsonify({"topic": "cmd/device", "payload": p})

        if name == "parking-on":
            p = sim.set_parking(True)
            return jsonify({"topic": "cmd/device", "payload": p})

        if name == "parking-off":
            p = sim.set_parking(False)
            return jsonify({"topic": "cmd/device", "payload": p})

        if name == "drive-step":
            data = request.get_json(silent=True) or {}
            direction = data.get("direction", "STOP")
            try:
                p = sim.drive_direction(direction)
                return jsonify({"topic": "cmd/motion", "payload": p})
            except RuntimeError as e:
                return jsonify({"error": str(e)}), 400

        if name == "open-door":
            data = request.get_json(silent=True) or {}
            door = data.get("door", "A")
            try:
                p = sim.open_door(door)
                return jsonify({"topic": "cmd/device", "payload": p})
            except (ValueError, RuntimeError) as e:
                return jsonify({"error": str(e)}), 400

        if name == "set-temp":
            p = sim.set_temperature("DRINK_FRIDGE", "FRIDGE-01", 4.5)
            return jsonify({"topic": "cmd/device", "payload": p})

        if name == "force-unlock":
            p = sim.force_unlock("MERCHANDISE_CABINET", "MERCH-01")
            return jsonify({"topic": "cmd/device", "payload": p})

        if name == "stop":
            p = sim.stop_device("COFFEE_MACHINE", "COFFEE-01")
            return jsonify({"topic": "cmd/device", "payload": p})

        if name == "sim-toggle":
            enabled = sim.sim_toggle()
            return jsonify({"sim_enabled": enabled, "topic": "cmd/device"})

        if name == "sim-on":
            sim.set_sim_alarm(True)
            return jsonify({"sim_enabled": True, "topic": "cmd/device"})

        if name == "sim-off":
            sim.set_sim_alarm(False)
            return jsonify({"sim_enabled": False, "topic": "cmd/device"})

        if name == "voice":
            data = request.get_json(silent=True) or {}
            text = data.get("text")
            volume = data.get("volume")
            priority = data.get("priority")
            speaker = data.get("speaker")
            device_index = data.get("device_index")
            try:
                p = sim.send_voice(
                    text, volume=volume, priority=priority,
                    speaker=speaker, device_index=device_index,
                )
            except ValueError as e:
                return jsonify({"error": str(e)}), 400
            return jsonify({"topic": "cmd/voice", "payload": p})

        if name == "voice_config":
            data = request.get_json(silent=True) or {}
            action = data.get("action")
            item = data.get("item")
            device = data.get("device")
            items = data.get("items")
            device_index = data.get("device_index")
            try:
                p = sim.send_voice_config(
                    action, item=item, device=device,
                    items=items, device_index=device_index,
                )
            except ValueError as e:
                return jsonify({"error": str(e)}), 400
            return jsonify({"topic": "cmd/voice_config", "payload": p})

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
            filename = request.args.get("filename", "").strip()
            if not filename:
                return jsonify({"error": "缺少 filename 参数（请先在下拉框选择底盘固件）"}), 400
            target_model = request.args.get("model", "STM32G474").strip() or "STM32G474"
            target_version = request.args.get("version", "").strip() or None
            try:
                p = sim.trigger_chassis_ota_from_firmware(
                    filename=filename,
                    target_model=target_model,
                    target_version=target_version,
                )
            except FileNotFoundError as e:
                return jsonify({"error": str(e)}), 404
            except Exception as e:
                return jsonify({"error": str(e)}), 500
            return jsonify({"topic": "ota/chassis/version", "payload": p})

        return jsonify({"error": "unknown cmd"}), 404

    logger.info(f"\n🌐 Web UI 已启动: http://localhost:{port}  (Ctrl+C 退出)\n")
    app.run(host="0.0.0.0", port=port, debug=False, use_reloader=False)
