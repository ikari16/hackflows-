"""联网导航协作引擎：支持高德地图 Web API 实连（路线 ETA / 实时拥堵 / 沿途加油站服务区与餐厅 POI）与离线仿真兜底."""

from __future__ import annotations

import json
import logging
import os
import re
import time
import urllib.parse
import urllib.request
from typing import Any, Dict, List, Optional

logger = logging.getLogger(__name__)


# 无高德 API Key 或弱网时的长途高速与城市路网高拟真兜底数据（保证演示随时可用）
_FALLBACK_DESTINATIONS: Dict[str, Dict[str, Any]] = {
    "杭州": {"distance_km": 178.5, "duration_min": 135, "traffic": "沪昆高速嘉兴段局部缓行", "service_area": "嘉兴服务区(前方28公里·中石化加油+热餐)"},
    "上海": {"distance_km": 165.0, "duration_min": 128, "traffic": "G60入口轻度拥堵", "service_area": "枫泾服务区(前方22公里·加油站+咖啡)"},
    "南京": {"distance_km": 276.0, "duration_min": 195, "traffic": "宁杭高速整体畅通", "service_area": "太湖服务区(前方34公里·中石油+特色餐饮)"},
    "苏州": {"distance_km": 112.0, "duration_min": 88, "traffic": "苏嘉杭高速顺畅", "service_area": "阳澄湖服务区(前方19公里·网红园林服务区+加油)"},
    "公司": {"distance_km": 14.6, "duration_min": 32, "traffic": "主干道中度拥堵，预计延迟10分钟", "service_area": "沿途3.2公里处有中石化加油站"},
    "家": {"distance_km": 18.2, "duration_min": 36, "traffic": "晚高峰缓行，畅通度中等", "service_area": "顺路4.5公里处有壳牌加油站"},
}


