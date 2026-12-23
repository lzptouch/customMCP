"""时间与日期域工具（P0）。使用 zoneinfo，不做网络请求，幂等。"""

from __future__ import annotations

from datetime import datetime, timedelta, timezone
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from ..errors import ErrCode, fail, ok

TS_MIN = 0
TS_MAX = 4_102_444_800  # 2100-01-01


def _parse_tz(tz: str) -> ZoneInfo | dict:
    try:
        return ZoneInfo(tz)
    except ZoneInfoNotFoundError:
        return fail(ErrCode.INVALID_INPUT, f"未知时区: {tz}（示例 Asia/Shanghai、UTC、America/New_York）")


def _parse_ts(value: int | float | None, tz: ZoneInfo) -> datetime | dict:
    if value is None:
        return datetime.now(tz)
    if not (TS_MIN <= float(value) <= TS_MAX):
        return fail(ErrCode.INVALID_INPUT, f"时间戳超出支持范围 [{TS_MIN}, {TS_MAX}]")
    return datetime.fromtimestamp(float(value), tz)


def time_now(tz: str = "Asia/Shanghai", iso_format: bool = True) -> dict:
    """获取指定时区的当前时间与 Unix 时间戳。

    Args:
        tz: IANA 时区名，如 Asia/Shanghai、UTC。
        iso_format: True 返回 ISO8601 字符串，False 返回本地化可读格式。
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


def time_convert(ts: int | None = None, from_tz: str = "UTC", to_tz: str = "Asia/Shanghai") -> dict:
    """时间戳或当地时间在不同时区间的换算。

    Args:
        ts: Unix 时间戳（秒）；为 None 时取当前时间。
        from_tz: 当 ts 为 None 时使用的源时区（时间戳本身无时区概念，此参数仅影响 now 取值展示）。
        to_tz: 目标时区。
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


def time_format(ts: int | None = None, tz: str = "Asia/Shanghai", fmt: str = "%Y-%m-%d %H:%M:%S") -> dict:
    """按 strftime 格式格式化时间戳。

    Args:
        ts: Unix 时间戳（秒）；为 None 时取当前时间。
        tz: 目标时区。
        fmt: strftime 格式串，如 %Y-%m-%d %H:%M:%S。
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


def time_add_days(ts: int, days: int, tz: str = "Asia/Shanghai") -> dict:
    """在给定时间上加减自然日，返回结果时间戳与格式化时间。

    Args:
        ts: 基准 Unix 时间戳（秒）。
        days: 加减的天数（可为负）。
        tz: 计算与展示所用时区。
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
