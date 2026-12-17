"""商品目录：集中定义可下单商品（按品类分组）.

所有与商品绑定的字段（sku / target / module_id / cabinet_id /
action_type / params）都来自同一条目，切换商品时只改这一个入口，
杜绝跨商品字段串配（避免“规格 ID 与商品不匹配”类问题）。
"""
from __future__ import annotations

import uuid

# ---------------------------------------------------------------------------
# 品类目录
#   key  ->  {name, target, module_id?/cabinet_id?, action_type, skus: [...]}
#   每个 sku: {sku, name, params}  —— params 结构与 target/action_type 对齐
# ---------------------------------------------------------------------------
PRODUCT_CATALOG: dict[str, dict] = {
    "coffee": {
        "name": "咖啡",
        "target": "COFFEE_MACHINE",
        "module_id": "COFFEE-01",
        "action_type": "MAKE",
        "skus": [
            {"sku": "COFFEE_LATTE_L_HOT", "name": "拿铁（大/热）",
             "params": {"recipe_version": "v2.1", "pickup_code": "0088",
                        "qty": 1, "sugar": 0, "ice": "NO_ICE",
                        "cup_ml": 300, "temperature_mode": "HOT"}},
            {"sku": "COFFEE_AMERICANO_M_ICE", "name": "美式（中/冰）",
             "params": {"recipe_version": "v2.1", "pickup_code": "0088",
                        "qty": 1, "sugar": 0, "ice": "ICE",
                        "cup_ml": 250, "temperature_mode": "ICE"}},
            {"sku": "COFFEE_CAPPUCCINO_S_HOT", "name": "卡布奇诺（小/热）",
             "params": {"recipe_version": "v2.1", "pickup_code": "0088",
                        "qty": 1, "sugar": 1, "ice": "NO_ICE",
                        "cup_ml": 200, "temperature_mode": "HOT"}},
        ],
    },
    "drink": {
        "name": "饮料",
        "target": "DRINK_FRIDGE",
        "cabinet_id": "FRIDGE-01",
        "action_type": "UNLOCK",
        "skus": [
            {"sku": "DRINK_COLA_330ML", "name": "可乐 330ml",
             "params": {"duration_sec": 30, "qty": 1}},
            {"sku": "DRINK_SPRITE_330ML", "name": "雪碧 330ml",
             "params": {"duration_sec": 30, "qty": 1}},
            {"sku": "DRINK_WATER_550ML", "name": "矿泉水 550ml",
             "params": {"duration_sec": 20, "qty": 1}},
        ],
    },
    "icecream": {
        "name": "冰激凌",
        "target": "ICE_CREAM_CABINET",
        "cabinet_id": "ICE-01",
        "action_type": "UNLOCK",
        "skus": [
            {"sku": "ICE_CREAM_VANILLA", "name": "香草冰激凌",
             "params": {"duration_sec": 25, "qty": 1}},
            {"sku": "ICE_CREAM_CHOCOLATE", "name": "巧克力冰激凌",
             "params": {"duration_sec": 25, "qty": 1}},
        ],
    },
    "merch": {
        "name": "文创",
        "target": "MERCHANDISE_CABINET",
        "cabinet_id": "MERCH-01",
        "action_type": "UNLOCK",
        "skus": [
            {"sku": "MERCH_CUP_01", "name": "文创杯子",
             "params": {"duration_sec": 60, "qty": 1,
                        "authorized_rfid_list": ["RFID_M_001"]}},
            {"sku": "MERCH_BAG_01", "name": "文创帆布袋",
             "params": {"duration_sec": 60, "qty": 1,
                        "authorized_rfid_list": ["RFID_M_001"]}},
            {"sku": "MERCH_BADGE_01", "name": "文创徽章",
             "params": {"duration_sec": 45, "qty": 1,
                        "authorized_rfid_list": ["RFID_M_001"]}},
        ],
    },
}


def list_catalog() -> list[dict]:
    """返回前端展示用的目录：按品类分组，含 sku 列表（仅展示字段）."""
    out: list[dict] = []
    for key, cat in PRODUCT_CATALOG.items():
        out.append({
            "key": key,
            "name": cat["name"],
            "skus": [{"sku": s["sku"], "name": s["name"]} for s in cat["skus"]],
        })
    return out


def build_actions(selected: list[dict]) -> list[dict]:
    """根据选中的商品生成订单动作列表.

    selected: [{"category": "coffee", "sku": "COFFEE_LATTE_L_HOT"}, ...]
    每个 action 带递增 action_id / order_item_id，所有字段来自同一条目；
    柜体类（UNLOCK）自动生成唯一 transaction_id。
    """
    actions: list[dict] = []
    for i, item in enumerate(selected, start=1):
        cat_key = item.get("category")
        sku = item.get("sku")
        cat = PRODUCT_CATALOG.get(cat_key)
        if not cat:
            continue
        sku_entry = next((s for s in cat["skus"] if s["sku"] == sku), None)
        if not sku_entry:
            continue
        action = {
            "action_id": f"ACT-{i:03d}",
            "order_item_id": f"ITEM-{i:03d}",
            "sku": sku,
            "target": cat["target"],
            "action_type": cat["action_type"],
            "params": dict(sku_entry["params"]),
        }
        if cat["action_type"] == "UNLOCK":
            action["params"]["transaction_id"] = f"TXN-{uuid.uuid4().hex[:8]}"
        if "module_id" in cat:
            action["module_id"] = cat["module_id"]
        if "cabinet_id" in cat:
            action["cabinet_id"] = cat["cabinet_id"]
        actions.append(action)
    return actions
