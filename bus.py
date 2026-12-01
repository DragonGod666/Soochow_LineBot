import os
import time
import math
import logging
import requests
from datetime import datetime
from linebot.v3.messaging import (
    QuickReply, QuickReplyItem, MessageAction, LocationAction
)

logger = logging.getLogger("scu-bus")

TOKEN_URL = "https://tdx.transportdata.tw/auth/realms/TDXConnect/protocol/openid-connect/token"
ETA_BASE_URL = "https://tdx.transportdata.tw/api/basic/v2/Bus/EstimatedTimeOfArrival/City"

_TOKEN_CACHE = {"token": None, "expires_at": 0.0}
_ETA_CACHE = {}  # key -> (expires_at, data)
_LAST_REQ_TIME = 0.0

CAMPUS_STOPS = {
    "外雙溪": [
        {"name": "東吳大學", "lat": 25.094566, "lon": 121.545748},
        {"name": "東吳大學(錢穆故居)", "lat": 25.097411, "lon": 121.541307},
        {"name": "外雙溪(故宮)", "lat": 25.096654, "lon": 121.547283},
        {"name": "外雙溪(至善)", "lat": 25.098297, "lon": 121.547109},
    ],
    "城中": [
        {"name": "東吳大學城中校區", "lat": 25.036510, "lon": 121.509720},
        {"name": "捷運小南門站", "lat": 25.035520, "lon": 121.510890},
        {"name": "博愛路", "lat": 25.038150, "lon": 121.511420},
    ],
}


def bus_quick_reply() -> QuickReply:
    return QuickReply(items=[
        QuickReplyItem(action=MessageAction(label="🚌 外雙溪公車", text="外雙溪")),
        QuickReplyItem(action=MessageAction(label="🚌 城中公車", text="城中")),
        QuickReplyItem(action=MessageAction(label="🚏 挑選單一站牌", text="站牌")),
        QuickReplyItem(action=LocationAction(label="📍 傳送位置找站牌")),
    ])


def stop_select_quick_reply() -> QuickReply:
    stops = [
        "東吳大學",
        "東吳大學(錢穆故居)",
        "外雙溪(故宮)",
        "外雙溪(至善)",
        "東吳大學城中校區",
    ]
    return QuickReply(items=[
        QuickReplyItem(action=MessageAction(label=f"🚏 {s}", text=f"查:{s}"))
        for s in stops
    ])


def _get_access_token() -> str:
    now = time.time()
    if _TOKEN_CACHE["token"] and now < _TOKEN_CACHE["expires_at"]:
        return _TOKEN_CACHE["token"]

    client_id = (os.environ.get("TDX_CLIENT_ID") or "").strip()
    client_secret = (os.environ.get("TDX_CLIENT_SECRET") or "").strip()
    if not client_id or not client_secret:
        raise RuntimeError("尚未設定 TDX_CLIENT_ID 或 TDX_CLIENT_SECRET 環境變數")

    resp = requests.post(
        TOKEN_URL,
        headers={"Content-Type": "application/x-www-form-urlencoded"},
        data={
            "grant_type": "client_credentials",
            "client_id": client_id,
            "client_secret": client_secret,
        },
        timeout=10,
    )
    resp.raise_for_status()
    payload = resp.json()
    token = payload["access_token"]
    _TOKEN_CACHE["token"] = token
    _TOKEN_CACHE["expires_at"] = now + int(payload.get("expires_in", 86400)) - 120
    return token


def _throttled_get(url: str, params: dict, headers: dict):
    """確保每次請求間隔至少 1.1 秒，避免觸發 TDX 429 限流"""
    global _LAST_REQ_TIME
    for attempt in range(2):
        elapsed = time.time() - _LAST_REQ_TIME
        if elapsed < 1.1:
            time.sleep(1.1 - elapsed)
        _LAST_REQ_TIME = time.time()
        resp = requests.get(url, params=params, headers=headers, timeout=10)
        if resp.status_code == 429 and attempt == 0:
            time.sleep(1.8)
            continue
        resp.raise_for_status()
        return resp.json()
    return []


def _fetch_stops_eta(stop_names: list[str]) -> dict[str, list[dict]]:
    """一次批量查詢多個站名在雙北的即時到站資料，並快取 25 秒"""
    cache_key = "|".join(sorted(stop_names))
    now = time.time()
    if cache_key in _ETA_CACHE and now < _ETA_CACHE[cache_key][0]:
        return _ETA_CACHE[cache_key][1]

    token = _get_access_token()
    headers = {"Authorization": f"Bearer {token}", "Accept": "application/json"}
    odata_filter = " or ".join(f"StopName/Zh_tw eq '{name}'" for name in stop_names)
    params = {"$filter": odata_filter, "$format": "JSON"}

    grouped: dict[str, list[dict]] = {name: [] for name in stop_names}
    for city in ("Taipei", "NewTaipei"):
        try:
            records = _throttled_get(f"{ETA_BASE_URL}/{city}", params, headers)
            for item in records:
                s_name = (item.get("StopName") or {}).get("Zh_tw", "")
                if s_name in grouped:
                    grouped[s_name].append(item)
        except Exception as e:
            logger.warning(f"TDX ETA query failed ({city}): {e}")

    _ETA_CACHE[cache_key] = (now + 25, grouped)
    return grouped


