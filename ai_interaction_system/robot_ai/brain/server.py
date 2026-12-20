"""燃油车 AI 行动副驾核心 HTTP 网关服务（零第三方依赖：既可直跑在松果 CAM，也可部署于华硕 GX10 私有超算）."""

from __future__ import annotations

import base64
import json
import logging
import re
import shutil
import socket
import subprocess
import threading
import urllib.parse
from http import HTTPStatus
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any, Dict, Optional

from robot_ai.brain.fsm import InteractionOrchestrator
from robot_ai.pinecone.harness_bridge import (
    build_o5_custom_http_tools,
    handle_o5_tool_call,
    proxy_openai_chat_completions,
)

logger = logging.getLogger(__name__)


class GX10BrainServer:
    """多线程 AI 交互网关服务（交互、后置看前路、远距突发路障、类 Muse 代理、下车清单、导航、账号热切换与手账）."""

    def __init__(
        self,
        orchestrator: InteractionOrchestrator,
        host: str = "0.0.0.0",
        port: int = 8080,
    ) -> None:
        self.orchestrator = orchestrator
        self.host = host
        self.port = port
        self._httpd: Optional[ThreadingHTTPServer] = None
        self._thread: Optional[threading.Thread] = None
        self._speaker_volume_pct: int = 80
        self.orchestrator.set_volume_callback(self._set_hw_speaker_volume)

    def _discover_network_links(self) -> Dict[str, Any]:
        """枚举本机 USB 网卡 (如 10.33.59.1) 与 Wi-Fi/局域网 IPv4，便于控制台展示直连通道."""
        ips: list[str] = []
        try:
            out = subprocess.check_output(["ip", "-4", "addr", "show"], text=True, timeout=1.5)
            for m in re.finditer(r"inet\s+(\d+\.\d+\.\d+\.\d+)/", out):
                ip = m.group(1)
                if not ip.startswith("127.") and ip not in ips:
                    ips.append(ip)
        except Exception:
            try:
                s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
                s.connect(("8.8.8.8", 80))
                ip = s.getsockname()[0]
                s.close()
                if ip and not ip.startswith("127."):
                    ips.append(ip)
            except Exception:
                pass
        usb_ips = [ip for ip in ips if ip.startswith("10.33.") or ip.startswith("169.254.")]
        wifi_ips = [ip for ip in ips if ip not in usb_ips]
        return {"all_ips": ips, "usb_ips": usb_ips, "wifi_ips": wifi_ips}

    def _set_hw_speaker_volume(self, pct: int) -> int:
        pct = max(0, min(100, int(pct)))
        self._speaker_volume_pct = pct
        if shutil.which("amixer"):
            tx_dig = int(round(pct * 0.42))
            for args in (
                ["DAC MUTE", "on" if pct <= 0 else "off"],
                ["TX LEFT ANA GAIN", "49"],
                ["TX RIGHT ANA GAIN", "49"],
                ["TX LEFT DIG GAIN", str(tx_dig)],
                ["TX RIGHT DIG GAIN", str(tx_dig)],
            ):
                try:
                    subprocess.run(
                        ["amixer", "-c", "0", "sset", *args],
                        stdout=subprocess.DEVNULL,
                        stderr=subprocess.DEVNULL,
                        timeout=1.5,
                        check=False,
                    )
                except Exception:
                    pass
        return pct

    def _make_handler(self) -> type[BaseHTTPRequestHandler]:
        orch = self.orchestrator
        srv = self

        class Handler(BaseHTTPRequestHandler):
            def log_message(self, fmt: str, *args: Any) -> None:
                logger.debug("Brain HTTP: " + fmt, *args)

            def _send_json(self, payload: Dict[str, Any], status: int = HTTPStatus.OK) -> None:
                raw = json.dumps(payload, ensure_ascii=False).encode("utf-8")
                self.send_response(status)
                self.send_header("Content-Type", "application/json; charset=utf-8")
                self.send_header("Content-Length", str(len(raw)))
                self.send_header("Access-Control-Allow-Origin", "*")
                self.send_header("Access-Control-Allow-Headers", "Content-Type")
                self.send_header("Access-Control-Allow-Methods", "GET, POST, OPTIONS")
                self.end_headers()
                self.wfile.write(raw)

            def _send_bytes(
                self, raw: bytes, content_type: str, status: int = HTTPStatus.OK
            ) -> None:
                self.send_response(status)
                self.send_header("Content-Type", content_type)
                self.send_header("Content-Length", str(len(raw)))
                self.send_header("Cache-Control", "no-store, no-cache, must-revalidate, max-age=0")
                self.send_header("Access-Control-Allow-Origin", "*")
                self.end_headers()
                self.wfile.write(raw)

            def _read_json(self) -> Dict[str, Any]:
                length = int(self.headers.get("Content-Length", "0"))
                if length <= 0:
                    return {}
                raw = self.rfile.read(length).decode("utf-8")
                return json.loads(raw) if raw else {}

            def do_OPTIONS(self) -> None:  # noqa: N802
                self.send_response(HTTPStatus.NO_CONTENT)
                self.send_header("Access-Control-Allow-Origin", "*")
                self.send_header("Access-Control-Allow-Headers", "Content-Type")
                self.send_header("Access-Control-Allow-Methods", "GET, POST, OPTIONS")
                self.end_headers()

            def do_GET(self) -> None:  # noqa: N802
                parsed = urllib.parse.urlparse(self.path)
                path = parsed.path
                query = urllib.parse.parse_qs(parsed.query)

                if path in ("/health", "/api/v1/state"):
                    self._send_json(orch.get_status_snapshot())
                    return
                if path == "/api/v1/settings":
                    self._send_json(orch.get_settings_payload())
                    return
                if path == "/api/v1/reminders":
                    self._send_json(orch.reminders.get_state())
                    return
                if path == "/api/v1/wake_words":
                    self._send_json(orch.wake_words.get_state())
                    return
                if path == "/api/v1/hardware/volume":
                    self._send_json({"ok": True, "volume": srv._speaker_volume_pct})
                    return
                if path == "/api/v1/hazard/patrol":
                    self._send_json(orch.get_hazard_patrol_state())
                    return
                if path == "/api/v1/voice_emotion":
                    self._send_json(orch.get_voice_emotion_status())
                    return
                if path == "/api/v1/modes":
                    self._send_json(orch.get_scenario_modes_payload())
                    return
                if path == "/api/v1/dashcam/state":
                    self._send_json(orch.dashcam.get_state())
                    return
                if path.startswith("/api/v1/dashcam/thumb/"):
                    fname = path.split("/api/v1/dashcam/thumb/", 1)[1]
                    tp = orch.dashcam.get_thumb_path(fname)
                    if tp is not None:
                        self._send_bytes(tp.read_bytes(), "image/jpeg")
                        return
                    self._send_json({"ok": False, "error": "thumb_not_found"}, HTTPStatus.NOT_FOUND)
                    return
                if path.startswith("/api/v1/dashcam/play/"):
                    cid = path.split("/api/v1/dashcam/play/", 1)[1].strip("/")
                    self.send_response(HTTPStatus.OK)
                    self.send_header("Content-Type", "multipart/x-mixed-replace; boundary=frame")
                    self.send_header("Cache-Control", "no-store, no-cache, must-revalidate, max-age=0")
                    self.send_header("Access-Control-Allow-Origin", "*")
                    self.end_headers()
                    try:
                        for jpg in orch.dashcam.iter_clip_replay_frames(cid):
                            hdr = (
                                b"--frame\r\n"
                                b"Content-Type: image/jpeg\r\n"
                                + f"Content-Length: {len(jpg)}\r\n\r\n".encode("ascii")
                            )
                            self.wfile.write(hdr)
                            self.wfile.write(jpg)
                            self.wfile.write(b"\r\n")
                            self.wfile.flush()
                    except (BrokenPipeError, ConnectionResetError, OSError):
                        pass
                    return
                if path.startswith("/api/v1/dashcam/download/"):
                    cid = path.split("/api/v1/dashcam/download/", 1)[1].strip("/")
                    fp = orch.dashcam.get_download_file(cid)
                    if fp is not None:
                        raw = fp.read_bytes()
                        ctype = "video/mp4" if fp.suffix == ".mp4" else "application/octet-stream"
                        self.send_response(HTTPStatus.OK)
                        self.send_header("Content-Type", ctype)
                        self.send_header("Content-Length", str(len(raw)))
                        self.send_header("Content-Disposition", f'attachment; filename="{fp.name}"')
                        self.send_header("Access-Control-Allow-Origin", "*")
                        self.end_headers()
                        self.wfile.write(raw)
                        return
                    self._send_json({"ok": False, "error": "clip_not_found"}, HTTPStatus.NOT_FOUND)
                    return
                if path == "/api/v1/camera/info":
                    self._send_json(
                        {
                            **orch.get_hazard_patrol_state(),
                            "network": srv._discover_network_links(),
                        }
                    )
                    return
                if path == "/api/v1/camera/stream":
                    fps_q = float(query.get("fps", ["15"])[0])
                    if orch.remote_camera_url.strip():
                        # 若配置了远程松果相机源，则直接转发远程 MJPEG 流
                        remote = orch.remote_camera_url.strip().rstrip("/")
                        if not remote.endswith("/api/v1/camera/stream"):
                            remote = f"{remote}/api/v1/camera/stream?fps={fps_q}"
                        try:
                            from robot_ai.net_utils import urlopen_smart

                            with urlopen_smart(remote, timeout=15.0) as rr:
                                self.send_response(HTTPStatus.OK)
                                self.send_header(
                                    "Content-Type",
                                    rr.headers.get("Content-Type", "multipart/x-mixed-replace; boundary=frame"),
                                )
                                self.send_header("Cache-Control", "no-store, no-cache, must-revalidate, max-age=0")
                                self.send_header("Access-Control-Allow-Origin", "*")
                                self.end_headers()
                                while True:
                                    chunk = rr.read(8192)
                                    if not chunk:
                                        break
                                    self.wfile.write(chunk)
                                    self.wfile.flush()
                        except (BrokenPipeError, ConnectionResetError):
                            pass
                        except Exception as exc:
                            logger.debug("远程相机流转发结束: %s", exc)
                        return

                    if orch.camera_stream_fn is None:
                        # 兜底：无流函数时用单帧抓拍按 ~6fps 推送
                        def _fallback_iter():
                            import time as _t

                            while True:
                                jpg = orch.capture_live_preview_jpeg()
                                if jpg:
                                    yield jpg
                                _t.sleep(0.18)

                        frame_iter = _fallback_iter()
                    else:
                        frame_iter = orch.camera_stream_fn(fps_q)

                    self.send_response(HTTPStatus.OK)
                    self.send_header("Content-Type", "multipart/x-mixed-replace; boundary=frame")
                    self.send_header("Cache-Control", "no-store, no-cache, must-revalidate, max-age=0")
                    self.send_header("Pragma", "no-cache")
                    self.send_header("Access-Control-Allow-Origin", "*")
                    self.end_headers()
                    try:
                        for jpg in frame_iter:
                            if not jpg:
                                continue
                            hdr = (
                                b"--frame\r\n"
                                b"Content-Type: image/jpeg\r\n"
                                + f"Content-Length: {len(jpg)}\r\n\r\n".encode("ascii")
                            )
                            self.wfile.write(hdr)
                            self.wfile.write(jpg)
                            self.wfile.write(b"\r\n")
                            self.wfile.flush()
                    except (BrokenPipeError, ConnectionResetError, OSError):
                        pass
                    return
                if path == "/api/v1/camera/preview":
                    jpeg = orch.capture_live_preview_jpeg()
                    if jpeg:
                        self._send_bytes(jpeg, "image/jpeg")
                        return
                    self._send_json({"ok": False, "error": "camera_unavailable"}, HTTPStatus.NOT_FOUND)
                    return
                if path == "/api/v1/muse":
                    self._send_json({"ok": True, **orch.muse.get_state()})
                    return
                if path == "/api/v1/mcp/state":
                    self._send_json(orch.mcp_hub.get_state())
                    return
                if path == "/api/v1/weather":
                    city = query.get("city", [""])[0]
                    w = orch.weather.query_weather(
                        city or (orch.nav.active_trip or {}).get("destination") or orch.nav.origin_city
                    )
                    orch.last_weather = w
                    self._send_json(w)
                    return
                if path == "/api/v1/timers":
                    self._send_json(orch.get_timers_state())
                    return
                if path == "/api/v1/harness/tools":
                    self._send_json({"ok": True, "http": build_o5_custom_http_tools()})
                    return
                if path == "/api/v1/media/photos":
                    try:
                        lim = int(query.get("limit", ["60"])[0])
                    except (TypeError, ValueError):
                        lim = 60
                    photos = orch.list_saved_photos(limit=lim)
                    self._send_json(
                        {
                            "ok": True,
                            "photos": photos,
                            "count": len(photos),
                            "storage_dirs": {
                                "photos": str(orch.journal.snapshot_dir),
                                "dashcam": str(orch.dashcam.save_dir),
                            },
                            "dashcam_clips": orch.dashcam.get_state().get("clips", []),
                        }
                    )
                    return
                if path.startswith("/api/v1/media/download/photo/"):
                    raw_name = urllib.parse.unquote(path.split("/api/v1/media/download/photo/", 1)[1])
                    if (
                        not raw_name
                        or "/" in raw_name
                        or "\\" in raw_name
                        or ".." in raw_name
                        or Path(raw_name).name != raw_name
                    ):
                        self._send_json({"ok": False, "error": "invalid_filename"}, HTTPStatus.BAD_REQUEST)
                        return
                    snap_path = orch.journal.get_snapshot_path(raw_name)
                    if snap_path is not None and snap_path.resolve().parent == orch.journal.snapshot_dir.resolve():
                        raw = snap_path.read_bytes()
                        self.send_response(HTTPStatus.OK)
                        self.send_header("Content-Type", "image/jpeg")
                        self.send_header("Content-Length", str(len(raw)))
                        self.send_header("Content-Disposition", f'attachment; filename="{snap_path.name}"')
                        self.send_header("Cache-Control", "no-store, no-cache, must-revalidate, max-age=0")
                        self.send_header("Access-Control-Allow-Origin", "*")
                        self.end_headers()
                        self.wfile.write(raw)
                        return
                    self._send_json({"ok": False, "error": "photo_not_found"}, HTTPStatus.NOT_FOUND)
                    return
                if path == "/api/v1/media/export_zip":
                    zip_raw = orch.build_media_export_zip()
                    self.send_response(HTTPStatus.OK)
                    self.send_header("Content-Type", "application/zip")
                    self.send_header("Content-Length", str(len(zip_raw)))
                    self.send_header(
                        "Content-Disposition", 'attachment; filename="starcone_media_export.zip"'
                    )
                    self.send_header("Cache-Control", "no-store, no-cache, must-revalidate, max-age=0")
                    self.send_header("Access-Control-Allow-Origin", "*")
                    self.end_headers()
                    self.wfile.write(zip_raw)
                    return
                if path == "/api/v1/journal":
                    self._send_json(orch.journal.get_payload())
                    return
                if path == "/api/v1/audio/latest":
                    since_id = int(query.get("since_id", ["0"])[0])
                    self._send_json(orch.get_latest_audio(since_id=since_id))
                    return
                if path.startswith("/api/v1/snapshots/"):
                    fname = path.split("/api/v1/snapshots/", 1)[1]
                    snap_path = orch.journal.get_snapshot_path(fname)
                    if snap_path is not None:
                        self._send_bytes(snap_path.read_bytes(), "image/jpeg")
                        return
                    self._send_json({"ok": False, "error": "snapshot_not_found"}, HTTPStatus.NOT_FOUND)
                    return

                self._send_json({"ok": False, "error": "not_found"}, status=HTTPStatus.NOT_FOUND)

            def do_POST(self) -> None:  # noqa: N802
                parsed = urllib.parse.urlparse(self.path)
                path = parsed.path

                if path == "/api/v1/voice_emotion/analyze":
                    query = urllib.parse.parse_qs(parsed.query)
                    ctype = (self.headers.get("Content-Type") or "").lower()
                    length = int(self.headers.get("Content-Length", "0"))
                    raw_body = self.rfile.read(length) if length > 0 else b""
                    engine_opt: Optional[str] = query.get("engine", [None])[0]
                    speak_opt: Optional[bool] = None
                    if "speak" in query:
                        speak_opt = str(query["speak"][0]).lower() not in ("0", "false", "no")
                    if "audio/" in ctype or "application/octet-stream" in ctype or raw_body[:4] == b"RIFF":
                        wav_bytes = raw_body
                    else:
                        try:
                            jbody = json.loads(raw_body.decode("utf-8")) if raw_body else {}
                        except (UnicodeDecodeError, json.JSONDecodeError):
                            self._send_json(
                                {"ok": False, "error": "invalid_json"},
                                status=HTTPStatus.BAD_REQUEST,
                            )
                            return
                        b64_str = str(jbody.get("wav_base64") or jbody.get("audio_base64") or "")
                        if "," in b64_str and b64_str.startswith("data:"):
                            b64_str = b64_str.split(",", 1)[1]
                        try:
                            wav_bytes = base64.b64decode(b64_str) if b64_str else b""
                        except Exception:
                            self._send_json(
                                {"ok": False, "error": "invalid_base64"},
                                status=HTTPStatus.BAD_REQUEST,
                            )
                            return
                        if jbody.get("engine") is not None:
                            engine_opt = str(jbody.get("engine"))
                        if jbody.get("speak") is not None:
                            speak_opt = bool(jbody.get("speak"))
                    self._send_json(
                        orch.analyze_voice_emotion_wav(
                            wav_bytes=wav_bytes,
                            engine=engine_opt,
                            speak=speak_opt,
                        )
                    )
                    return

                try:
                    body = self._read_json()
                except json.JSONDecodeError:
                    self._send_json(
                        {"ok": False, "error": "invalid_json"},
                        status=HTTPStatus.BAD_REQUEST,
                    )
                    return

                synth = bool(body.get("synthesize_audio", True))

                if path == "/api/v1/interact/wake":
                    self._send_json(
                        orch.handle_wake(
                            trigger=str(body.get("trigger", "voice")),
                            synthesize_audio=synth,
                        )
                    )
                    return

                if path == "/api/v1/interact/text":
                    img_b64 = str(body.get("image_base64", ""))
                    img_bytes = base64.b64decode(img_b64) if img_b64 else None
                    self._send_json(
                        orch.handle_user_text(
                            text=str(body.get("text", "")),
                            synthesize_audio=synth,
                            image_bytes=img_bytes,
                        )
                    )
                    return

                if path == "/api/v1/interact/vision":
                    img_b64 = str(body.get("image_base64", ""))
                    img_bytes = base64.b64decode(img_b64) if img_b64 else None
                    self._send_json(
                        orch.handle_vision_query(
                            prompt=str(body.get("prompt", "请帮我看看车头前方画面里有什么")),
                            image_bytes=img_bytes,
                            save_snapshot=bool(body.get("save_snapshot", True)),
                            synthesize_audio=synth,
                        )
                    )
                    return

                if path == "/api/v1/hazard/scan":
                    img_b64 = str(body.get("image_base64", ""))
                    img_bytes = base64.b64decode(img_b64) if img_b64 else None
                    sim = body.get("simulated_hazard")
                    self._send_json(
                        orch.scan_distant_hazard(
                            image_bytes=img_bytes,
                            simulated_hazard=str(sim) if sim else None,
                            synthesize_audio=synth,
                        )
                    )
                    return

                if path == "/api/v1/interact/voice":
                    wav_b64 = str(body.get("audio_base64", ""))
                    wav_bytes = base64.b64decode(wav_b64) if wav_b64 else b""
                    img_b64 = str(body.get("image_base64", ""))
                    img_bytes = base64.b64decode(img_b64) if img_b64 else None
                    self._send_json(
                        orch.handle_voice_wav(
                            wav_bytes=wav_bytes,
                            fallback_text=str(body.get("fallback_text", "")),
                            synthesize_audio=synth,
                            image_bytes=img_bytes,
                        )
                    )
                    return

                if path == "/api/v1/interact/playback_done":
                    self._send_json(orch.notify_playback_done())
                    return

                if path == "/api/v1/sensor/event":
                    res = orch.handle_sensor_message(body, synthesize_audio=synth)
                    self._send_json(res if res is not None else {"ok": True, "triggered": False})
                    return

                if path == "/api/v1/parking/engine_off":
                    self._send_json(
                        orch.handle_engine_off(
                            trigger=str(body.get("trigger", "api")),
                            synthesize_audio=synth,
                        )
                    )
                    return

                if path == "/api/v1/reminders":
                    action = str(body.get("action", "update_permanent"))
                    if action == "add_temp":
                        orch.reminders.add_temp_item(
                            name=str(body.get("name", "")),
                            location=str(body.get("location", "")),
                            source="manual_ui",
                        )
                        self._send_json(orch.reminders.get_state())
                    elif action == "add_todo":
                        orch.reminders.add_todo(text=str(body.get("text", "")))
                        self._send_json(orch.reminders.get_state())
                    elif action == "toggle_todo":
                        self._send_json(
                            orch.reminders.toggle_todo(str(body.get("id", "")), body.get("done"))
                        )
                    elif action == "delete":
                        self._send_json(orch.reminders.delete_item(str(body.get("id", ""))))
                    else:
                        self._send_json(
                            orch.reminders.update_permanent_items(
                                items=body.get("permanent_items"),
                                remind_style=body.get("remind_style"),
                            )
                        )
                    return

                if path == "/api/v1/muse/approve":
                    self._send_json(
                        orch.approve_muse_task(
                            method=str(body.get("method", "manual_ui")),
                            synthesize_audio=synth,
                        )
                    )
                    return

                if path == "/api/v1/muse/cancel":
                    self._send_json(orch.cancel_muse_task(synthesize_audio=synth))
                    return

                if path == "/api/v1/mcp/servers":
                    self._send_json(orch.mcp_hub.upsert_mcp_server(body))
                    return

                if path == "/api/v1/mcp/servers/delete":
                    self._send_json(orch.mcp_hub.delete_mcp_server(str(body.get("id", ""))))
                    return

                if path == "/api/v1/mcp/servers/test":
                    self._send_json(orch.mcp_hub.test_and_discover_mcp(str(body.get("id", ""))))
                    return

                if path == "/api/v1/mcp/call":
                    sid = str(body.get("server_id", ""))
                    tname = str(body.get("tool_name", ""))
                    targs = body.get("arguments") if isinstance(body.get("arguments"), dict) else {}
                    if bool(body.get("direct", True)):
                        self._send_json(orch.mcp_hub.call_mcp_tool(sid, tname, targs))
                    else:
                        draft = orch.muse.draft_direct_mcp_task(
                            server_id=sid,
                            tool_name=tname,
                            arguments=targs,
                            title=str(body.get("title", "")),
                            server_name=str(body.get("server_name", "")),
                        )
                        self._send_json({"ok": True, "muse_task": draft, "ui_state": orch.ui_frame.to_dict()})
                    return

                if path == "/api/v1/mcp/channels":
                    self._send_json(orch.mcp_hub.upsert_robot_channel(body))
                    return

                if path == "/api/v1/mcp/channels/delete":
                    self._send_json(orch.mcp_hub.delete_robot_channel(str(body.get("id", ""))))
                    return

                if path == "/api/v1/mcp/channels/test":
                    self._send_json(orch.mcp_hub.test_robot_channel(str(body.get("id", ""))))
                    return

                if path == "/api/v1/timers":
                    tm = orch.schedule_timer(
                        delay_sec=float(body.get("delay_sec", 60)),
                        message=str(body.get("message", "服务区休息提醒")),
                    )
                    self._send_json({"ok": True, "timer": tm, **orch.get_timers_state()})
                    return

                if path == "/api/v1/nav/route":
                    trip = orch.nav.plan_route(str(body.get("destination", "目的地")))
                    self._send_json(trip)
                    return

                if path == "/api/v1/demo/trigger":
                    scene = str(body.get("scene", "intro"))
                    self._send_json(orch.trigger_demo_scene(scene, synthesize_audio=synth))
                    return

                if path == "/api/v1/skin":
                    self._send_json(
                        orch.set_skin(str(body.get("skin", "tuanzi")), synthesize_audio=synth)
                    )
                    return

                if path == "/api/v1/moku":
                    self._send_json(orch.trigger_moku(synthesize_audio=synth))
                    return

                if path == "/api/v1/moku/exit":
                    self._send_json(orch.exit_moku(synthesize_audio=synth))
                    return

                if path == "/api/v1/hazard/clear":
                    self._send_json(orch.clear_hazard())
                    return

                if path == "/api/v1/hazard/patrol":
                    self._send_json(
                        orch.set_hazard_patrol(
                            enabled=bool(body.get("enabled", False)),
                            interval_sec=body.get("interval_sec"),
                        )
                    )
                    return

                if path == "/api/v1/voice_emotion/config":
                    persist = bool(body.get("persist", True))
                    self._send_json(orch.update_voice_emotion_config(body, persist=persist))
                    return

                if path == "/api/v1/voice_emotion/demo":
                    sample = str(body.get("sample", "angry_stress"))
                    engine_opt = str(body["engine"]) if body.get("engine") is not None else None
                    speak_opt = bool(body["speak"]) if body.get("speak") is not None else None
                    self._send_json(
                        orch.run_voice_emotion_demo(
                            sample=sample,
                            engine=engine_opt,
                            speak=speak_opt,
                        )
                    )
                    return

                if path == "/api/v1/voice_emotion/mic_scan":
                    dur = float(body.get("duration_sec", 3.0))
                    engine_opt = str(body["engine"]) if body.get("engine") is not None else None
                    speak_opt = bool(body["speak"]) if body.get("speak") is not None else None
                    self._send_json(
                        orch.run_voice_emotion_board_mic(
                            duration_sec=dur,
                            engine=engine_opt,
                            speak=speak_opt,
                        )
                    )
                    return

                if path == "/api/v1/camera/source":
                    self._send_json(
                        orch.set_remote_camera_source(str(body.get("remote_camera_url", "")))
                    )
                    return

                if path == "/api/v1/dashcam/start":
                    self._send_json(
                        orch.dashcam.start(
                            segment_sec=body.get("segment_sec"),
                            fps=body.get("fps"),
                        )
                    )
                    return

                if path == "/api/v1/dashcam/stop":
                    self._send_json(orch.dashcam.stop())
                    return

                if path == "/api/v1/dashcam/lock":
                    cid = str(body.get("clip_id", "")).strip()
                    reason = str(body.get("reason", "手动紧急锁定"))
                    if cid:
                        self._send_json(
                            orch.dashcam.toggle_clip_lock(cid, locked=body.get("locked"), reason=reason)
                        )
                    else:
                        self._send_json(orch.dashcam.lock_current(reason=reason))
                    return

                if path == "/api/v1/dashcam/delete":
                    self._send_json(orch.dashcam.delete_clip(str(body.get("clip_id", ""))))
                    return

                if path == "/api/v1/mode":
                    self._send_json(
                        orch.apply_scenario_mode(
                            mode_id=str(body.get("mode", "demo_booth")),
                            synthesize_audio=bool(body.get("synthesize_audio", False)),
                        )
                    )
                    return

                if path == "/api/v1/drowsy":
                    self._send_json(orch.trigger_drowsy(synthesize_audio=synth))
                    return

                if path == "/api/v1/wake_words":
                    self._send_json(orch.wake_words.update(body))
                    return

                if path == "/api/v1/wake_words/action":
                    self._send_json(orch.wake_words.request_manual_action(str(body.get("action", "wake"))))
                    return

                if path == "/api/v1/wake_words/runtime":
                    self._send_json(orch.wake_words.report_runtime(body))
                    return

                if path == "/api/v1/hardware/volume":
                    vol = srv._set_hw_speaker_volume(int(body.get("volume", srv._speaker_volume_pct)))
                    self._send_json({"ok": True, "volume": vol})
                    return

                if path == "/api/v1/system/exit_to_launcher":
                    restore_sh = Path("/root/starcone/scripts/restore_launcher.sh")
                    if not restore_sh.exists():
                        self._send_json(
                            {
                                "ok": True,
                                "simulated": True,
                                "message": "当前非松果板端环境（模拟返回原厂桌面）",
                            }
                        )
                        return

                    def _trigger_restore() -> None:
                        import shutil
                        import time as _t

                        _t.sleep(0.35)
                        sd = shutil.which("systemd-run")
                        if sd:
                            subprocess.run(
                                [
                                    sd,
                                    "--no-block",
                                    "--collect",
                                    "-p",
                                    "KillMode=none",
                                    f"--unit=starcone-exit-{int(_t.time())}",
                                    "/bin/bash",
                                    str(restore_sh),
                                ],
                                stdout=subprocess.DEVNULL,
                                stderr=subprocess.DEVNULL,
                                check=False,
                            )
                        else:
                            subprocess.Popen(
                                ["/bin/bash", str(restore_sh)],
                                stdout=subprocess.DEVNULL,
                                stderr=subprocess.DEVNULL,
                                stdin=subprocess.DEVNULL,
                                start_new_session=True,
                                close_fds=True,
                            )

                    threading.Thread(target=_trigger_restore, daemon=True).start()
                    self._send_json(
                        {
                            "ok": True,
                            "simulated": False,
                            "message": "正在退出星果副驾，约 2 秒后恢复松果原厂开机桌面...",
                        }
                    )
                    return

                if path == "/api/v1/settings":
                    persist = bool(body.get("persist", True))
                    self._send_json(orch.update_settings(body, persist=persist))
                    return

                if path == "/api/v1/settings/test":
                    pid = str(body.get("provider_id", orch.llm_engine.active_provider))
                    self._send_json(orch.test_provider(pid))
                    return

                if path == "/api/v1/journal/photo":
                    self._send_json(
                        orch.capture_travel_photo(
                            caption=str(body.get("caption", "")),
                            source=str(body.get("source", "web")),
                        )
                    )
                    return

                if path == "/api/v1/journal/summarize":
                    self._send_json(orch.summarize_journal())
                    return

                if path.startswith("/api/v1/harness/tool/"):
                    tool_name = path.split("/api/v1/harness/tool/", 1)[1].strip("/")
                    self._send_json(handle_o5_tool_call(orch, tool_name, body))
                    return

                if path == "/v1/chat/completions":
                    self._send_json(proxy_openai_chat_completions(orch, body))
                    return

                self._send_json({"ok": False, "error": "not_found"}, status=HTTPStatus.NOT_FOUND)

        return Handler

    def start_background(self) -> int:
        self._httpd = ThreadingHTTPServer((self.host, self.port), self._make_handler())
        self.port = int(self._httpd.server_address[1])
        self._thread = threading.Thread(
            target=self._httpd.serve_forever,
            name="BrainGatewayServer",
            daemon=True,
        )
        self._thread.start()
        logger.info("AI 副驾核心网关已启动: http://%s:%d", self.host, self.port)
        return self.port

    def serve_forever(self) -> None:
        self._httpd = ThreadingHTTPServer((self.host, self.port), self._make_handler())
        self.port = int(self._httpd.server_address[1])
        logger.info("AI 副驾核心网关监听中: http://%s:%d", self.host, self.port)
        self._httpd.serve_forever()

    def stop(self) -> None:
        if self._httpd is not None:
            self._httpd.shutdown()
            self._httpd.server_close()
            self._httpd = None
