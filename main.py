"""
飞行棋骰子工具 - 主入口

启动时不hook任何进程，等用户选模式后再启动子进程hook。
切换模式时kill子进程→OS回收WinDivert→起新子进程。
"""

import sys
import os
import subprocess
import time
import threading
import json
import shutil
from datetime import datetime
from typing import Optional

# GUI 模式无控制台时,重定向 stdout/stderr 到 devnull
# (避免 mitmproxy addon 子进程的双重输出)
if sys.stdout is None:
    sys.stdout = open(os.devnull, 'w')
if sys.stderr is None:
    sys.stderr = open(os.devnull, 'w')

# 把当前目录加进 sys.path(支持 PyInstaller 打包后的相对 import)
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from core.emu_cert import auto_setup_emulator_cert, find_adb, get_connected_devices, _run_cmd
from gui.main_window import DiceToolGUI
from proxy.divert_proxy import (
    ProxyEngine,
    find_headless_processes,
    find_emu_net_process,
    detect_emu_network_process,
    EMU_NET_PROCESS,
)

# 微信子进程名(WinDivert hook 目标)
WECHAT_PROCESS = 'WeChatAppEx.exe'

# 状态文件(记录当前骰子选择 + 模式)
STATE_FILE = os.path.join(
    os.path.expanduser('~'),
    '.mitmproxy',
    'dice_state.json',
)

# mitmproxy 端口
PROXY_PORT = 8899


def is_admin() -> bool:
    """检查当前进程是否以管理员身份运行(Win)"""
    try:
        import ctypes
        return bool(ctypes.windll.shell32.IsUserAnAdmin())
    except Exception:
        return False


def run_as_admin():
    """重新启动自己,带 UAC 提权 (PyInstaller 兼容版)

    ShellExecuteW 签名: (hwnd, lpOperation, lpFile, lpParameters, lpDirectory, nShowCmd)
    - PyInstaller --onefile: sys.executable == .exe, sys.argv[0] == .exe
      正确用法: ShellExecuteW(None, 'runas', exe_path, None, None, 1)
    - python 启动: sys.executable == python.exe, sys.argv[0] == script.py
      正确用法: ShellExecuteW(None, 'runas', python.exe, f'"{script}"', None, 1)

    死循环坑: 旧代码把 sys.executable 当 lpFile + script 当 lpParameters,
    PyInstaller 下变成 "用自己提权跑自己", 每次启动又非 admin 又调 run_as_admin
    -> 无限弹 UAC (父亲反馈的核心 bug)
    """
    import ctypes
    exe = os.path.abspath(sys.argv[0])
    if getattr(sys, 'frozen', False):
        # PyInstaller: 以 .exe 身份直接提权, 无参数
        lp_file = exe
        lp_params = None
    else:
        # python: 用 python 跑 script
        lp_file = sys.executable
        lp_params = f'"{exe}"'

    SW_SHOWNORMAL = 1
    rc = ctypes.windll.shell32.ShellExecuteW(
        None, 'runas', lp_file, lp_params, None, SW_SHOWNORMAL
    )
    # rc > 32 = 成功, rc == 5 = ERROR_ACCESS_DENIED (用户点取消)
    if rc <= 32:
        # 用户拒绝 UAC, 不退出, 让 GUI 以非 admin 继续启动
        # WinDivert 后面会报 "权限不足" 但不会无限弹
        return
    sys.exit(0)


def check_and_install_cert() -> bool:
    """检查 mitmproxy CA 证书是否已安装到系统根证书,没有就装"""
    cert_path = os.path.join(
        os.path.expanduser('~'),
        '.mitmproxy',
        'mitmproxy-ca-cert.cer',
    )

    if not os.path.exists(cert_path):
        # 证书还不存在(用户没启动过 mitmproxy),先尝试启动一次生成
        try:
            from mitmproxy.certs import CertStore
            cert_dir = os.path.join(os.path.expanduser('~'), '.mitmproxy')
            os.makedirs(cert_dir, exist_ok=True)
            CertStore.from_store(cert_dir, 'mitmproxy', 2048)
        except Exception:
            return False

    # 已存在,装到系统根证书
    if sys.platform == 'win32':
        try:
            result = subprocess.run(
                ['certutil', '-addstore', '-user', 'Root', cert_path],
                capture_output=True, text=True,
            )
            return result.returncode == 0
        except Exception:
            return False
    return True


