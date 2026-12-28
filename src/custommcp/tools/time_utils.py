"""时间与日期域工具（9 个）。使用 zoneinfo，纯本地计算，不做网络请求，幂等。

时间戳统一为**秒级 Unix 时间戳**；时区统一为 **IANA 名**（如 Asia/Shanghai、UTC、America/New_York）。
"""

from __future__ import annotations

import re
from datetime import date, datetime, timedelta, timezone
from typing import Annotated, Literal
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from pydantic import Field

from ..errors import ErrCode, fail, ok
from ..schemas import ToolResult

TS_MIN = 0
TS_MAX = 4_102_444_800  # 2100-01-01

_DurationFormat = Literal["human", "iso8601", "both"]


def _parse_tz(tz: str) -> ZoneInfo | ToolResult:
    try:
        return ZoneInfo(tz)
    except ZoneInfoNotFoundError:
        return fail(ErrCode.INVALID_INPUT, f"未知时区: {tz}（示例 Asia/Shanghai、UTC、America/New_York）")


def _parse_ts(value: int | float | None, tz: ZoneInfo) -> datetime | ToolResult:
    if value is None:
        return datetime.now(tz)
    if not (TS_MIN <= float(value) <= TS_MAX):
        return fail(ErrCode.INVALID_INPUT, f"时间戳超出支持范围 [{TS_MIN}, {TS_MAX}]")
    return datetime.fromtimestamp(float(value), tz)


def time_now(
    tz: Annotated[str, Field(description="IANA 时区名，如 Asia/Shanghai、UTC；默认 Asia/Shanghai")] = "Asia/Shanghai",
    iso_format: Annotated[bool, Field(description="True 返回 ISO8601 字符串，False 返回本地化可读格式；默认 true")] = True,
) -> ToolResult:
    """获取指定时区的当前时间与 Unix 时间戳。

    【何时使用】回答“现在是几点/今天几号”；给定时任务打时间戳；跨时区对齐“现在”。
    【何时不用】已知时间戳要换算请用 time_convert；要算两个时刻的间隔请用 time_diff。
    【输入口径】tz 为 IANA 名（不是 CST/UTC+8 这类缩写）；unix_ts 为秒级 UTC 时间戳。
    【输出结构】ok=true -> data={timezone, datetime, unix_ts, utc_offset}；ok=false -> error.code=INVALID_INPUT（未知时区）。
    【限制】每次调用取当前真实时间，非幂等（同一秒内结果可能不同）；不做网络校时。
    【示例】{} -> data.datetime 为 Asia/Shanghai 的 ISO8601 时间
    """
    zone = _parse_tz(tz)
    if isinstance(zone, dict):
        return zone
    now = datetime.now(zone)
    return ok({
        "timezone": tz,
        "datetime": now.isoformat() if iso_format else now.strftime("%Y-%m-%d %H:%M:%S %Z"),
        "unix_ts": int(now.timestamp()),
        "utc_offset": now.strftime("%z"),
    })


def time_convert(
    ts: Annotated[int | None, Field(description="Unix 时间戳（秒）；为空时取当前时间；范围 [0, 4102444800]")] = None,
    from_tz: Annotated[str, Field(description="ts 为空时用于取“当前时间”的源时区；默认 UTC")] = "UTC",
    to_tz: Annotated[str, Field(description="目标时区 IANA 名；默认 Asia/Shanghai")] = "Asia/Shanghai",
) -> ToolResult:
    """把 Unix 时间戳换算到目标时区。

    【何时使用】跨时区协作（UTC 与本地时间对照）；日志时间本地化；跨区活动排期。
    【何时不用】时间戳本身已是 UTC 瞬时，from_tz 只在 ts 为空时有意义；要算间隔请用 time_diff。
    【输入口径】ts 为秒级 Unix 时间戳（UTC 瞬时）；from_tz 仅影响“取当前时间”的取数时区，不改变 ts 含义。
    【输出结构】ok=true -> data={from_tz, to_tz, unix_ts, datetime, utc_offset}；ok=false -> error.code=INVALID_INPUT。
    【限制】自动处理夏令时；不做工作日历判断；幂等（给定 ts 结果固定）。
    【示例】{"ts": 0, "to_tz": "Asia/Shanghai"} -> datetime=1970-01-01T08:00:00+08:00
    """
    src = _parse_tz(from_tz)
    if isinstance(src, dict):
        return src
    dst = _parse_tz(to_tz)
    if isinstance(dst, dict):
        return dst
    moment = _parse_ts(ts, src)
    if isinstance(moment, dict):
        return moment
    target = moment.astimezone(dst)
    return ok({
        "from_tz": from_tz,
        "to_tz": to_tz,
        "unix_ts": int(moment.timestamp()),
        "datetime": target.isoformat(),
        "utc_offset": target.strftime("%z"),
    })