def _format_eta_status(item: dict) -> tuple[int, str]:
    """回傳 (排序權重, 顯示文字)"""
    est = item.get("EstimateTime")
    status = item.get("StopStatus", 0)

    if est is not None:
        mins = int(est) // 60
        text = "進站中" if mins <= 0 else f"約 {mins} 分"
        return (mins, text)

    next_bus = item.get("NextBusTime")
    if next_bus:
        try:
            dt = datetime.fromisoformat(next_bus)
            return (1000 + dt.hour * 60 + dt.minute, f"{dt.strftime('%H:%M')} 發車")
        except ValueError:
            pass

    status_map = {1: "尚未發車", 2: "交管不停靠", 3: "末班車已過", 4: "今日未營運"}
    return (9999, status_map.get(status, "暫無班次"))


def _format_stops_report(title: str, stop_names: list[str]) -> str:
    try:
        grouped = _fetch_stops_eta(stop_names)
    except Exception as e:
        return f"⚠️ 公車資料查詢異常：{e}"

    lines = [title]
    for s_name in stop_names:
        if s_name == "東吳大學":
            lines.append("\n📍 東吳大學（校內站）")
        else:
            lines.append(f"\n📍 {s_name}")

        records = grouped.get(s_name) or []
        if not records:
            lines.append("  （目前無即時班次資料）")
            continue

        # 同一路線與方向去重，保留最快一班
        best_by_route: dict[tuple[str, int], tuple[int, str]] = {}
        for r in records:
            route = (r.get("RouteName") or {}).get("Zh_tw", "未知路線")
            direction = r.get("Direction", 0)
            rank, status_text = _format_eta_status(r)
            key = (route, direction)
            if key not in best_by_route or rank < best_by_route[key][0]:
                best_by_route[key] = (rank, status_text)

        sorted_routes = sorted(best_by_route.items(), key=lambda x: (x[1][0], x[0][0]))
        for (route, direction), (_, status_text) in sorted_routes[:10]:
            dir_label = "去程" if direction == 0 else "返程"
            lines.append(f"  • {route}（{dir_label}）：{status_text}")

    lines.append("\n資料來源：交通部 TDX")
    return "\n".join(lines)[:4900]


def get_bus_reply(user_msg: str) -> tuple[str, QuickReply]:
    text = user_msg.strip()
    if text.startswith("查:"):
        stop_name = text[2:].strip()
        return _format_stops_report(f"🚏 {stop_name} 即時到站", [stop_name]), bus_quick_reply()

    if "站牌" in text:
        return "請點選下方想查詢的單一站牌：", stop_select_quick_reply()

    if "城中" in text:
        names = [s["name"] for s in CAMPUS_STOPS["城中"]]
        return _format_stops_report("🚌 城中校區 即時到站", names), bus_quick_reply()

    # 預設（包含「外雙溪」、「公車」、「交通」）
    names = [s["name"] for s in CAMPUS_STOPS["外雙溪"]]
    return _format_stops_report("🚌 外雙溪校區 即時到站", names), bus_quick_reply()


def _haversine_meters(lat1: float, lon1: float, lat2: float, lon2: float) -> int:
    r = 6371000.0
    p1, p2 = math.radians(lat1), math.radians(lat2)
    dp = math.radians(lat2 - lat1)
    dl = math.radians(lon2 - lon1)
    a = math.sin(dp / 2) ** 2 + math.cos(p1) * math.cos(p2) * math.sin(dl / 2) ** 2
    return int(2 * r * math.atan2(math.sqrt(a), math.sqrt(1 - a)))


def get_bus_location_reply(lat: float, lon: float) -> tuple[str, QuickReply]:
    all_stops = CAMPUS_STOPS["外雙溪"] + CAMPUS_STOPS["城中"]
    nearest = min(all_stops, key=lambda s: _haversine_meters(lat, lon, s["lat"], s["lon"]))
    dist = _haversine_meters(lat, lon, nearest["lat"], nearest["lon"])
    header = f"📍 最近站牌：{nearest['name']}（距離約 {dist} 公尺）"
    return _format_stops_report(header, [nearest["name"]]), bus_quick_reply()