def check_emulator_root(adb_path: str = None, device: str = None) -> bool:
    """检查当前 ADB 设备是否已 root(只有 root 才能装系统证书)"""
    try:
        adb_path = adb_path or find_adb()
        devices = get_connected_devices()
        if not devices:
            return False
        device = device or devices[0]
        out = _run_cmd([adb_path, '-s', device, 'shell', 'id'], timeout=5)
        return 'uid=0' in out[1] if isinstance(out, tuple) else 'uid=0' in out
    except Exception:
        return False


def write_state(target_dice=None, mode=None):
    """写状态文件(供 mitmproxy addon 子进程读)"""
    os.makedirs(os.path.dirname(STATE_FILE), exist_ok=True)
    try:
        with open(STATE_FILE, 'w') as f:
            json.dump({
                'target_dice': target_dice,
                'mode': mode,
            }, f)
    except Exception:
        pass


def run_startup_diagnostics() -> list:
    """启动前体检:返回 [(name, ok, detail), ...] 给 GUI 弹提示

    检查项:
        1. 管理员权限
        2. WinDivert.dll 是否存在(打包后从 _MEIPASS 找)
        3. mitmproxy 证书已安装
        4. 模拟器已连接 + root
        5. mitmproxy 子进程已在跑
    """
    results = []

    # 1. 管理员权限
    results.append(('管理员权限', is_admin(), '已获取' if is_admin() else '未获取(WinDivert 可能无法启动)'))

    # 2. WinDivert.dll
    windivert_path = None
    try:
        if hasattr(sys, '_MEIPASS'):
            for root, dirs, files in os.walk(sys._MEIPASS):
                for f in files:
                    if f.lower() == 'windivert.dll':
                        windivert_path = os.path.join(root, f)
                        break
                if windivert_path:
                    break
    except Exception:
        pass
    if not windivert_path:
        # 退到本地找
        local_candidates = [
            os.path.join(os.path.dirname(sys.executable), 'WinDivert.dll'),
            os.path.join(os.path.dirname(__file__), '..', 'WinDivert.dll'),
            os.path.join(os.path.dirname(__file__), 'WinDivert.dll'),
        ]
        for p in local_candidates:
            p = os.path.abspath(p)
            if os.path.exists(p):
                windivert_path = p
                break
    results.append((
        'WinDivert.dll',
        bool(windivert_path),
        windivert_path if windivert_path else '未找到(代理无法拦截流量)',
    ))

    # 3. 证书安装
    cert_ok = check_and_install_cert()
    results.append(('mitmproxy 证书', cert_ok, '已安装' if cert_ok else '未安装(首次拦截时会自动生成)'))

    # 4. 模拟器
    try:
        devices = get_connected_devices()
        emu_connected = bool(devices)
        emu_rooted = check_emulator_root() if emu_connected else False
        results.append((
            '模拟器',
            emu_connected and emu_rooted,
            f'已连接 {len(devices)} 台' if emu_connected else '未检测到模拟器',
        ))
    except Exception:
        results.append(('模拟器', False, 'ADB 不可用'))

    # 5. mitmproxy 子进程
    try:
        headless = find_headless_processes()
        mitm_running = any('mitmdump' in p for p in headless)
        results.append((
            '代理子进程',
            mitm_running,
            '运行中' if mitm_running else '未运行(用户启动)',
        ))
    except Exception:
        results.append(('代理子进程', False, '检查失败'))

    return results