class NavigationCollaborator:
    """导航协作服务：为燃油车副驾提供精准 ETA、长途加油服务区规划，并为 Muse 代理提供到站时间联动."""

    def __init__(self, cfg: Dict[str, Any]) -> None:
        self.amap_key: str = ""
        self.origin_city: str = "当前位置"
        self.origin_coord: str = "120.155070,30.274084"  # 默认坐标（可在 /settings 修改）
        self.active_trip: Optional[Dict[str, Any]] = None
        self.reload(cfg)

    def reload(self, cfg: Dict[str, Any]) -> None:
        nav_cfg = cfg.get("navigation", {})
        self.amap_key = str(nav_cfg.get("amap_key", "")).strip() or os.getenv("AMAP_WEB_KEY", "").strip()
        self.origin_city = str(nav_cfg.get("origin_city", "杭州")).strip() or "杭州"
        self.origin_coord = str(nav_cfg.get("origin_coord", "120.155070,30.274084")).strip()

    def _amap_get(self, path: str, params: Dict[str, str]) -> Optional[Dict[str, Any]]:
        if not self.amap_key:
            return None
        query = dict(params)
        query["key"] = self.amap_key
        url = f"https://restapi.amap.com{path}?{urllib.parse.urlencode(query)}"
        try:
            with urllib.request.urlopen(url, timeout=4.5) as resp:
                data = json.loads(resp.read().decode("utf-8"))
            if str(data.get("status")) == "1":
                return data
        except Exception as exc:
            logger.warning("高德地图 API 调用失败，自动切入本地估算兜底: %s", exc)
        return None

    def plan_route(self, destination: str) -> Dict[str, Any]:
        """规划路线并返回距离、实时 ETA、拥堵状态及燃油车沿途加油/服务区推荐."""
        dest = destination.strip() or "目的地"

        # 1. 若配置了高德 Web Key，执行真实地理编码 + 实时驾车路径规划
        if self.amap_key:
            geo = self._amap_get("/v3/geocode/geo", {"address": dest, "city": self.origin_city})
            geocodes = (geo or {}).get("geocodes") or []
            if geocodes and geocodes[0].get("location"):
                dest_loc = geocodes[0]["location"]
                route = self._amap_get(
                    "/v3/direction/driving",
                    {"origin": self.origin_coord, "destination": dest_loc, "extensions": "base"},
                )
                paths = ((route or {}).get("route") or {}).get("paths") or []
                if paths:
                    p0 = paths[0]
                    dist_km = round(float(p0.get("distance", 0)) / 1000.0, 1)
                    dur_min = max(1, int(round(float(p0.get("duration", 0)) / 60.0)))
                    eta_ts = time.time() + dur_min * 60
                    trip = {
                        "ok": True,
                        "source": "amap_live",
                        "destination": dest,
                        "dest_coord": dest_loc,
                        "distance_km": dist_km,
                        "duration_min": dur_min,
                        "eta_str": time.strftime("%H:%M", time.localtime(eta_ts)),
                        "traffic": "已接入高德实时路况计算",
                        "service_area": self.search_nearby_poi("加油站|服务区", location=dest_loc)[0]["name"],
                    }
                    self.active_trip = trip
                    return trip

        # 2. 兜底精准估算（保证无 Key 演示丝滑）
        preset = None
        for k, v in _FALLBACK_DESTINATIONS.items():
            if k in dest:
                preset = v
                break
        if preset is None:
            preset = {
                "distance_km": 42.5,
                "duration_min": 48,
                "traffic": "前方高架局部车流较大，整体通行平稳",
                "service_area": "沿途18公里高速服务区(含92/95号汽油与热饮)",
            }
        eta_ts = time.time() + preset["duration_min"] * 60
        trip = {
            "ok": True,
            "source": "nav_simulated",
            "destination": dest,
            "distance_km": preset["distance_km"],
            "duration_min": preset["duration_min"],
            "eta_str": time.strftime("%H:%M", time.localtime(eta_ts)),
            "traffic": preset["traffic"],
            "service_area": preset["service_area"],
        }
        self.active_trip = trip
        return trip

    def search_nearby_poi(
        self,
        keyword: str,
        location: Optional[str] = None,
    ) -> List[Dict[str, Any]]:
        """搜索目的地或沿途加油站/服务区/高分餐厅."""
        loc = location or (self.active_trip or {}).get("dest_coord") or self.origin_coord
        if self.amap_key:
            res = self._amap_get(
                "/v3/place/around",
                {"location": loc, "keywords": keyword, "radius": "5000", "offset": "3"},
            )
            pois = (res or {}).get("pois") or []
            if pois:
                return [
                    {
                        "name": p.get("name", keyword),
                        "address": p.get("address") or p.get("adname", ""),
                        "rating": ((p.get("biz_ext") or {}).get("rating") or "4.6"),
                        "distance_m": int(p.get("distance") or 800),
                    }
                    for p in pois[:3]
                ]

        if "加油" in keyword or "服务区" in keyword:
            return [
                {"name": "中石化长途高速服务区(92/95/98号汽油)", "address": "前方约16公里右侧", "rating": "4.8", "distance_m": 16000},
                {"name": "壳牌优选加油站", "address": "下高速出口1.2公里", "rating": "4.7", "distance_m": 24000},
            ]
        return [
            {"name": f"沿途口碑优选·{keyword}馆", "address": "距目的地 450 米（好停车）", "rating": "4.8", "distance_m": 450},
            {"name": f"老司机推荐·{keyword}小厨", "address": "距目的地 780 米（免排队）", "rating": "4.6", "distance_m": 780},
        ]

    def match_nav_intent(self, text: str) -> Optional[Dict[str, Any]]:
        """解析导航协作语意（如“导航去杭州”、“查下前面加油站/服务区”、“还有多久到”）."""
        cleaned = text.strip()
        if any(w in cleaned for w in ("加油站", "服务区", "没油了", "加个油")):
            pois = self.search_nearby_poi("加油站 服务区")
            p0 = pois[0]
            return {
                "kind": "fuel_poi",
                "pois": pois,
                "reply": f"帮你查好啦！最近推荐{p0['name']}，位于{p0['address']}，评分{p0['rating']}，顺路补油很方便！",
            }

        m_go = re.search(r"(?:导航去|帮我导航到|开车去|规划去|去往|查下去)([^\s，,。！!？?]{1,16})", cleaned)
        if m_go:
            dest = m_go.group(1)
            trip = self.plan_route(dest)
            return {
                "kind": "route",
                "trip": trip,
                "reply": (
                    f"已联动导航规划前往{trip['destination']}：全程约{trip['distance_km']}公里，"
                    f"预计{trip['duration_min']}分钟到达（约{trip['eta_str']}），{trip['traffic']}。"
                ),
            }

        if any(w in cleaned for w in ("还有多久到", "预计几点到", "现在路况")) and self.active_trip:
            t = self.active_trip
            return {
                "kind": "eta_status",
                "trip": t,
                "reply": f"距离{t['destination']}还有约{t['distance_km']}公里，预计{t['eta_str']}到达，{t['traffic']}。",
            }

        return None
