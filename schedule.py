from datetime import date, datetime, timedelta, timezone
from pathlib import Path
import json

BASE = Path(__file__).resolve().parent

def load_schedule():
    return json.loads((BASE / 'schedules.json').read_text(encoding='utf-8'))

def load_config():
    return json.loads((BASE / 'semester_config.json').read_text(encoding='utf-8'))

def local_date(day=None):
    if day is None:
        return datetime.now(timezone(timedelta(hours=8))).date()
    return date.fromisoformat(day) if isinstance(day, str) else day

def get_weekday(day=None):
    return '一二三四五六日'[local_date(day).weekday()]

def get_school_week(day=None):
    day = local_date(day)
    config = load_config()
    start = date.fromisoformat(config['start'])
    end = date.fromisoformat(config['end'])
    return (day-start).days // 7 + 1 if start <= day <= end else None

def get_week_type(day=None):
    week = get_school_week(day)
    return None if week is None else ('單週' if week % 2 else '雙週')

def get_schedule(weekday, week_type, courses=None):
    if weekday not in list('一二三四五六日') or week_type not in ('單週', '雙週'):
        raise ValueError('星期或週別不正確')
    courses = load_schedule() if courses is None else courses
    return sorted([c for c in courses if c['weekday'] == weekday and c['week_type'] in ('每週', week_type)], key=lambda c: c['periods'][0])

def get_today_schedule(day=None, courses=None):
    day = local_date(day)
    week = get_school_week(day)
    weekday = get_weekday(day)
    kind = get_week_type(day)
    config = load_config()
    key = day.isoformat()
    status = '正常課表'
    if week is None:
        status = '非教學週期間'
    elif key in config['holidays']:
        status = config['holidays'][key]
    elif week == 17:
        status = '期末考週，請確認考試安排'
    elif week == 18:
        status = '彈性補充教學週，請確認教師安排'
    elif week == 9:
        status = '期中考週，請確認考試安排'
    lessons = [] if week is None or key in config['holidays'] else get_schedule(weekday, kind, courses)
    return {'date': key, 'weekday': weekday, 'school_week': week, 'week_type': kind, 'status': status, 'courses': lessons}

def format_schedule(result):
    lines = [f"{result['date']} 星期{result['weekday']}"]
    if result['school_week'] is not None:
        lines.append(f"第 {result['school_week']} 週（{result['week_type']}）")
    lines.append(result['status'])
    for c in result['courses']:
        lines.append(f"{c['start_time']}–{c['end_time']} {c['name']}｜{c['room']}")
    if not result['courses']:
        lines.append('沒有預定課程')
    return '\n'.join(lines)
def get_schedule_reply(user_msg=""):
    # 1. 判斷是否強制指定單週或雙週
    forced_week_type = None
    if "單週" in user_msg:
        forced_week_type = "單週"
    elif "雙週" in user_msg:
        forced_week_type = "雙週"

    # 2. 判斷是否指定特定星期（例如：週一課表、星期三課表、禮拜五課表）
    target_weekday = None
    for d in "一二三四五六日":
        if f"週{d}" in user_msg or f"星期{d}" in user_msg or f"禮拜{d}" in user_msg:
            target_weekday = d
            break

    # 若有指定特定星期或強制單雙週
    if target_weekday or forced_week_type:
        weekday = target_weekday or get_weekday()
        week_type = forced_week_type or get_week_type() or "單週"
        lessons = get_schedule(weekday, week_type)
        result = {
            "date": f"指定查詢（{week_type}）",
            "weekday": weekday,
            "school_week": None,
            "week_type": week_type,
            "status": "查詢結果如下：",
            "courses": lessons,
        }
        return format_schedule(result)

    # 預設回傳「今天課表」
    return format_schedule(get_today_schedule())