class DiceToolApp:
    """飞行棋骰子应用主控制器(组合 GUI + ProxyEngine)"""

    def __init__(self):
        self.gui = DiceToolGUI(
            on_dice_select=self._on_dice_select,
            on_mode_change=self._on_mode_change,
        )
        self._engine: Optional[ProxyEngine] = None
        self._current_mode: Optional[str] = None
        self._target_dice: Optional[int] = None

    def _on_dice_select(self, dice: int):
        """骰子被点击 — 记录目标点数 + 自动启动代理"""
        self._target_dice = dice

        if self._current_mode is None:
            self.gui.set_status(f'已选 {dice} 点 — 请先选模式')
            return

        self.gui.log(f'[骰子] 目标点数 = {dice}')
        write_state(target_dice=dice, mode=self._current_mode)
        self._start_for_mode(self._current_mode)

    def _on_mode_change(self, mode: str):
        """模式被切换 — 杀掉旧子进程,起新子进程"""
        self._current_mode = mode
        self.gui.log(f'[模式] 切换到 {mode}')

        if self._target_dice is None:
            self.gui.set_status(f'模式: {mode} — 请先选骰子点数')
            return

        self._start_for_mode(mode)

    def _start_for_mode(self, mode: str):
        """启动对应模式的 mitmdump 子进程(挂载 addon)

        原始字节码逻辑:
          if mode == 'Q': 探测模拟器网络进程 (VBoxNetNAT / qemu / mumu / memuvm)
          else: K/R/D/J 模式都用 WeChatAppEx.exe
        """
        # 切换模式时复用现有 engine (mitmdump 跑在子线程, 重启很麻烦,
        # 改 state_file 即可, addon 会重读). 如果 engine 不在才新建.
        if self._engine and self._engine.is_running():
            self.gui.log(f'[{self._ts()}] 切换模式, 重写 state_file')
            self._engine._mode = mode
            self._engine._target_process = WECHAT_PROCESS  # 后面可能被覆盖
            self._engine.write_state(target_dice=self._target_dice, mode=mode)
            self.gui.set_status(f'运行中 — 模式: {mode}', '#4CAF50')
            return

        # 模式分支: Q 模式要探测模拟器，其他模式 (K/R/D/J) 用微信
        target = WECHAT_PROCESS
        if mode == 'Q':
            target = detect_emu_network_process()
            if not target:
                headless_procs = find_headless_processes()
                emu_net = find_emu_net_process()
                if not (headless_procs or emu_net):
                    self.gui.set_status('未检测到模拟器', '#ff9800')
                    self.gui.log(f'[{self._ts()}] ✗ 未找到模拟器进程')
                    return
                target = emu_net or (headless_procs[0] if headless_procs else None)
                if not target:
                    self.gui.set_status('探测失败', '#ff9800')
                    self.gui.log(f'[{self._ts()}] ✗ 无法确定网络进程')
                    return
                self.gui.log(f'[{self._ts()}] ⚠ 未检测到外部连接，兜底使用: {target}')
            else:
                self.gui.log(f'[{self._ts()}] 网络进程(自动探测): {target}')

        # 起新的
        try:
            self.gui.log(f'[{self._ts()}] 启动引擎: {target}')
            self._engine = ProxyEngine(
                target_process=target,
                proxy_port=PROXY_PORT,
                on_message=self._on_addon_message,
                mode=mode,
                target_dice=self._target_dice,
            )
            self._engine.start()
            time.sleep(1.0)
            if self._engine and self._engine.is_running():
                self.gui.log(f'[{self._ts()}] ✓ 就绪')
                self.gui.set_status(f'运行中 — 模式: {mode} 进程: {target}', '#4CAF50')
            else:
                self.gui.log(f'[{self._ts()}] ✗ 引擎启动超时')
                self.gui.set_status('启动失败', '#f44336')
                return
        except Exception as e:
            self.gui.log(f'[{self._ts()}] ✗ 错误: {e}')
            self.gui.set_status(f'启动失败: {e}', '#f44336')

    def _on_addon_message(self, direction: str, data: dict):
        """mitmproxy addon 回调(子进程 → 主进程)"""
        if direction == 'log':
            self.gui.log(f'[mitm] {data.get("text", "")}')
        elif direction == 'dice':
            # 投点结果 (addon emit 'dice' 事件)
            original = data.get('original')
            final = data.get('final')
            modified = data.get('modified', False)
            six_locked = data.get('six_locked', False)
            room = data.get('room', '')
            had_target = data.get('had_target', False)
            if modified:
                self.gui.log(f'[投点] {original} -> {final} (房间:{room[:12]})')
            # 同步锁定 6 点状态(自动判断,不能手动)
            self.gui.set_six_locked(six_locked)
            if had_target:
                self.gui.clear_selection()
        elif direction == 'dice_changed':
            new_val = data.get('value')
            self.gui.log(f'[结果] 模拟器投出 {new_val} 点')
            self.gui.clear_selection()
            if new_val and new_val in self.gui.dice_buttons:
                self.gui.dice_buttons[new_val].configure(bg='#0078d4', activebackground='#1a86d9')
        elif direction == 'status':
            self.gui.set_status(data.get('text', ''))
        elif direction == 'ready':
            self.gui.log('[mitm] addon 就绪')

    def _check_emulator_status(self):
        """定时检查模拟器状态(模拟器断连时提示)"""
        try:
            devices = get_connected_devices()
            if not devices:
                self.gui.set_status('⚠️ 模拟器断开')
                self.gui.log('[状态] 模拟器断开,代理停止工作')
                if self._engine:
                    self._engine.stop()
            else:
                if not self._engine or not self._engine.is_running():
                    if self._current_mode:
                        self.gui.log('[状态] 代理子进程退出,自动重启...')
                        self._start_for_mode(self._current_mode)
        except Exception as e:
            self.gui.log(f'[状态] 检查失败: {e}')

    def _ts(self) -> str:
        """时间戳辅助(给日志用)"""
        return datetime.now().strftime('%H:%M:%S')

    def run(self):
        """启动 GUI + 后台诊断线程"""
        def _init():
            """环境诊断(独立线程跑)"""
            self.gui.log(f'[{self._ts()}] ─── 环境诊断 ───')
            try:
                diag_results = run_startup_diagnostics()
                for name, ok, detail in diag_results:
                    if ok is True:
                        icon = '✓'
                    elif ok is False:
                        icon = '✗'
                    else:
                        icon = '○'
                    self.gui.log(f'  {icon} {name}: {detail}')

                # 单独检查证书
                self.gui.log(f'[{self._ts()}] ─── 证书检查 ───')
                cert_ok = check_and_install_cert()
                if not cert_ok:
                    self.gui.log('  证书未自动安装,首次拦截时自动生成')

                # 用户提示
                self.gui.set_status('请选择模式')
                self.gui.set_status_color('#ff9800')  # 橙色提示
                self.gui.log(f'[{self._ts()}] 请点击上方模式按钮启动')
                self.gui.log(f'[{self._ts()}] 💡 启动后如无📡流量提示=WinDivert未捕获到流量')
            except Exception as e:
                self.gui.log(f'  ✗ 诊断异常: {e}')

        # 启动 _init 线程
        threading.Thread(target=_init, daemon=True).start()

        # 同时跑主循环
        self.gui.run()


def main():
    """入口函数"""
    if '--mitmdump' in sys.argv:
        sys.argv.remove('--mitmdump')
        from mitmproxy.tools.main import mitmdump
        mitmdump()
        return

    # GUI 模式:Win 下强制管理员(WinDivert 需要)
    if sys.platform == 'win32' and not is_admin():
        run_as_admin()
        return

    app = DiceToolApp()
    app.run()


if __name__ == '__main__':
    main()