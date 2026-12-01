import os
import math
import time
import logging
from typing import Optional

import requests
from linebot.v3.messaging import (
    QuickReply, QuickReplyItem, MessageAction, LocationAction,
)

try:
    from dotenv import load_dotenv
    load_dotenv()
except ImportError:
    pass

logging.basicConfig(level=logging.INFO)
log = logging.getLogger("scu-bus")

# ---------------------------------------------------------------- 設定
TDX_CLIENT_ID = os.environ.get("TDX_CLIENT_ID", "")
TDX_CLIENT_SECRET = os.environ.get("TDX_CLIENT_SECRET", "")

TDX_AUTH_URL = ("https://tdx.transportdata.tw/auth/realms/TDXConnect"
                "/protocol/openid-connect/token")
TDX_BASE = "https://tdx.transportdata.tw/api/basic/v2/Bus"

CAMPUSES = {
    "外雙溪": {
        "label": "外雙溪校區",
        "cities": ["Taipei", "NewTaipei"],
        "keywords": ["東吳大學", "外雙溪"],
        "exclude": ["城中"],
    },
    "城中": {
        "label": "城中校區",
        "cities": ["Taipei", "NewTaipei"],
        "keywords": ["東吳大學城中校區"],
        "exclude": [],
    },
}

STOP_STATUS = {1: "尚未發車", 2: "交管不停靠", 3: "末班車已過", 4: "今日未營運"}


# ---------------------------------------------------------------- TDX client
class TDX:
    def __init__(self, client_id: str, client_secret: str):
        self.client_id, self.client_secret = client_id, client_secret
        self._token: Optional[str] = None
        self._exp = 0.0

    def _get_token(self) -> str:
        if not self.client_id or not self.client_secret:
            raise RuntimeError("尚未在環境變數設定 TDX_CLIENT_ID 與 TDX_CLIENT_SECRET")
        if self._token and time.time() < self._exp - 60:
            return self._token
        r = requests.post(
            TDX_AUTH_URL,
            data={
                "grant_type": "client_credentials",
                "client_id": self.client_id,
                "client_secret": self.client_secret,
            },
            timeout=10,
        )
        r.raise_for_status()
        j = r.json()
        self._token = j["access_token"]
        self._exp = time.time() + int(j.get("expires_in", 86400))
        return self._token

    def get(self, path: str, params: Optional[dict] = None):
        params = {"$format": "JSON", **(params or {})}
        headers = {"authorization": f"Bearer {self._get_token()}",
                   "Accept-Encoding": "gzip"}
        r = requests.get(f"{TDX_BASE}/{path}", params=params,
                         headers=headers, timeout=10)
        if r.status_code == 401:
            self._token = None
            headers["authorization"] = f"Bearer {self._get_token()}"
            r = requests.get(f"{TDX_BASE}/{path}", params=params,
                             headers=headers, timeout=10)
        r.raise_for_status()
        return r.json()


tdx = TDX(TDX_CLIENT_ID, TDX_CLIENT_SECRET)

# ---------------------------------------------------------------- 簡易快取
_cache: dict = {}


def cached(key, ttl, fn):
    hit = _cache.get(key)
    if hit and time.time() - hit[0] < ttl:
        return hit[1]
    val = fn()
    _cache[key] = (time.time(), val)
    return val


# ---------------------------------------------------------------- 站牌 / 路線
def find_stations(campus_key: str) -> list[dict]:
    cfg = CAMPUSES[campus_key]

    def _fetch():
        found = {}
        for city in cfg["cities"]:
            for kw in cfg["keywords"]:
                try:
                    data = tdx.get(
                        f"Station/City/{city}",
                        {"$filter": f"contains(StationName/Zh_tw,'{kw}')"},
                    )
                except requests.RequestException as e:
                    log.warning("Station query failed %s %s: %s", city, kw, e)
                    continue
                for s in data:
                    name = s["StationName"]["Zh_tw"]
                    if any(x in name for x in cfg["exclude"]):
                        continue
                    pos = s.get("StationPosition") or {}
                    found[(city, s["StationID"])] = {
                        "city": city,
                        "id": s["StationID"],
                        "name": name,
                        "lat": pos.get("PositionLat"),
                        "lon": pos.get("PositionLon"),
                    }
        return list(found.values())

    return cached(("stations", campus_key), 86400, _fetch)