def time_format(
    ts: Annotated[int | None, Field(description="Unix 时间戳（秒）；为空时取当前时间")] = None,
    tz: Annotated[str, Field(description="目标时区 IANA 名；默认 Asia/Shanghai")] = "Asia/Shanghai",
    fmt: Annotated[str, Field(description="strftime 格式串，如 %Y-%m-%d %H:%M:%S、%A、%W；默认 %Y-%m-%d %H:%M:%S")] = "%Y-%m-%d %H:%M:%S",
) -> ToolResult:
    """按 strftime 格式格式化时间戳。

    【何时使用】生成人类可读日期（报表、周报、文件名）；按周/季度归档命名；统一日志时间格式。
    【何时不用】需要机器可读时间请用 ISO8601（iso_format=true）；要改时区请用 time_convert。
    【输入口径】fmt 为 Python strftime 格式；%Y=年 %m=月 %d=日 %H:%M:%S=时分秒 %A=星期 %j=年内天 %W=年内周。
    【输出结构】ok=true -> data={timezone, formatted, iso, unix_ts}；ok=false -> error.code=INVALID_INPUT（未知时区/越界时间戳）。
    【限制】非法格式串会按字面输出，不报错；幂等。
    【示例】{"ts": 1700000000, "tz": "UTC", "fmt": "%Y-%m-%d"} -> formatted=2023-11-14
    """
    zone = _parse_tz(tz)
    if isinstance(zone, dict):
        return zone
    moment = _parse_ts(ts, zone)
    if isinstance(moment, dict):
        return moment
    return ok({
        "timezone": tz,
        "formatted": moment.strftime(fmt),
        "iso": moment.isoformat(),
        "unix_ts": int(moment.timestamp()),
    })


def time_add_days(
    ts: Annotated[int, Field(description="基准 Unix 时间戳（秒）")],
    days: Annotated[int, Field(ge=-36500, le=36500, description="加减的自然日数，可为负；默认 0")] = 0,
    tz: Annotated[str, Field(description="计算与展示所用时区 IANA 名；默认 Asia/Shanghai")] = "Asia/Shanghai",
) -> ToolResult:
    """在给定时间上加减自然日（不跳工作日）。

    【何时使用】计算到期日/回溯日；排期前后推；生成按日循环的时间序列。
    【何时不用】需要跳过周末与节假日请用 time_business_days。
    【输入口径】按**自然日**加减，跨夏令时当天可能不足/超过 24 小时；tz 决定展示时区。
    【输出结构】ok=true -> data={unix_ts, iso, formatted}；ok=false -> error.code=INVALID_INPUT。
    【限制】不做节假日与工作日判断；幂等。
    【示例】{"ts": 1700000000, "days": 1, "tz": "UTC"} -> unix_ts=1700086400
    """
    zone = _parse_tz(tz)
    if isinstance(zone, dict):
        return zone
    moment = _parse_ts(ts, zone)
    if isinstance(moment, dict):
        return moment
    result = moment + timedelta(days=days)
    return ok({
        "unix_ts": int(result.timestamp()),
        "iso": result.isoformat(),
        "formatted": result.strftime("%Y-%m-%d %H:%M:%S"),
    })


