"""星果 StarCone · 实时联网天气与恶劣行车气象预警模块（零第三方依赖 · 免 API Key 真实直连 Open-Meteo）."""

from __future__ import annotations

import json
import logging
import re
import time
import urllib.parse
import urllib.request
from typing import Any, Dict, Optional, Tuple

from robot_ai.net_utils import urlopen_smart

logger = logging.getLogger(__name__)

# 常见国内城市经纬度直查表（省去一次地理编码往返，显著降低车端查询延迟）
_CN_CITY_COORDS: Dict[str, Tuple[float, float]] = {
    "北京": (39.9042, 116.4074),
    "上海": (31.2304, 121.4737),
    "杭州": (30.2741, 120.1551),
    "深圳": (22.5431, 114.0579),
    "广州": (23.1291, 113.2644),
    "成都": (30.5728, 104.0668),
    "南京": (32.0603, 118.7969),
    "苏州": (31.2989, 120.5853),
    "武汉": (30.5928, 114.3055),
    "重庆": (29.5630, 106.5516),
    "西安": (34.3416, 108.9398),
    "长沙": (28.2282, 112.9388),
    "青岛": (36.0671, 120.3826),
    "济南": (36.6512, 117.1201),
    "济宁": (35.4149, 116.5871),
    "郑州": (34.7466, 113.6254),
    "宁波": (29.8683, 121.5440),
    "无锡": (31.4912, 120.3119),
    "合肥": (31.8206, 117.2272),
    "福州": (26.0745, 119.2965),
    "厦门": (24.4798, 118.0894),
    "昆明": (25.0389, 102.7183),
    "贵阳": (26.6470, 106.6302),
    "天津": (39.3434, 117.3616),
    "沈阳": (41.8057, 123.4315),
    "哈尔滨": (45.8038, 126.5349),
    "大连": (38.9140, 121.6147),
    "三亚": (18.2528, 109.5120),
    "拉萨": (29.6500, 91.1000),
}

# WMO 国际气象代码中文与行车安全分级映射
_WMO_MAP: Dict[int, Tuple[str, str, str]] = {
    0: ("晴朗", "low", "视野极佳，适合平稳巡航"),
    1: ("晴间多云", "low", "路况视野良好"),
    2: ("多云", "low", "光线柔和，驾驶舒适"),
    3: ("阴天", "low", "路面干燥，注意正常车距"),
    45: ("大雾", "high", "能见度偏低，请立刻开启雾灯与近光灯并减速"),
    48: ("冻雾/霜雾", "high", "路面易结薄冰且能见度低，务必降速缓行"),
    51: ("毛毛细雨", "medium", "路面初湿易打滑，请适当拉大车距"),
    53: ("小雨", "medium", "请开启雨刮，弯道提前减速"),
    55: ("绵密小雨", "medium", "路面湿滑，注意避开积水路段"),
    61: ("小雨", "medium", "路面湿滑，请拉大跟车距离"),
    63: ("中雨", "high", "雨势较明显，制动距离变长，建议降速并开近光灯"),
    65: ("大雨", "high", "强降雨易出现路面深积水，燃油车涉水易熄火，请谨慎慢行"),
    66: ("冻雨", "high", "路面可能暗冰打滑，严禁急刹急打方向"),
    67: ("强冻雨", "high", "高危结冰雨天，强烈建议就近进服务区避险"),
    71: ("小雪", "medium", "路面可能积雪湿滑，轻踩油门与刹车"),
    73: ("中雪", "high", "道路湿滑易侧滑，请显著降速拉大车距"),
    75: ("大雪", "high", "强降雪能见度差，建议减速慢行或进服务区休整"),
    80: ("阵雨", "medium", "局地阵雨，注意前方路面突然湿滑"),
    81: ("强阵雨", "high", "短时强降雨，注意山区落石与积水"),
    82: ("暴雨", "high", "高危暴雨！山区路段极易出现山体滑坡与漫水，请立刻开启巡检并慢行"),
    95: ("雷阵雨", "high", "雷暴大风天气，注意横风与路旁倒伏树枝"),
    96: ("雷雨伴冰雹", "high", "强对流冰雹天气，建议尽快寻找安全遮蔽处避险"),
    99: ("强雷暴冰雹", "high", "极端强对流天气，请立刻进服务区躲避"),
}