def headsign(city: str, route: str, direction: int) -> str:
    def _fetch():
        try:
            data = tdx.get(
                f"Route/City/{city}",
                {"$filter": f"RouteName/Zh_tw eq '{route}'"},
            )
            if data:
                return (data[0].get("DepartureStopNameZh", ""),
                        data[0].get("DestinationStopNameZh", ""))
        except requests.RequestException:
            pass
        return ("", "")

    dep, dest = cached(("route", city, route), 86400, _fetch)
    target = dest if direction == 0 else dep
    return f"往{target}" if target else ("去程" if direction == 0 else "返程")


# ---------------------------------------------------------------- 即時到站
def fetch_eta(city: str, station_id: str) -> list[dict]:
    return cached(
        ("eta", city, station_id), 20,
        lambda: tdx.get(
            f"EstimatedTimeOfArrival/City/{city}/PassThrough/Station/{station_id}"
        ),
    )


def fmt_eta(item: dict) -> str:
    status = item.get("StopStatus", 0)
    sec = item.get("EstimateTime")
    if status == 0 and sec is not None:
        if sec <= 60:
            return "進站中"
        return f"約 {sec // 60} 分"
    if status == 1 and item.get("NextBusTime"):
        return f"{item['NextBusTime'][11:16]} 發車"
    return STOP_STATUS.get(status, "無資料")


def build_reply(campus_key: str) -> str:
    cfg = CAMPUSES[campus_key]
    stations = find_stations(campus_key)
    if not stations:
        return f"找不到{cfg['label']}附近站牌，請稍後再試。"

    return render_stations(f"🚌 {cfg['label']} 即時到站", stations,
                           f"{cfg['label']}目前沒有預估到站資料。")


def render_stations(title: str, stations: list[dict], empty_msg: str,
                    notes: Optional[str] = None) -> str:
    lines = [title]
    if notes:
        lines.append(notes)
    header_len = len(lines)
    for st in stations:
        try:
            etas = fetch_eta(st["city"], st["id"])
        except requests.RequestException as e:
            log.warning("ETA failed %s: %s", st, e)
            lines.append(f"\n📍{st['name']}\n  （暫時無法取得資料）")
            continue
        if not etas:
            continue

        best: dict = {}
        for e in etas:
            key = (e["RouteName"]["Zh_tw"], e.get("Direction", 0))
            sec = e.get("EstimateTime")
            rank = sec if (e.get("StopStatus") == 0 and sec is not None) else 10**9
            if key not in best or rank < best[key][0]:
                best[key] = (rank, e)

        lines.append(f"\n📍{st['name']}")
        for (route, direction), (rank, e) in sorted(
                best.items(), key=lambda kv: kv[1][0]):
            lines.append(
                f"  {route}（{headsign(st['city'], route, direction)}）"
                f"：{fmt_eta(e)}")

    if len(lines) == header_len:
        return empty_msg
    lines.append("\n資料來源：交通部 TDX，約每 10~30 秒更新")
    text = "\n".join(lines)
    return text[:4900]


# ---------------------------------------------------------------- 對接主程式介面
HELP = ("🚌 東吳公車即時查詢\n"
        "請點選下方按鈕，或直接輸入：\n"
        "•「外雙溪」查外雙溪校區公車\n"
        "•「城中」查城中校區公車\n"
        "•「站牌」挑選單一站牌\n"
        "• 傳送你的位置，查最近的東吳站牌")