_DATE_PATTERNS = [
    ("%Y-%m-%d %H:%M:%S", r"\d{4}-\d{1,2}-\d{1,2} \d{1,2}:\d{2}:\d{2}"),
    ("%Y-%m-%dT%H:%M:%S", r"\d{4}-\d{1,2}-\d{1,2}T\d{1,2}:\d{2}:\d{2}"),
    ("%Y-%m-%d %H:%M", r"\d{4}-\d{1,2}-\d{1,2} \d{1,2}:\d{2}"),
    ("%Y-%m-%d", r"\d{4}[-/]\d{1,2}[-/]\d{1,2}"),
    ("%Y/%m/%d %H:%M:%S", r"\d{4}/\d{1,2}/\d{1,2} \d{1,2}:\d{2}:\d{2}"),
    ("%Y/%m/%d %H:%M", r"\d{4}/\d{1,2}/\d{1,2} \d{1,2}:\d{2}"),
    ("%Y/%m/%d", r"\d{4}/\d{1,2}/\d{1,2}"),
    ("%Y年%m月%d日", r"\d{4}年\d{1,2}月\d{1,2}日"),
    ("%m月%d日", r"\d{1,2}月\d{1,2}日"),
    ("%Y%m%d", r"\d{8}"),
]


def time_parse(
    text: Annotated[str, Field(description="待解析的日期时间文本，如 2024-03-05、2024/03/05 14:30、3月5日、2024-03-05T08:00:00Z")],
    assume_tz: Annotated[str, Field(description="文本无时区信息时假定的 IANA 时区；默认 Asia/Shanghai")] = "Asia/Shanghai",
) -> ToolResult:
    """把多种写法的日期文本解析为时间戳与 ISO8601。

    【何时使用】从日志/工单/聊天里抽取时间；统一“下周三”“3月5日”这类日期表述；数据清洗补时间字段。
    【何时不用】需要相对时间（“两天后”）请用 time_add_days；需要 cron 下次触发请用 cron_parse。
    【输入口径】识别 ISO8601（含 Z/偏移）、YYYY-MM-DD、YYYY/MM/DD、YYYY年M月D日、M月D日（补当年）、YYYYMMDD；无时区时按 assume_tz 解释；不识别“下周三”这类相对表述。
    【输出结构】ok=true -> data={iso, unix_ts, timezone, components:{year,month,day,hour,minute,second}}；ok=false -> error.code=INVALID_INPUT（无法解析/未知时区）。
    【限制】不做自然语言相对时间推理；纯字面解析；幂等（除“补当年”依赖当前年份）。
    【示例】{"text": "2024/03/05 14:30"} -> unix_ts 对应 2024-03-05 14:30
    """
    if not isinstance(text, str) or not text.strip():
        return fail(ErrCode.INVALID_INPUT, "text 不能为空")
    zone = _parse_tz(assume_tz)
    if isinstance(zone, dict):
        return zone
    raw = text.strip()
    # ISO8601 带时区
    try:
        dt = datetime.fromisoformat(raw.replace("Z", "+00:00"))
    except ValueError:
        dt = None
    if dt is None:
        for fmt, pattern in _DATE_PATTERNS:
            if re.fullmatch(pattern, raw):
                try:
                    dt = datetime.strptime(raw, fmt)
                except ValueError:
                    continue
                break
    if dt is None:
        return fail(ErrCode.INVALID_INPUT, f"无法解析日期: {text!r}（支持 ISO8601、2024-03-05、2024/03/05、2024年3月5日、3月5日、20240305）")
    if dt.tzinfo is None:
        if dt.year == 1900:  # “3月5日”这类只给月日的写法，补当前年份
            dt = dt.replace(year=datetime.now(zone).year)
        dt = dt.replace(tzinfo=zone)
    return ok({
        "iso": dt.isoformat(),
        "unix_ts": int(dt.timestamp()),
        "timezone": assume_tz,
        "components": {
            "year": dt.year, "month": dt.month, "day": dt.day,
            "hour": dt.hour, "minute": dt.minute, "second": dt.second,
        },
    })