class LiveWeatherService:
    """实时联网天气与行车气象顾问（优先 Open-Meteo 实时真数据，短时缓存防高频抖动）."""

    def __init__(self, default_city: str = "杭州") -> None:
        self.default_city = default_city
        self._cache: Dict[str, Tuple[float, Dict[str, Any]]] = {}

    def extract_city_from_text(self, text: str, fallback_city: str = "") -> str:
        t = text.strip()
        for city in _CN_CITY_COORDS.keys():
            if city in t:
                return city
        m = re.search(r"(?:查一下|查下|看看|问一下|查询)?([^\s，,。的]{2,5})(?:今天|明天|现在|实时)?(?:天气|气温|下雨|下雪|冷不冷)", t)
        if m:
            cand = m.group(1).strip("的在去")
            if cand and cand not in ("今天", "明天", "现在", "外面", "那边", "目的地", "这里", "当地"):
                return cand
        return fallback_city or self.default_city

    def _resolve_coords(self, city: str) -> Optional[Tuple[float, float, str]]:
        clean = city.strip().rstrip("市省区县")
        if clean in _CN_CITY_COORDS:
            lat, lon = _CN_CITY_COORDS[clean]
            return lat, lon, clean
        try:
            q = urllib.parse.urlencode({"name": clean, "count": 1, "language": "zh", "format": "json"})
            url = f"https://geocoding-api.open-meteo.com/v1/search?{q}"
            req = urllib.request.Request(url, headers={"User-Agent": "StarCone-CoPilot/2.5"})
            with urlopen_smart(req, timeout=5.0) as resp:
                data = json.loads(resp.read().decode("utf-8"))
            results = data.get("results") or []
            if results:
                r0 = results[0]
                return float(r0["latitude"]), float(r0["longitude"]), str(r0.get("name") or clean)
        except Exception as exc:
            logger.warning("城市地理编码失败 (%s): %s", city, exc)
        return None

    def query_weather(self, city: str = "") -> Dict[str, Any]:
        target_city = (city or self.default_city or "杭州").strip().rstrip("市")
        now = time.time()
        cached = self._cache.get(target_city)
        if cached and (now - cached[0]) < 300.0:
            return dict(cached[1])

        resolved = self._resolve_coords(target_city)
        if resolved is None:
            return {
                "ok": False,
                "city": target_city,
                "source": "weather:city_not_found",
                "speech": f"暂时没查到{target_city}的实时气象坐标，可以换一个常见城市名试试。",
            }

        lat, lon, resolved_name = resolved
        try:
            q = urllib.parse.urlencode(
                {
                    "latitude": f"{lat:.4f}",
                    "longitude": f"{lon:.4f}",
                    "current": "temperature_2m,relative_humidity_2m,apparent_temperature,precipitation,weather_code,wind_speed_10m",
                    "daily": "temperature_2m_max,temperature_2m_min,precipitation_probability_max",
                    "timezone": "Asia/Shanghai",
                    "forecast_days": 1,
                }
            )
            url = f"https://api.open-meteo.com/v1/forecast?{q}"
            req = urllib.request.Request(url, headers={"User-Agent": "StarCone-CoPilot/2.5"})
            with urlopen_smart(req, timeout=6.0) as resp:
                raw = json.loads(resp.read().decode("utf-8"))

            cur = raw.get("current") or {}
            daily = raw.get("daily") or {}
            temp = float(cur.get("temperature_2m", 0.0))
            feels = float(cur.get("apparent_temperature", temp))
            hum = int(cur.get("relative_humidity_2m", 0))
            wind_kmh = float(cur.get("wind_speed_10m", 0.0))
            precip = float(cur.get("precipitation", 0.0))
            wcode = int(cur.get("weather_code", 0))

            cond_zh, risk, advice = _WMO_MAP.get(wcode, ("多云", "low", "请注意正常观察路况"))
            if wind_kmh >= 40.0 and risk == "low":
                risk = "medium"
                advice = f"当前横风较大({wind_kmh:.0f}公里/小时)，高速超车与过桥请握稳方向盘"

            t_max = (daily.get("temperature_2m_max") or [temp])[0]
            t_min = (daily.get("temperature_2m_min") or [temp])[0]
            rain_prob = (daily.get("precipitation_probability_max") or [0])[0]

            speech = (
                f"{resolved_name}现在{cond_zh}，{temp:.1f}度（体感{feels:.0f}度），"
                f"今日{t_min:.0f}到{t_max:.0f}度，降水概率{rain_prob}%，风速{wind_kmh:.0f}公里每小时。"
                f"{advice}！"
            )
            result = {
                "ok": True,
                "city": resolved_name,
                "condition_zh": cond_zh,
                "weather_code": wcode,
                "temp_c": round(temp, 1),
                "feels_like_c": round(feels, 1),
                "temp_min_c": round(float(t_min), 1),
                "temp_max_c": round(float(t_max), 1),
                "humidity_pct": hum,
                "wind_kmh": round(wind_kmh, 1),
                "precipitation_mm": round(precip, 2),
                "rain_prob_pct": int(rain_prob or 0),
                "driving_risk": risk,
                "driving_advice": advice,
                "speech": speech,
                "source": "open_meteo:live",
                "updated_at": now,
            }
            self._cache[target_city] = (now, result)
            return dict(result)
        except Exception as exc:
            logger.warning("实时天气接口查询失败 (%s): %s", target_city, exc)
            return {
                "ok": False,
                "city": resolved_name,
                "source": "weather:network_error",
                "error": str(exc),
                "speech": f"当前网络波动，暂时连不上{resolved_name}实时气象服务，稍后再帮您查。",
            }
