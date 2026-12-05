# -*- coding: utf-8 -*-
"""
华为笔记本充电上限 GUI 工具
==========================
功能：
  - 设置充电上限（任意百分比）
  - 开启/关闭守护（计划任务，登录/唤醒/每30分钟自动重下）
  - 实时显示电量与充电状态
  - 非管理员时自动 UAC 提权重启

依赖：Python 自带 tkinter，无需安装第三方库
"""
import ctypes
import os
import subprocess
import sys
import threading
import tkinter as tk
from tkinter import ttk, messagebox

PY = sys.executable
HERE = os.path.dirname(os.path.abspath(__file__))
DAEMON = os.path.join(HERE, "charge_limit.py")
INSTALLER = os.path.join(HERE, "install_charge_task.ps1")
TASK_NAME = "HuaweiChargeLimit"
CONFIG = os.path.join(HERE, "charge_gui.ini")


def load_config():
    """读取上次输入的 low/high，返回 (low, high)"""
    import configparser
    c = configparser.ConfigParser()
    try:
        c.read(CONFIG, encoding="utf-8")
        return c.get("charge", "low"), c.get("charge", "high")
    except Exception:
        return "40", "70"


def save_config(low, high):
    import configparser
    c = configparser.ConfigParser()
    c["charge"] = {"low": str(low), "high": str(high)}
    try:
        with open(CONFIG, "w", encoding="utf-8") as f:
            c.write(f)
    except Exception:
        pass


def is_admin():
    return bool(ctypes.windll.shell32.IsUserAnAdmin())


def elevate():
    """请求 UAC 提权重启"""
    params = " ".join(['"%s"' % a for a in sys.argv])
    rc = ctypes.windll.shell32.ShellExecuteW(None, "runas", sys.executable, params, None, 1)
    return int(rc) > 32


def run_py(args, timeout=30):
    """运行子进程并返回 (returncode, stdout+stderr)"""
    try:
        env = os.environ.copy()
        env["PYTHONIOENCODING"] = "utf-8"  # 强制子进程用 UTF-8 输出，避免中文乱码
        p = subprocess.run([PY] + args, capture_output=True, text=True,
                           timeout=timeout, encoding="utf-8", errors="replace", env=env)
        return p.returncode, (p.stdout or "") + (p.stderr or "")
    except Exception as e:
        return -1, str(e)


def run_ps(cmd, timeout=60):
    """运行 PowerShell 命令"""
    args = ["powershell", "-NoProfile", "-NonInteractive",
            "-ExecutionPolicy", "Bypass", "-Command", cmd]
    try:
        p = subprocess.run(args, capture_output=True, text=True,
                           timeout=timeout, encoding="utf-8", errors="replace")
        return p.returncode, (p.stdout or "") + (p.stderr or "")
    except Exception as e:
        return -1, str(e)


def task_state():
    rc, out = run_ps("(Get-ScheduledTask -TaskName %s -ErrorAction SilentlyContinue).State" % TASK_NAME)
    return out.strip() if rc == 0 and out.strip() else "未安装"