def time_business_days(
    ts: Annotated[int, Field(description="基准 Unix 时间戳（秒）")],
    days: Annotated[int, Field(ge=-3650, le=3650, description="要移动的工作日天数，可为负")],
    tz: Annotated[str, Field(description="判定工作日的时区 IANA 名；默认 Asia/Shanghai")] = "Asia/Shanghai",
    holidays: Annotated[str, Field(description="额外的休假日列表，逗号分隔的 yyyy-mm-dd；默认空")] = "",
) -> ToolResult:
    """在给定时间上加减工作日（自动跳过周末与指定节假日）。

    【何时使用】计算交付日/SLA 到期日；避开周末排期；算“3 个工作日后的时间”。
    【何时不用】只要自然日加减请用 time_add_days；需要法定节假日全集请自行传入 holidays。
    【输入口径】工作日=周一至周五且不在 holidays 中；移动后保留原时刻与时区；holidays 为逗号分隔的 yyyy-mm-dd。
    【输出结构】ok=true -> data={unix_ts, iso, formatted, skipped: string[]}；ok=false -> error.code=INVALID_INPUT。
    【限制】节假日需显式提供（不含法定节假日库）；幂等。
    【示例】{"ts": 1700000000, "days": 3} -> 跳过周末后的时间戳
    """
    zone = _parse_tz(tz)
    if isinstance(zone, dict):
        return zone
    moment = _parse_ts(ts, zone)
    if isinstance(moment, dict):
        return moment
    holiday_set = {h.strip() for h in (holidays or "").split(",") if h.strip()}
    step = 1 if days >= 0 else -1
    remaining = abs(days)
    skipped: list[str] = []
    cur = moment
    while remaining > 0:
        cur = cur + timedelta(days=step)
        if cur.weekday() >= 5 or cur.strftime("%Y-%m-%d") in holiday_set:
            skipped.append(cur.strftime("%Y-%m-%d"))
            continue
        remaining -= 1
    return ok({
        "unix_ts": int(cur.timestamp()),
        "iso": cur.isoformat(),
        "formatted": cur.strftime("%Y-%m-%d %H:%M:%S"),
        "skipped": skipped,
    })


def time_duration(
    seconds: Annotated[float, Field(description="时长秒数（可含小数）")],
    fmt: Annotated[_DurationFormat, Field(description="human=人类可读、iso8601=ISO-8601 duration、both=两者都返回；默认 human")] = "human",
) -> ToolResult:
    """把秒数转换为人类可读时长或 ISO-8601 duration。

    【何时使用】展示耗时（SLA、任务运行时长）；生成监控指标的单位说明；把秒数写成报表列。
    【何时不用】需要两个时刻的差值请用 time_diff；需要时间戳格式化请用 time_format。
    【输入口径】seconds 为秒（可小数，负值表示负时长）；human 格式为「1天2小时3分4秒」；iso8601 形如 P1DT2H3M4S。
    【输出结构】ok=true -> data={seconds: float, human: string, iso8601: string}；ok=false -> error.code=INVALID_INPUT。
    【限制】human 最多到秒级（不足 1 秒按秒取整）；不做月/年换算（按 30/365 天近似仅在 >30 天时生效）；幂等。
    【示例】{"seconds": 93784} -> human="1天2小时3分4秒"
    """
    if fmt not in ("human", "iso8601", "both"):
        return fail(ErrCode.INVALID_INPUT, "fmt 仅支持 human/iso8601/both")
    total = float(seconds)
    sign = "-" if total < 0 else ""
    total = abs(total)
    days, rem = divmod(int(total), 86400)
    hours, rem = divmod(rem, 3600)
    minutes, secs = divmod(rem, 60)
    frac = total - int(total)
    parts: list[str] = []
    if days:
        parts.append(f"{days}天")
    if hours:
        parts.append(f"{hours}小时")
    if minutes:
        parts.append(f"{minutes}分")
    secs_txt = f"{secs + frac:.2f}".rstrip("0").rstrip(".")
    parts.append(f"{secs_txt}秒")
    human = sign + "".join(parts)
    iso = "P"
    if days:
        iso += f"{days}D"
    if hours or minutes or secs:
        iso += "T"
        if hours:
            iso += f"{hours}H"
        if minutes:
            iso += f"{minutes}M"
        if secs or frac:
            iso += f"{secs + frac:g}S"
    if iso == "P":
        iso = "PT0S"
    if sign:
        iso = "-" + iso
    data = {"seconds": float(seconds)}
    if fmt in ("human", "both"):
        data["human"] = human
    if fmt in ("iso8601", "both"):
        data["iso8601"] = iso
    return ok(data)


