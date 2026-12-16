"""ESP32-S3 物理通信抽象层：支持 UART 串口（115200 JSON Lines）、局域网 TCP Socket 及内存虚拟仿真器无缝切换."""

from __future__ import annotations

import json
import logging
import socket
import threading
from abc import ABC, abstractmethod
from typing import Any, Callable, Dict, Optional

from robot_ai.hardware.esp32_simulator import VirtualEsp32Device
from robot_ai.protocol.schemas import Esp32CommandFrame

logger = logging.getLogger(__name__)


class BaseEsp32Transport(ABC):
    """ESP32-S3 通信传输抽象基类."""

    @abstractmethod
    def send_frame(self, frame: Esp32CommandFrame) -> Dict[str, Any]:
        """发送标准控制帧并返回下位机 ACK 或发送状态."""

    @abstractmethod
    def close(self) -> None:
        """关闭底层连接资源."""


class SimulatedEsp32Transport(BaseEsp32Transport):
    """内置虚拟硬件传输层（开发联调与自动化测试默认模式）."""

    def __init__(self, on_sensor_msg: Optional[Callable[[Dict[str, Any]], None]] = None) -> None:
        self.device = VirtualEsp32Device(on_upstream_msg=on_sensor_msg)

    def send_frame(self, frame: Esp32CommandFrame) -> Dict[str, Any]:
        return self.device.process_json_line(frame.to_json_line())

    def get_simulator_state(self) -> Dict[str, Any]:
        return self.device.get_state()

    def close(self) -> None:
        pass


class SerialEsp32Transport(BaseEsp32Transport):
    """UART 串口 JSON Lines 传输层（适用于 GX10 USB 转串口或松果 CAM 板载 UART 直连 ESP32-S3）."""

    def __init__(
        self,
        port: str = "/dev/ttyUSB0",
        baudrate: int = 115200,
        timeout_sec: float = 0.5,
        on_sensor_msg: Optional[Callable[[Dict[str, Any]], None]] = None,
    ) -> None:
        import serial  # type: ignore

        self._lock = threading.Lock()
        self._running = True
        self._on_sensor_msg = on_sensor_msg
        self._last_ack: Optional[Dict[str, Any]] = None
        self._ser = serial.Serial(port=port, baudrate=baudrate, timeout=timeout_sec)
        logger.info("已打开 ESP32-S3 串口连接: %s @ %d", port, baudrate)

        self._reader_thread = threading.Thread(
            target=self._read_loop, name="Esp32SerialReader", daemon=True
        )
        self._reader_thread.start()

    def _read_loop(self) -> None:
        while self._running:
            try:
                raw_line = self._ser.readline()
                if not raw_line:
                    continue
                text = raw_line.decode("utf-8", errors="ignore").strip()
                if not text or not text.startswith("{"):
                    continue
                msg = json.loads(text)
                if msg.get("type") == "ack":
                    self._last_ack = msg
                elif self._on_sensor_msg is not None:
                    self._on_sensor_msg(msg)
            except Exception as exc:
                if self._running:
                    logger.debug("串口读取循环忽略异常: %s", exc)

    def send_frame(self, frame: Esp32CommandFrame) -> Dict[str, Any]:
        line_bytes = frame.to_json_line().encode("utf-8")
        with self._lock:
            self._ser.write(line_bytes)
            self._ser.flush()
        return {"ok": True, "transport": "serial", "seq": frame.seq}

    def close(self) -> None:
        self._running = False
        try:
            self._ser.close()
        except Exception:
            pass


