import os
import sys
import ctypes
import uuid
import subprocess
from pathlib import Path
from datetime import datetime, time
import winreg

APP_NAME = "AppBlocker"
TASK_NAME = "AppBlocker"
SRP_ROOT = r"Software\Policies\Microsoft\Windows\Safer\CodeIdentifiers"
SRP_PATHS = SRP_ROOT + r"\0\Paths"
UNRESTRICTED = 0x00040000
DISALLOWED = 0x00000000

def is_admin():
    try:
        return bool(ctypes.windll.shell32.IsUserAnAdmin())
    except Exception:
        return False

def relaunch_as_admin(args=None):
    args = args or []
    executable = sys.executable
    if getattr(sys, "frozen", False):
        params = " ".join(f'"{a}"' for a in args)
    else:
        script = str(Path(__file__).with_name("main.py"))
        params = " ".join([f'"{script}"'] + [f'"{a}"' for a in args])
    result = ctypes.windll.shell32.ShellExecuteW(None, "runas", executable, params, None, 1)
    if result <= 32:
        raise OSError(f"Не удалось запросить повышение прав (код {result})")

def rule_id_for(path):
    return str(uuid.uuid5(uuid.NAMESPACE_URL, "appblocker:" + os.path.normcase(os.path.abspath(path))))

def _open_key(root, path, access=winreg.KEY_READ | winreg.KEY_WRITE):
    return winreg.CreateKeyEx(root, path, 0, access)

def _ensure_srp_root():
    # Preserve an existing default level; only supply a safe unrestricted default
    # when SRP has never been configured on this PC.
    with _open_key(winreg.HKEY_LOCAL_MACHINE, SRP_ROOT) as key:
        try:
            winreg.QueryValueEx(key, "DefaultLevel")
        except FileNotFoundError:
            winreg.SetValueEx(key, "DefaultLevel", 0, winreg.REG_DWORD, UNRESTRICTED)
        winreg.SetValueEx(key, "TransparentEnabled", 0, winreg.REG_DWORD, 1)
        winreg.SetValueEx(key, "PolicyScope", 0, winreg.REG_DWORD, 0)

def set_block_rules(paths):
    if not is_admin():
        raise PermissionError("Для применения системных правил нужны права администратора.")
    _ensure_srp_root()
    for path in paths:
        full = os.path.abspath(path)
        if not os.path.isfile(full):
            continue
        rule_key = SRP_PATHS + "\\" + rule_id_for(full)
        with _open_key(winreg.HKEY_LOCAL_MACHINE, rule_key) as key:
            winreg.SetValueEx(key, "ItemData", 0, winreg.REG_SZ, full)
            winreg.SetValueEx(key, "Description", 0, winreg.REG_SZ, "AppBlocker scheduled block")
            winreg.SetValueEx(key, "SaferFlags", 0, winreg.REG_DWORD, 0)
            winreg.SetValueEx(key, "Level", 0, winreg.REG_DWORD, DISALLOWED)

def remove_block_rules(paths):
    if not is_admin():
        raise PermissionError("Для удаления системных правил нужны права администратора.")
    for path in paths:
        rule_key = SRP_PATHS + "\\" + rule_id_for(path)
        try:
            winreg.DeleteKey(winreg.HKEY_LOCAL_MACHINE, rule_key)
        except FileNotFoundError:
            pass

def terminate_executable(path):
    target = os.path.normcase(os.path.abspath(path))
    # Graceful close is attempted first for GUI processes, then force termination.
    try:
        import psutil
    except ImportError:
        raise RuntimeError("Не установлен psutil. Переустановите зависимости.")
    matched = []
    for proc in psutil.process_iter(["pid", "exe"]):
        try:
            exe = proc.info.get("exe")
            if exe and os.path.normcase(os.path.abspath(exe)) == target:
                matched.append(proc)
        except (psutil.NoSuchProcess, psutil.AccessDenied, psutil.ZombieProcess):
            continue
    for proc in matched:
        try:
            proc.terminate()
        except (psutil.NoSuchProcess, psutil.AccessDenied):
            pass
    _, alive = psutil.wait_procs(matched, timeout=2)
    for proc in alive:
        try:
            proc.kill()
        except (psutil.NoSuchProcess, psutil.AccessDenied):
            pass

def is_blocked_now(settings, now=None):
    now = now or datetime.now()
    start = time.fromisoformat(settings.get("start", "20:00"))
    end = time.fromisoformat(settings.get("end", "09:00"))
    days = set(settings.get("days", range(7)))
    current = now.time().replace(tzinfo=None)
    weekday = now.weekday()

    if start == end:
        return weekday in days

    if start < end:
        return weekday in days and start <= current < end

    # Overnight interval: after midnight belongs to the previous day's schedule.
    if current >= start:
        return weekday in days
    if current < end:
        return ((weekday - 1) % 7) in days
    return False

def install_startup_task():
    if not is_admin():
        raise PermissionError("Нужны права администратора.")
    if getattr(sys, "frozen", False):
        exe = sys.executable
        command = f'"{exe}" --background'
    else:
        python = sys.executable
        script = str(Path(__file__).with_name("main.py"))
        command = f'"{python}" "{script}" --background'
    subprocess.run(
        ["schtasks", "/Create", "/TN", TASK_NAME, "/TR", command,
         "/SC", "ONLOGON", "/RL", "HIGHEST", "/F"],
        check=True, capture_output=True, text=True
    )

def remove_startup_task():
    if not is_admin():
        raise PermissionError("Нужны права администратора.")
    subprocess.run(
        ["schtasks", "/Delete", "/TN", TASK_NAME, "/F"],
        check=False, capture_output=True, text=True
    )