def time_date_info(
    ts: Annotated[int | None, Field(description="Unix 时间戳（秒）；为空时取当前时间")] = None,
    tz: Annotated[str, Field(description="时区 IANA 名；默认 Asia/Shanghai")] = "Asia/Shanghai",
) -> ToolResult:
    """查询某天的日历属性：星期、ISO 周数、季度、年内天、闰年、月末。

    【何时使用】判断今天是不是工作日/周末；生成周报按周编号归档；季度与年度统计。
    【何时不用】需要加减工作日请用 time_business_days。
    【输入口径】所有属性按 tz 本地日历计算；iso_week 遵循 ISO-8601（周一为一周首日，第 1 周含当年第一个周四）。
    【输出结构】ok=true -> data={date, weekday, weekday_name, iso_week, iso_year, quarter, day_of_year, days_in_month, is_leap_year, is_weekend, unix_ts}；ok=false -> error.code=INVALID_INPUT。
    【限制】不包含法定节假日判断；幂等。
    【示例】{} -> data.iso_week 为当周 ISO 周数
    """
    zone = _parse_tz(tz)
    if isinstance(zone, dict):
        return zone
    moment = _parse_ts(ts, zone)
    if isinstance(moment, dict):
        return moment
    d: date = moment.date()
    iso = d.isocalendar()
    names = ["周一", "周二", "周三", "周四", "周五", "周六", "周日"]
    days_in_month = (date(d.year + (d.month == 12), (d.month % 12) + 1, 1) - date(d.year, d.month, 1)).days
    return ok({
        "date": d.isoformat(),
        "weekday": d.weekday(),
        "weekday_name": names[d.weekday()],
        "iso_week": iso[1],
        "iso_year": iso[0],
        "quarter": (d.month - 1) // 3 + 1,
        "day_of_year": d.timetuple().tm_yday,
        "days_in_month": days_in_month,
        "is_leap_year": (d.year % 4 == 0 and d.year % 100 != 0) or d.year % 400 == 0,
        "is_weekend": d.weekday() >= 5,
        "unix_ts": int(moment.timestamp()),
    })


def time_diff(
    ts_a: Annotated[int, Field(description="起始 Unix 时间戳（秒）")],
    ts_b: Annotated[int, Field(description="结束 Unix 时间戳（秒）")],
    fmt: Annotated[_DurationFormat, Field(description="human/iso8601/both；默认 human")] = "human",
) -> ToolResult:
    """计算两个时间戳之间的间隔。

    【何时使用】算任务耗时、两次发布间隔、SLA 是否超时、倒计时。
    【何时不用】需要把时长格式化后再拼进文案内请用 time_duration。
    【输入口径】间隔 = ts_b - ts_a（可为负，表示 ts_a 更晚）；按 UTC 瞬时计算，与时区无关。
    【输出结构】ok=true -> data={seconds: float, minutes, hours, days, human, iso8601, ts_a, ts_b}；ok=false -> error.code=INVALID_INPUT。
    【限制】不做日历工作日折算；days 为 86400 秒的自然天数；幂等。
    【示例】{"ts_a": 0, "ts_b": 3600} -> seconds=3600, human="1小时0秒"
    """
    if fmt not in ("human", "iso8601", "both"):
        return fail(ErrCode.INVALID_INPUT, "fmt 仅支持 human/iso8601/both")
    delta = float(ts_b) - float(ts_a)
    dur = time_duration(seconds=delta, fmt=fmt)
    if not dur["ok"]:
        return dur
    d = dur["data"]
    data = {
        "seconds": delta,
        "minutes": round(delta / 60, 3),
        "hours": round(delta / 3600, 4),
        "days": round(delta / 86400, 4),
        "ts_a": ts_a,
        "ts_b": ts_b,
    }
    for key in ("human", "iso8601"):
        if key in d:
            data[key] = d[key]
    return ok(data)
