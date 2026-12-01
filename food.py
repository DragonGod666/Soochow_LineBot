"""
東吳外雙溪校園美食推薦模組
"""

import json
import random
from pathlib import Path
from typing import Optional, Iterable


DEFAULT_DATA_PATH = Path(__file__).with_name("food_data.json")


def load_food_data(file_path: Optional[str] = None) -> list:
    """讀取餐廳 JSON；成功回傳 list，讀取失敗回傳空 list。"""
    path = Path(file_path) if file_path else DEFAULT_DATA_PATH
    try:
        with path.open("r", encoding="utf-8") as file:
            data = json.load(file)
        return data if isinstance(data, list) else []
    except (OSError, json.JSONDecodeError, TypeError):
        return []


def _normalise(value) -> str:
    return str(value).strip().casefold() if value is not None else ""


def _matches_category(restaurant: dict, category: str) -> bool:
    wanted = _normalise(category)
    categories = restaurant.get("category") or []
    return any(wanted in _normalise(item) for item in categories)


def filter_food(
    restaurants: Optional[list] = None,
    budget: Optional[int] = None,
    category: Optional[str] = None,
    area: Optional[str] = None,
    dining_method: Optional[str] = None,
    keyword: Optional[str] = None,
    min_rating: Optional[float] = None,
) -> list:
    """
    通用篩選函式。
    dining_method 可填 dine_in / takeout。
    價格欄位為 None 的店家不會被錯誤判定為符合預算。
    """
    data = restaurants if restaurants is not None else load_food_data()
    results = []

    for item in data:
        if not isinstance(item, dict):
            continue

        if budget is not None:
            low, high = item.get("price_min"), item.get("price_max")
            if low is None or high is None or low > budget:
                continue

        if category and not _matches_category(item, category):
            continue

        if area and _normalise(area) not in _normalise(item.get("area")):
            continue

        if dining_method:
            if dining_method not in ("dine_in", "takeout"):
                continue
            if item.get(dining_method) is not True:
                continue

        if keyword:
            searchable = " ".join([
                str(item.get("name", "")),
                str(item.get("area", "")),
                " ".join(item.get("category") or []),
                str(item.get("description", "")),
            ])
            if _normalise(keyword) not in _normalise(searchable):
                continue

        rating = item.get("rating")
        if min_rating is not None and (rating is None or rating < min_rating):
            continue

        results.append(item)

    return results


def recommend_food(
    budget: Optional[int] = None,
    category: Optional[str] = None,
    area: Optional[str] = None,
    dining_method: Optional[str] = None,
    min_rating: Optional[float] = None,
    count: int = 3,
    random_order: bool = True,
    restaurants: Optional[list] = None,
) -> list:
    """回傳推薦餐廳清單；無符合條件時回傳空 list。"""
    if not isinstance(count, int) or count <= 0:
        return []

    results = filter_food(
        restaurants=restaurants,
        budget=budget,
        category=category,
        area=area,
        dining_method=dining_method,
        min_rating=min_rating,
    )

    if random_order:
        results = results.copy()
        random.shuffle(results)

    return results[:count]


def search_food(keyword: str, restaurants: Optional[list] = None) -> list:
    """依店名、地區或餐點類型搜尋。"""
    if not keyword or not str(keyword).strip():
        return []
    return filter_food(restaurants=restaurants, keyword=keyword)


def get_food_by_id(food_id: str, restaurants: Optional[list] = None) -> Optional[dict]:
    """依餐廳 ID 取得單筆資料；找不到回傳 None。"""
    data = restaurants if restaurants is not None else load_food_data()
    return next((item for item in data if item.get("id") == food_id), None)


def get_categories(restaurants: Optional[list] = None) -> list:
    """回傳資料庫內不重複的餐點類型。"""
    data = restaurants if restaurants is not None else load_food_data()
    categories = {
        category
        for item in data
        for category in (item.get("category") or [])
    }
    return sorted(categories)


def get_areas(restaurants: Optional[list] = None) -> list:
    """回傳資料庫內不重複的區域。"""
    data = restaurants if restaurants is not None else load_food_data()
    return sorted({item.get("area") for item in data if item.get("area")})


def build_food_card(restaurant: dict) -> dict:
    """
    將餐廳資料轉成適合 LINE Flex Message 使用的純 dict。
    由主程式再交給 LINE SDK 建立 FlexSendMessage。
    """
    if not isinstance(restaurant, dict):
        return {"type": "error", "message": "餐廳資料格式錯誤"}

    price_min = restaurant.get("price_min")
    price_max = restaurant.get("price_max")
    if price_min is None or price_max is None:
        price_text = "價格待確認"
    elif price_min == price_max:
        price_text = f"約 NT${price_min}"
    else:
        price_text = f"約 NT${price_min}–{price_max}"

    rating = restaurant.get("rating")
    rating_text = f"⭐ {rating}（{restaurant.get('rating_count') or 0} 則）" if rating is not None else "尚無評分資料"

    return {
        "type": "bubble",
        "size": "kilo",
        "body": {
            "type": "box",
            "layout": "vertical",
            "contents": [
                {"type": "text", "text": restaurant.get("name", "未命名店家"), "weight": "bold", "size": "lg", "wrap": True},
                {"type": "text", "text": "／".join(restaurant.get("category") or ["未分類"]), "size": "sm", "color": "#666666", "wrap": True},
                {"type": "separator", "margin": "md"},
                {"type": "text", "text": f"價格：{price_text}", "size": "sm", "wrap": True, "margin": "md"},
                {"type": "text", "text": rating_text, "size": "sm", "wrap": True, "margin": "sm"},
                {"type": "text", "text": f"地區：{restaurant.get('area', '未提供')}", "size": "sm", "wrap": True, "margin": "sm"},
                {"type": "text", "text": f"地址：{restaurant.get('address') or '請查看地圖'}", "size": "xs", "wrap": True, "margin": "sm"},
            ],
        },
        "footer": {
            "type": "box",
            "layout": "vertical",
            "contents": [
                {"type": "button", "style": "primary", "action": {
                    "type": "uri",
                    "label": "Google 地圖導航",
                    "uri": restaurant.get("maps_url") or "https://www.google.com/maps"
                }}
            ],
        },
    }


