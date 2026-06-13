"""
模拟器证书自动安装(cryptography + ADB)
"""

import os
import sys
import struct
import hashlib
import subprocess
from typing import Optional, Tuple


def _run_cmd(cmd, timeout=30, **kwargs) -> Tuple[int, str, str]:
    """
    跨平台 subprocess.run wrapper

    Args:
        cmd: 命令列表
        timeout: 秒
    Returns:
        (returncode, stdout, stderr)
    """
    try:
        r = subprocess.run(
            cmd,
            capture_output=True,
            text=True,
            timeout=timeout,
            **kwargs,
        )
        return r.returncode, r.stdout, r.stderr
    except FileNotFoundError as e:
        return -1, '', str(e)
    except subprocess.TimeoutExpired:
        return -2, '', 'timeout'


def find_adb() -> str:
    """
    在 PATH 和常见 Android SDK 位置找 adb
    """
    candidates = [
        r'%LOCALAPPDATA%\Android\Sdk\platform-tools\adb.exe',
        r'%ANDROID_HOME%\platform-tools\adb.exe',
        r'%ANDROID_SDK_ROOT%\platform-tools\adb.exe',
        r'C:\Android\platform-tools\adb.exe',
        '/usr/local/bin/adb',
        '/opt/homebrew/bin/adb',
    ]
    for path in candidates:
        path = os.path.expandvars(os.path.expanduser(path))
        if os.path.exists(path):
            return path
    # 退到 PATH 找
    rc, out, _ = _run_cmd(['which', 'adb'] if sys.platform != 'win32' else ['where', 'adb'])
    if rc == 0 and out.strip():
        return out.strip().split('\n')[0]
    return 'adb'  # 假定在 PATH


def get_connected_devices() -> list:
    """
    列出所有 adb 设备 (含 emulator + 真机)
    """
    adb_path = find_adb()
    rc, out, _ = _run_cmd([adb_path, 'devices'])
    if rc != 0:
        return []
    devices = []
    for line in out.strip().split('\n')[1:]:
        if not line.strip():
            continue
        parts = line.split()
        if len(parts) >= 2:
            serial, state = parts[0], parts[1]
            if state == 'device':
                devices.append(serial)
    return devices


def get_cert_hash_python(cert_path: str) -> Optional[str]:
    """
    计算证书 subject 哈希(Android 系统证书目录的文件名格式)

    算法:
        1. 读证书 PEM/DER
        2. 取 subject public bytes
        3. MD5(subject) → 前 4 字节 → 转 hex
    Returns:
        "1234abcd" 形式 8 字符 hex
    """
    try:
        from cryptography import x509
        from cryptography.hazmat.primitives.serialization import Encoding

        with open(cert_path, 'rb') as f:
            cert_data = f.read()

        if b'-----BEGIN CERTIFICATE-----' in cert_data:
            cert = x509.load_pem_x509_certificate(cert_data)
        else:
            cert = x509.load_der_x509_certificate(cert_data)

        # Android 风格: subject DER 的 MD5, 取前 4 字节作为 hex
        subject_der = cert.subject.public_bytes(Encoding.DER)
        md5_hash = hashlib.md5(subject_der).digest()
        # struct.unpack('<I', md5[:4])[0] → 8 字符 hex
        hash_val, = struct.unpack('<I', md5_hash[:4])
        return f'{hash_val:08x}'
    except Exception as e:
        # 退到命令行工具(openssl)
        try:
            import tempfile
            with tempfile.NamedTemporaryFile(suffix='.cer', delete=False) as tf:
                tf.write(open(cert_path, 'rb').read())
                tmp = tf.name
            rc, out, _ = _run_cmd([
                'openssl', 'x509', '-inform', 'DER' if not cert_path.endswith('.pem') else 'PEM',
                '-in', tmp, '-subject', '-noout', '-fingerprint', '-md5'
            ])
            os.unlink(tmp)
            if rc == 0 and 'Fingerprint=' in out:
                # 解析 MD5 指纹
                for line in out.split('\n'):
                    if 'Fingerprint=' in line:
                        fp = line.split('=', 1)[1].strip().replace(':', '').lower()
                        return fp[:8]
        except Exception:
            pass
        return None