class TcpEsp32Transport(BaseEsp32Transport):
    """局域网 Wi-Fi TCP JSON Lines 传输层（适用于 GX10 超算与 ESP32-S3 处于同一 Wi-Fi 热点无线通信）."""

    def __init__(
        self,
        host: str,
        port: int = 9000,
        timeout_sec: float = 1.5,
        on_sensor_msg: Optional[Callable[[Dict[str, Any]], None]] = None,
    ) -> None:
        self.host = host
        self.port = port
        self.timeout_sec = timeout_sec
        self._on_sensor_msg = on_sensor_msg
        self._lock = threading.Lock()
        self._sock: Optional[socket.socket] = None
        self._running = True
        self._connect()
        self._reader_thread = threading.Thread(
            target=self._read_loop, name="Esp32TcpReader", daemon=True
        )
        self._reader_thread.start()

    def _connect(self) -> None:
        try:
            sock = socket.create_connection((self.host, self.port), timeout=self.timeout_sec)
            sock.settimeout(0.5)
            self._sock = sock
            logger.info("已连接 ESP32-S3 局域网 TCP 节点: %s:%d", self.host, self.port)
        except OSError as exc:
            logger.warning("暂未连上 ESP32-S3 TCP (%s:%d): %s，将在发送时自动重连", self.host, self.port, exc)
            self._sock = None

    def _read_loop(self) -> None:
        buf = ""
        while self._running:
            if self._sock is None:
                threading.Event().wait(1.0)
                continue
            try:
                chunk = self._sock.recv(1024)
                if not chunk:
                    self._sock.close()
                    self._sock = None
                    continue
                buf += chunk.decode("utf-8", errors="ignore")
                while "\n" in buf:
                    line, buf = buf.split("\n", 1)
                    line = line.strip()
                    if line.startswith("{"):
                        msg = json.loads(line)
                        if msg.get("type") != "ack" and self._on_sensor_msg:
                            self._on_sensor_msg(msg)
            except socket.timeout:
                continue
            except Exception as exc:
                logger.debug("ESP32 TCP 读取重连: %s", exc)
                self._sock = None

    def send_frame(self, frame: Esp32CommandFrame) -> Dict[str, Any]:
        data = frame.to_json_line().encode("utf-8")
        with self._lock:
            if self._sock is None:
                self._connect()
            if self._sock is None:
                return {"ok": False, "transport": "tcp", "error": "esp32_unreachable"}
            try:
                self._sock.sendall(data)
                return {"ok": True, "transport": "tcp", "seq": frame.seq}
            except OSError as exc:
                self._sock = None
                return {"ok": False, "transport": "tcp", "error": str(exc)}

    def close(self) -> None:
        self._running = False
        if self._sock is not None:
            try:
                self._sock.close()
            except OSError:
                pass


def create_esp32_transport(
    cfg: Dict[str, Any],
    on_sensor_msg: Optional[Callable[[Dict[str, Any]], None]] = None,
) -> BaseEsp32Transport:
    """按配置创建对应的 ESP32-S3 硬件传输实例；若串口打开失败可安全降级到仿真器防止服务崩溃."""
    hw_cfg = cfg.get("hardware", {})
    mode = str(hw_cfg.get("esp32_transport", "simulator")).strip().lower()

    if mode == "serial":
        s_cfg = hw_cfg.get("serial", {})
        try:
            return SerialEsp32Transport(
                port=s_cfg.get("port", "/dev/ttyUSB0"),
                baudrate=int(s_cfg.get("baudrate", 115200)),
                timeout_sec=float(s_cfg.get("timeout_sec", 0.5)),
                on_sensor_msg=on_sensor_msg,
            )
        except Exception as exc:
            logger.error("打开串口失败 (%s)，自动降级为虚拟 ESP32 仿真器运行！", exc)
            return SimulatedEsp32Transport(on_sensor_msg=on_sensor_msg)

    if mode == "tcp":
        t_cfg = hw_cfg.get("tcp", {})
        return TcpEsp32Transport(
            host=t_cfg.get("host", "192.168.1.50"),
            port=int(t_cfg.get("port", 9000)),
            on_sensor_msg=on_sensor_msg,
        )

    return SimulatedEsp32Transport(on_sensor_msg=on_sensor_msg)