class App:
    def __init__(self, root):
        self.root = root
        self._mode = -1
        root.title("充电上限助手 · Huawei")
        root.geometry("500x520")
        root.resizable(False, False)

        frm = ttk.Frame(root, padding=14)
        frm.pack(fill=tk.BOTH, expand=True)

        # 顶部状态
        self.lbl_admin = ttk.Label(frm, text="", foreground="green")
        self.lbl_admin.pack(anchor=tk.W)
        self.lbl_status = ttk.Label(frm, text="", font=("Microsoft YaHei", 10))
        self.lbl_status.pack(anchor=tk.W, pady=(4, 10))  # 仅电量/充电状态，不显示EC模式

        # 上限设置
        cfg = ttk.LabelFrame(frm, text="充电上限", padding=10)
        cfg.pack(fill=tk.X, pady=6)
        ttk.Label(cfg, text="低于此值开始充电:").grid(row=0, column=0, sticky=tk.W, pady=3)
        ttk.Label(cfg, text="高于此值停止充电:").grid(row=1, column=0, sticky=tk.W, pady=3)
        _low, _high = load_config()
        self.low_var = tk.StringVar(value=_low)
        self.high_var = tk.StringVar(value=_high)
        ttk.Spinbox(cfg, from_=5, to=95, textvariable=self.low_var, width=8).grid(row=0, column=1, padx=6)
        ttk.Spinbox(cfg, from_=10, to=100, textvariable=self.high_var, width=8).grid(row=1, column=1, padx=6)
        ttk.Label(cfg, text="%").grid(row=0, column=2, sticky=tk.W)
        ttk.Label(cfg, text="%").grid(row=1, column=2, sticky=tk.W)
        cfg_btns = ttk.Frame(cfg)
        cfg_btns.grid(row=0, column=3, rowspan=2, padx=12)
        ttk.Button(cfg_btns, text="立即应用", command=self.apply).pack(side=tk.TOP, pady=2)
        ttk.Button(cfg_btns, text="停止旁路", command=self.restore_smart).pack(side=tk.TOP, pady=2)

        # 守护开关
        gf = ttk.LabelFrame(frm, text="后台守护", padding=10)
        gf.pack(fill=tk.X, pady=6)
        self.lbl_task = ttk.Label(gf, text="计划任务: 检测中...")
        self.lbl_task.pack(anchor=tk.W)
        bf = ttk.Frame(gf)
        bf.pack(fill=tk.X, pady=(8, 0))
        ttk.Button(bf, text="开启守护", command=self.enable).pack(side=tk.LEFT)
        ttk.Button(bf, text="关闭守护", command=self.disable).pack(side=tk.LEFT, padx=8)
        ttk.Button(bf, text="刷新状态", command=self.refresh).pack(side=tk.LEFT)

        # 日志（加高，自动换行）
        ttk.Label(frm, text="日志:").pack(anchor=tk.W, pady=(10, 2))
        self.log = tk.Text(frm, height=18, state=tk.DISABLED, wrap=tk.WORD)
        self.log.pack(fill=tk.BOTH, expand=True)

        self.refresh()
        self._poll()

    def logline(self, s):
        self.log.configure(state=tk.NORMAL)
        self.log.insert(tk.END, s + "\n")
        self.log.see(tk.END)
        self.log.configure(state=tk.DISABLED)

    def refresh(self):
        if is_admin():
            self.lbl_admin.configure(text="● 管理员权限", foreground="green")
        else:
            self.lbl_admin.configure(text="● 标准用户（写设置需提权）", foreground="orange")
        st = task_state()
        self.lbl_task.configure(text="计划任务: " + st)

    def _poll(self):
        """每5秒刷新电量/充电状态"""
        try:
            import json
            ps = ("Get-CimInstance -Namespace root\\wmi -ClassName BatteryStatus | "
                  "Select-Object Charging,ChargeRate,RemainingCapacity | ConvertTo-Json -Compress")
            rc, out = run_ps(ps, timeout=10)
            if rc == 0:
                d = json.loads(out)
                charging = "充电中" if d.get("Charging") else "未充电"
                rate = d.get("ChargeRate", 0)
                cap = d.get("RemainingCapacity", 0) / 1000.0
                self.lbl_status.configure(
                    text="电量 %.1fWh  |  %s (%.1fW)" % (cap, charging, rate / 1000.0))
        except Exception:
            pass
        self.root.after(5000, self._poll)

    def _ensure_admin(self):
        if is_admin():
            return True
        if messagebox.askyesno("需要提权", "修改充电设置需要管理员权限，是否立即提权重启本工具？"):
            self.root.destroy()
            elevate()
            sys.exit(0)
        return False

    def apply(self):
        if not self._ensure_admin():
            return
        try:
            low, high = int(self.low_var.get()), int(self.high_var.get())
        except ValueError:
            messagebox.showerror("错误", "请输入数字")
            return
        if not (5 <= low < high <= 100):
            messagebox.showerror("错误", "需满足 5 ≤ 开始 < 停止 ≤ 100")
            return
        save_config(low, high)
        rc, out = run_py([DAEMON, str(low), str(high)], timeout=30)
        self.logline("[应用 %d/%d] rc=%d %s" % (low, high, rc, out.strip()))
        self.refresh()

    def charge_full(self):
        if not self._ensure_admin():
            return
        rc, out = run_py([DAEMON, "--full"], timeout=30)
        self.logline("[充满100%%] rc=%d %s" % (rc, out.strip()))

    def restore_smart(self):
        if not self._ensure_admin():
            return
        rc, out = run_py([DAEMON, "--smart"], timeout=30)
        self.logline("[恢复智能模式] rc=%d %s" % (rc, out.strip()))

    def enable(self):
        if not self._ensure_admin():
            return
        low, high = self.low_var.get(), self.high_var.get()
        save_config(low, high)
        cmd = '& "%s" -Low %s -High %s' % (INSTALLER, low, high)
        rc, out = run_ps(cmd, timeout=60)
        self.logline("[开启守护] rc=%d %s" % (rc, out.strip()))
        self.refresh()

    def disable(self):
        if not self._ensure_admin():
            return
        rc, out = run_ps('Unregister-ScheduledTask -TaskName %s -Confirm:$false' % TASK_NAME, timeout=30)
        self.logline("[关闭守护] rc=%d %s" % (rc, out.strip()))
        self.refresh()


def main():
    # 点开即提权：非管理员直接请求 UAC 重启，用户拒绝则退出
    if not is_admin():
        if not elevate():
            messagebox.showwarning("已取消", "未获得管理员权限，工具未启动。\n需要提权才能读写 EC 充电阈值。")
            return
        sys.exit(0)
    root = tk.Tk()
    App(root)
    root.mainloop()


if __name__ == "__main__":
    main()