STATION_PREFIX = "查:"


def all_stations() -> list[dict]:
    seen, out = set(), []
    for key in CAMPUSES:
        for st in find_stations(key):
            k = (st["city"], st["id"])
            if k not in seen:
                seen.add(k)
                out.append(st)
    return out


def haversine_m(lat1, lon1, lat2, lon2) -> float:
    r = 6371000.0
    p1, p2 = math.radians(lat1), math.radians(lat2)
    dp, dl = p2 - p1, math.radians(lon2 - lon1)
    a = math.sin(dp / 2) ** 2 + math.cos(p1) * math.cos(p2) * math.sin(dl / 2) ** 2
    return 2 * r * math.asin(math.sqrt(a))


def reply_station_by_name(name: str) -> str:
    matches = [s for s in all_stations() if s["name"] == name]
    if not matches:
        return f"找不到站牌「{name}」，請重新輸入「站牌」。"
    return render_stations(f"🚌 {name} 即時到站", matches,
                           f"{name}目前沒有預估到站資料。")


def reply_nearest(lat: float, lon: float) -> str:
    cands = [s for s in all_stations() if s.get("lat") and s.get("lon")]
    if not cands:
        return "目前查不到站牌座標，請稍後再試。"
    dist = {(s["city"], s["id"]): haversine_m(lat, lon, s["lat"], s["lon"])
            for s in cands}
    nearest = min(cands, key=lambda s: dist[(s["city"], s["id"])])
    d = dist[(nearest["city"], nearest["id"])]
    group = [s for s in cands if s["name"] == nearest["name"]]
    note = f"距離你約 {int(d)} 公尺"
    if d > 3000:
        note += "（離東吳站牌較遠，請留意）"
    return render_stations(f"🚌 最近站牌：{nearest['name']}", group,
                           f"{nearest['name']}目前沒有預估到站資料。", notes=note)


def quick_reply() -> QuickReply:
    return QuickReply(items=[
        QuickReplyItem(action=MessageAction(label="外雙溪校區", text="外雙溪")),
        QuickReplyItem(action=MessageAction(label="城中校區", text="城中")),
        QuickReplyItem(action=MessageAction(label="挑選站牌", text="站牌")),
        QuickReplyItem(action=LocationAction(label="傳送我的位置")),
    ])


def station_quick_reply() -> QuickReply:
    names = []
    for s in all_stations():
        if s["name"] not in names:
            names.append(s["name"])
    items = [
        QuickReplyItem(action=MessageAction(
            label=n[:20], text=f"{STATION_PREFIX}{n}"[:300]))
        for n in names[:12]
    ]
    items.append(QuickReplyItem(action=LocationAction(label="傳送我的位置")))
    return QuickReply(items=items)


def get_bus_reply(user_msg: str) -> tuple[str, QuickReply]:
    """處理文字訊息，回傳 (回覆文字, 快速回覆按鈕)"""
    text = user_msg.strip()
    try:
        if text.startswith(STATION_PREFIX):
            reply = reply_station_by_name(text[len(STATION_PREFIX):].strip())
            return reply, quick_reply()
        elif text == "站牌":
            return "請選擇要查詢的站牌：", station_quick_reply()
        else:
            campus = next((k for k in CAMPUSES if k in text), None)
            if campus:
                return build_reply(campus), quick_reply()
            return HELP, quick_reply()
    except Exception as e:
        log.exception("get_bus_reply failed")
        return f"公車查詢失敗：{e}", quick_reply()


def get_bus_location_reply(lat: float, lon: float) -> tuple[str, QuickReply]:
    """處理位置訊息，回傳 (回覆文字, 快速回覆按鈕)"""
    try:
        return reply_nearest(lat, lon), quick_reply()
    except Exception as e:
        log.exception("get_bus_location_reply failed")
        return f"位置查詢失敗：{e}", quick_reply()