def check_cert_installed(adb_path: str, cert_hash: str, device: str = None) -> bool:
    """
    检查模拟器的系统证书目录里是否已有这个证书
    """
    if not device:
        devices = get_connected_devices()
        if not devices:
            return False
        device = devices[0]

    cmd = [
        adb_path, '-s', device, 'shell',
        'ls', f'/system/etc/security/cacerts/{cert_hash}.0',
    ]
    rc, out, _ = _run_cmd(cmd)
    if rc == 0 and cert_hash in out:
        return True

    # 也试 cacerts (新版本 Android)
    cmd = [
        adb_path, '-s', device, 'shell',
        'ls', f'/apex/com.android.conscrypt/cacerts/{cert_hash}.0',
    ]
    rc, out, _ = _run_cmd(cmd)
    return rc == 0 and cert_hash in out


def install_cert_to_emulator(
    adb_path: str,
    cert_pem_path: str,
    device: str = None,
) -> Tuple[bool, str]:
    """
    把 mitmproxy CA 证书 push 到模拟器并装到系统根证书

    要求:
        - 模拟器已 root (su 可用)
        - mount /system 为 rw
    Returns:
        (success, message)
    """
    if not device:
        devices = get_connected_devices()
        if not devices:
            return False, '未检测到模拟器'
        device = devices[0]

    # 计算证书 hash
    cert_hash = get_cert_hash_python(cert_pem_path)
    if not cert_hash:
        return False, '无法计算证书 hash'

    # 已安装?
    if check_cert_installed(adb_path, cert_hash, device):
        return True, f'证书已安装 ({cert_hash}.0)'

    # 内部 adb 包装
    def adb_cmd(args: list) -> Tuple[int, str, str]:
        return _run_cmd([adb_path, '-s', device] + args)

    def adb_shell(cmd_str: str, as_root: bool = False) -> Tuple[int, str, str]:
        if as_root:
            cmd_str = f'su -c "{cmd_str}"' if not as_root else cmd_str
        escaped = cmd_str.replace('"', '\\"')
        return _run_cmd([adb_path, '-s', device, 'shell', escaped])

    try:
        import tempfile
        # 1. 本地读 cert 转 PEM
        with open(cert_pem_path, 'rb') as f:
            pem_content = f.read()
        # 写临时文件
        tmp_cert = os.path.join(tempfile.gettempdir(), f'{cert_hash}.0')
        with open(tmp_cert, 'wb') as f:
            f.write(pem_content)

        # 2. push 到设备 /data/local/tmp/
        tmp_remote = f'/data/local/tmp/{cert_hash}.0'
        rc, out, err = adb_cmd(['push', tmp_cert, tmp_remote])
        os.unlink(tmp_cert)
        if rc != 0:
            return False, f'push 失败: {err}'

        # 3. 装到系统证书 (需要 root)
        tmp_certs_dir = '/system/etc/security/cacerts'
        target = f'{tmp_certs_dir}/{cert_hash}.0'

        # mount /system 为 rw (新版本可能用 avc denied)
        adb_shell('mount -o remount,rw /system', as_root=True)

        # 复制
        rc, out, err = adb_shell(f'cp {tmp_remote} {target}', as_root=True)
        if rc != 0:
            return False, f'复制到 {target} 失败: {err}'

        # 设置权限
        adb_shell(f'chmod 644 {target}', as_root=True)
        adb_shell(f'chown root:root {target}', as_root=True)

        # 清理临时文件
        adb_shell(f'rm {tmp_remote}', as_root=True)

        return True, f'证书已安装到 {target}'
    except Exception as e:
        return False, f'安装失败: {e}'


def auto_setup_emulator_cert() -> Tuple[bool, str]:
    """
    主入口:检查 + 安装模拟器证书

    Returns:
        (success, message)
    """
    adb = find_adb()

    # 找 mitmproxy CA
    devices = get_connected_devices()
    if not devices:
        return False, '未检测到模拟器,请先启动'

    # mitmproxy 默认 cert 路径
    mitmproxy_dir = os.path.join(os.path.expanduser('~'), '.mitmproxy')
    cert_pem = os.path.join(mitmproxy_dir, 'mitmproxy-ca-cert.pem')
    cert_cer = os.path.join(mitmproxy_dir, 'mitmproxy-ca-cert.cer')

    cert_path = cert_pem if os.path.exists(cert_pem) else (cert_cer if os.path.exists(cert_cer) else None)
    if not cert_path:
        return False, f'mitmproxy 证书不存在,需要先启动 mitmdump 生成\n路径: {cert_pem}'

    device = devices[0]
    success, msg = install_cert_to_emulator(adb, cert_path, device)
    return success, msg