"""
代理引擎 - 子进程模式

用subprocess跑mitmdump，切换进程时直接kill子进程，
OS强制回收WinDivert内核句柄，彻底解决"Cannot spawn more than one local redirector"。

通信机制：
- 主进程 → addon：通过共享JSON文件传递 target_dice / mode
- addon → 主进程：通过stdout打印JSON行（日志+修改结果）
"""

import subprocess
import os
import sys
import json
import time
import threading
import signal
import re
from typing import Optional, Callable, List


WECHAT_PROCESS = 'WeChatAppEx.exe'
EMU_NET_PROCESS = 'VBoxNetNAT.exe'


def _run_subprocess(cmd, timeout=10):
    """subprocess.run 跨平台包装(Win 隐藏窗口)"""
    kwargs = {
        'capture_output': True,
        'text': True,
        'timeout': timeout,
    }
    if sys.platform == 'win32':
        kwargs['creationflags'] = 0x08000000  # CREATE_NO_WINDOW
    return subprocess.run(cmd, **kwargs)


def find_headless_processes() -> List[str]:
    """查找 Windows 上所有名字含 'headless' 的进程(MuMu 模拟器走 headless 模式的网络)
    返回去重后的进程名列表
    """
    try:
        result = _run_subprocess(['tasklist', '/FO', 'CSV', '/NH'], timeout=10)
        if result.returncode != 0:
            return []
        found = set()
        for line in result.stdout.strip().split('\n'):
            line = line.strip()
            if not line:
                continue
            parts = line.split(',')
            if len(parts) < 2:
                continue
            proc_name = parts[0].strip('"')
            if re.search('headless', proc_name, re.IGNORECASE) and proc_name.lower().endswith('.exe'):
                found.add(proc_name)
        return list(found)
    except Exception:
        return []


def find_emu_net_process() -> Optional[str]:
    """查找模拟器网络进程(VBoxNetNAT / qemu 等)"""
    emu_name = ''
    try:
        result = _run_subprocess(['tasklist', '/FO', 'CSV', '/NH'], timeout=10)
        if result.returncode != 0:
            return None
        for line in result.stdout.strip().split('\n'):
            line = line.strip()
            if not line:
                continue
            parts = line.split(',')
            if len(parts) < 2:
                continue
            proc_name = parts[0].strip('"')
            if emu_name and emu_name.lower() not in proc_name.lower():
                continue
            # 候选: VBoxNetNAT.exe / qemu-system-x86_64.exe / MuMuVMMHeadless.exe / MEmuHeadless.exe
            if re.search(r'(VBoxNetNAT|qemu|headless|mumu|memuvm)', proc_name, re.IGNORECASE):
                return proc_name
        return None
    except Exception:
        return None


def detect_emu_network_process() -> List[str]:
    """智能识别当前用的模拟器是哪个(返回可能的网络进程列表)
    """
    try:
        result = _run_subprocess(['tasklist', '/FO', 'CSV', '/NH'], timeout=10)
        if result.returncode != 0:
            return []
        found = []
        for line in result.stdout.strip().split('\n'):
            line = line.strip()
            if not line:
                continue
            parts = line.split(',')
            if len(parts) < 2:
                continue
            proc_name = parts[0].strip('"')
            # 模拟器网络相关
            if re.search(r'(VBoxNetNAT|qemu-system|headless|mumu|memuvm|nemuheadless|AndroidEmulator)', proc_name, re.IGNORECASE):
                found.append(proc_name)
        return found
    except Exception:
        return []