def recommend_food_cards(**filters) -> list:
    """回傳多張 Flex bubble dict，方便主程式組成 carousel。"""
    return [build_food_card(item) for item in recommend_food(**filters)]


def handle_food_request(
    intent: str = "recommend",
    budget: Optional[int] = None,
    category: Optional[str] = None,
    area: Optional[str] = None,
    dining_method: Optional[str] = None,
    keyword: Optional[str] = None,
    count: int = 3,
) -> dict:
    """
    對外統一入口：主程式只需呼叫此函式。
    回傳格式固定為 {"success": bool, "message": str, "data": list}。
    """
    data = load_food_data()

    if not data:
        return {"success": False, "message": "目前無法讀取餐廳資料庫", "data": []}

    if intent == "search":
        results = search_food(keyword or "", data)
    elif intent == "recommend":
        results = recommend_food(
            budget=budget,
            category=category,
            area=area,
            dining_method=dining_method,
            count=count,
            restaurants=data,
        )
    elif intent == "categories":
        return {"success": True, "message": "餐點類型列表", "data": get_categories(data)}
    elif intent == "areas":
        return {"success": True, "message": "餐廳區域列表", "data": get_areas(data)}
    else:
        return {"success": False, "message": "不支援的功能類型", "data": []}

    if not results:
        return {"success": True, "message": "沒有找到符合條件的餐廳", "data": []}

    return {
        "success": True,
        "message": f"找到 {len(results)} 家餐廳",
        "data": results,
        "flex": [build_food_card(item) for item in results],
    }
from urllib.parse import quote
from linebot.v3.messaging import QuickReply, QuickReplyItem, MessageAction


def food_quick_reply() -> QuickReply:
    return QuickReply(items=[
        QuickReplyItem(action=MessageAction(label="🎲 隨機推薦3家", text="推薦美食")),
        QuickReplyItem(action=MessageAction(label="🏫 校內／外雙溪", text="外雙溪美食")),
        QuickReplyItem(action=MessageAction(label="🚇 士林站周邊", text="士林美食")),
        QuickReplyItem(action=MessageAction(label="🍱 日式料理", text="日式美食")),
        QuickReplyItem(action=MessageAction(label="🍜 中式／麵食", text="中式美食")),
    ])


def _format_safe_map_url(url: str) -> str:
    if "query=" in url:
        base, q = url.split("query=", 1)
        return f"{base}query={quote(q.replace('+', ' '))}"
    return url


def get_food_reply(user_msg: str) -> tuple[str, QuickReply]:
    """對接主程式：解析關鍵字並回傳 (推薦文字, 快速按鈕)"""
    text = user_msg.strip()
    data = load_food_data()
    if not data:
        return "目前無法讀取餐廳資料庫，請確認 food_data.json 位置。", food_quick_reply()

    # 1. 判斷地區
    area = None
    if "校內" in text or "外雙溪" in text:
        area = "外雙溪"
    elif "士林" in text:
        area = "士林"

    # 2. 判斷餐點類型（自動比對資料庫內現有分類）
    category = None
    for cat in get_categories(data):
        if cat in text:
            category = cat
            break

    # 3. 若無指定地區或分類，且不是泛用指令，則嘗試當作店名/關鍵字搜尋
    generic_words = ("午餐", "晚餐", "早餐", "吃", "美食", "餐廳", "推薦", "抽籤", "食物")
    if not area and not category and not any(w in text for w in generic_words):
        results = search_food(text, data)[:3]
        title = f"🔍 搜尋「{text}」結果："
    else:
        results = recommend_food(area=area, category=category, count=3, restaurants=data)
        tag = f"（{area or ''}{category or ''}）" if (area or category) else ""
        title = f"🍽️ 東吳周邊美食推薦{tag}："

    if not results:
        return "找不到符合條件的餐廳，試試看點下方按鈕隨機推薦！", food_quick_reply()

    lines = [title]
    for r in results:
        cats = "／".join(r.get("category") or [])
        rating = f"⭐ {r['rating']}" if r.get("rating") is not None else "尚無評分"
        lines.append(f"\n🏠 {r['name']}（{cats}｜{rating}）")
        lines.append(f"📍 {r.get('area', '')}｜{r.get('address', '')}")
        if r.get("opening_hours"):
            lines.append(f"🕒 {r['opening_hours']}")
        if r.get("maps_url"):
            lines.append(f"🗺️ {_format_safe_map_url(r['maps_url'])}")

    return "\n".join(lines)[:4900], food_quick_reply()