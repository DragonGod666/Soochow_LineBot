import os
from flask import Flask, request, abort
from linebot.v3 import WebhookHandler
from linebot.v3.exceptions import InvalidSignatureError
from linebot.v3.messaging import (
    Configuration, ApiClient, MessagingApi,
    ReplyMessageRequest, TextMessage,
    QuickReply, QuickReplyItem, MessageAction, LocationAction
)
from linebot.v3.webhooks import (
    MessageEvent, TextMessageContent, LocationMessageContent
)

from bus import get_bus_reply, get_bus_location_reply
from food import get_food_reply
from schedule import get_schedule_reply

app = Flask(__name__)

configuration = Configuration(access_token=os.environ.get('CHANNEL_ACCESS_TOKEN'))
handler = WebhookHandler(os.environ.get('CHANNEL_SECRET'))


def main_quick_reply() -> QuickReply:
    """主選單快速按鈕：方便 Demo 時一鍵切換三大功能"""
    return QuickReply(items=[
        QuickReplyItem(action=MessageAction(label="🚌 外雙溪公車", text="外雙溪")),
        QuickReplyItem(action=MessageAction(label="🚌 城中公車", text="城中")),
        QuickReplyItem(action=LocationAction(label="📍 傳送位置找站牌")),
        QuickReplyItem(action=MessageAction(label="🍽️ 推薦美食", text="午餐推薦")),
        QuickReplyItem(action=MessageAction(label="📅 今日課表", text="課表")),
    ])


@app.route("/callback", methods=['POST'])
def callback():
    signature = request.headers.get('X-Line-Signature', '')
    body = request.get_data(as_text=True)
    try:
        handler.handle(body, signature)
    except InvalidSignatureError:
        abort(400)
    return 'OK'


@handler.add(MessageEvent, message=TextMessageContent)
def handle_message(event):
    user_msg = event.message.text.strip()
    qr = main_quick_reply()

    try:
        # 1. 飲食模組（優先判斷複合詞如「外雙溪美食」）
        food_keywords = ("午餐", "晚餐", "早餐", "吃", "美食", "餐廳", "推薦", "日式", "中式", "速食", "火鍋", "麵食", "拉麵", "丼飯", "小吃", "咖啡", "士林")
        bus_keywords = ("公車", "交通", "外雙溪", "城中", "站牌")
        schedule_keywords = ("課表", "單週", "雙週", "上課")

        if any(k in user_msg for k in food_keywords):
            reply_text, qr = get_food_reply(user_msg)
        elif user_msg.startswith("查:") or any(k in user_msg for k in bus_keywords):
            reply_text, qr = get_bus_reply(user_msg)
        elif any(k in user_msg for k in schedule_keywords):
            reply_text = get_schedule_reply(user_msg)
        else:
            reply_text = (
                "🎓 東吳智慧校園小幫手已連線！\n"
                "請直接點選下方按鈕，或輸入關鍵字：\n"
                "• 🚌 公車：輸入「外雙溪」、「城中」、「站牌」或傳送位置\n"
                "• 🍽️ 美食：輸入「午餐」、「日式美食」或「士林美食」\n"
                "• 📅 課表：輸入「課表」或「單週週一課表」"
            )
    except Exception as e:
        reply_text = f"模組執行發生錯誤：{e}"

    with ApiClient(configuration) as api_client:
        line_bot_api = MessagingApi(api_client)
        line_bot_api.reply_message(
            ReplyMessageRequest(
                reply_token=event.reply_token,
                messages=[TextMessage(text=reply_text, quick_reply=qr)]
            )
        )


@handler.add(MessageEvent, message=LocationMessageContent)
def handle_location(event):
    try:
        reply_text, qr = get_bus_location_reply(
            event.message.latitude,
            event.message.longitude
        )
    except Exception as e:
        reply_text = f"位置查詢發生錯誤：{e}"
        qr = main_quick_reply()

    with ApiClient(configuration) as api_client:
        line_bot_api = MessagingApi(api_client)
        line_bot_api.reply_message(
            ReplyMessageRequest(
                reply_token=event.reply_token,
                messages=[TextMessage(text=reply_text, quick_reply=qr)]
            )
        )


if __name__ == "__main__":
    app.run(host="0.0.0.0", port=int(os.environ.get("PORT", 5000)))