class ProxyEngine:
    """mitmproxy + WinDivert 代理引擎(子进程模式)

    Usage:
        engine = ProxyEngine(target_process='WeChatAppEx.exe', proxy_port=8899)
        engine.start()
        # ... 通讯通过 stdout/stderr ...
        engine.stop()
    """

    def __init__(self,
                 target_process: str = WECHAT_PROCESS,
                 proxy_port: int = 8899,
                 on_message: Optional[Callable[[str, dict], None]] = None,
                 mode: str = 'K',
                 target_dice: Optional[int] = None):
        """初始化代理引擎

        mode 内部代号:
          K / R / D / J -> 微信 (WeChatAppEx.exe)
          Q -> 模拟器 (VBoxNetNAT / qemu / mumu / memuvm)
        """
        self._target_process = target_process
        self._proxy_port = proxy_port
        self._on_message = on_message
        self._mode = mode
        self._target_dice = target_dice
        self._proc: Optional[subprocess.Popen] = None
        self._stdout_thread: Optional[threading.Thread] = None
        self._state_file = os.path.join(os.path.expanduser('~'), '.mitmproxy', 'dice_state.json')

    def target_process(self) -> str:
        return self._target_process

    def set_ws_callback(self, callback: Callable[[str, dict], None]):
        """设置 WebSocket 回调(主进程给 addon 推消息用,目前未用)"""
        self._on_message = callback

    def write_state(self, target_dice=None, mode=None):
        """把当前 target_dice + mode 写到共享 JSON 文件"""
        os.makedirs(os.path.dirname(self._state_file), exist_ok=True)
        try:
            with open(self._state_file, 'w') as f:
                json.dump({
                    'target_dice': target_dice if target_dice is not None else self._target_dice,
                    'mode': mode if mode is not None else self._mode,
                }, f)
        except Exception:
            pass

    def start(self):
        """启动 mitmdump 子进程(挂载 addon)"""
        self.write_state()

        # v2.6: PyInstaller onefile 模式下 addon 放在 _MEIPASS/proxy/addon_script.py
        # 开发模式: proxy/addon_script.py 相对 __file__
        # 打包模式: sys._MEIPASS/proxy/addon_script.py
        candidates = [
            os.path.join(os.path.dirname(os.path.abspath(__file__)), 'addon_script.py'),
        ]
        meipass = getattr(sys, '_MEIPASS', None)
        if meipass:
            candidates.append(os.path.join(meipass, 'proxy', 'addon_script.py'))
            candidates.append(os.path.join(meipass, 'addon_script.py'))
        # 保留原本的退路
        candidates.append(os.path.join(os.path.dirname(os.path.abspath(sys.executable)), 'proxy', 'addon_script.py'))
        candidates.append(os.path.join(os.path.dirname(__file__), '..', 'proxy', 'addon_script.py'))

        addon_path = None
        for c in candidates:
            if os.path.exists(c):
                addon_path = c
                break
        if addon_path is None:
            raise RuntimeError(
                f'proxy/addon_script.py 不存在,已测路径: {candidates}'
            )

        cmd = [
            sys.executable, '-m', 'mitmdump',
            '-s', addon_path,
            '-p', str(self._proxy_port),
            '--set', f'target_process={self._target_process}',
            '--set', f'state_file={self._state_file}',
            '--quiet',
        ]
        try:
            self._proc = subprocess.Popen(
                cmd,
                stdout=subprocess.PIPE,
                stderr=subprocess.STDOUT,
                stdin=subprocess.DEVNULL,
                creationflags=0x08000000 if sys.platform == 'win32' else 0,  # CREATE_NO_WINDOW
                text=True,
                bufsize=1,
            )
        except Exception as e:
            raise RuntimeError(f'启动 mitmdump 失败: {e}')

        # 启动 stdout 读取线程
        self._stdout_thread = threading.Thread(target=self._read_output, daemon=True)
        self._stdout_thread.start()

    def _read_output(self):
        """读子进程 stdout,解析 JSON 行回调"""
        if not self._proc or not self._proc.stdout:
            return
        try:
            for line in self._proc.stdout:
                line = line.rstrip()
                if not line:
                    continue
                # 尝试解析 JSON(以 { 开头的)
                if line.startswith('{'):
                    try:
                        msg = json.loads(line)
                        self._handle_addon_message(msg)
                        continue
                    except json.JSONDecodeError:
                        pass
                # 普通日志
                if self._on_message:
                    self._on_message('log', {'text': line})
        except Exception:
            pass

    def _handle_addon_message(self, msg: dict):
        """处理 addon 推过来的 JSON 消息"""
        msg_type = msg.get('type', '')
        if self._on_message:
            self._on_message(msg_type, msg)

    def stop(self):
        """停止子进程"""
        if self._proc and self._proc.poll() is None:
            try:
                if sys.platform == 'win32':
                    self._proc.send_signal(signal.CTRL_BREAK_EVENT)
                else:
                    self._proc.send_signal(signal.SIGTERM)
                try:
                    self._proc.wait(timeout=3)
                except subprocess.TimeoutExpired:
                    self._proc.kill()
                    self._proc.wait(timeout=2)
            except Exception:
                try:
                    self._proc.kill()
                except Exception:
                    pass
        self._proc = None
        self._stdout_thread = None

    def is_running(self) -> bool:
        """子进程是否在跑"""
        return self._proc is not None and self._proc.poll() is None