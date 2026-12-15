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
RESUME_TASK_NAME = "HuaweiChargeLimitResume"
CONFIG = os.path.join(HERE, "charge_gui.ini")
LOGFILE = os.path.join(HERE, "guard.log")

TRIGGER_LABELS = [
    ("logon", "登录时"),
    ("boot", "开机时"),
    ("timer", "每10分钟"),
    ("wake", "睡眠/休眠唤醒"),
    ("ac", "插电/拔电"),
]
TRIGGER_DEFAULTS = {"logon": "1", "boot": "1", "timer": "1", "wake": "1", "ac": "1"}


def load_config():
    """读取上次输入的 low/high，返回 (low, high)"""
    import configparser
    c = configparser.ConfigParser()
    try:
        c.read(CONFIG, encoding="utf-8")
        return c.get("charge", "low"), c.get("charge", "high")
    except Exception:
        return "40", "70"


def load_triggers():
    import configparser
    c = configparser.ConfigParser()
    try:
        c.read(CONFIG, encoding="utf-8")
        return {k: c.get("triggers", k, fallback=v) for k, v in TRIGGER_DEFAULTS.items()}
    except Exception:
        return dict(TRIGGER_DEFAULTS)


def save_config(low, high, triggers=None):
    import configparser
    c = configparser.ConfigParser()
    c["charge"] = {"low": str(low), "high": str(high)}
    c["triggers"] = triggers if triggers is not None else load_triggers()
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


CREATE_NO_WINDOW = 0x08000000  # hide child console windows


def run_py(args, timeout=30):
    """运行子进程并返回 (returncode, stdout+stderr)"""
    try:
        env = os.environ.copy()
        env["PYTHONIOENCODING"] = "utf-8"  # 强制子进程用 UTF-8 输出，避免中文乱码
        p = subprocess.run([PY] + args, capture_output=True, text=True,
                           timeout=timeout, encoding="utf-8", errors="replace", env=env,
                           creationflags=CREATE_NO_WINDOW)
        return p.returncode, (p.stdout or "") + (p.stderr or "")
    except Exception as e:
        return -1, str(e)


def run_ps(cmd, timeout=60):
    """运行 PowerShell 命令"""
    # Force UTF-8 output so Chinese error messages are not garbled (PS 5.1 defaults to GBK)
    wrapped = "[Console]::OutputEncoding=[Text.Encoding]::UTF8; $OutputEncoding=[Text.Encoding]::UTF8; " + cmd
    args = ["powershell", "-NoProfile", "-NonInteractive",
            "-ExecutionPolicy", "Bypass", "-Command", wrapped]
    try:
        p = subprocess.run(args, capture_output=True, text=True,
                           timeout=timeout, encoding="utf-8", errors="replace",
                           creationflags=CREATE_NO_WINDOW)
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
        root.geometry("520x640")
        root.minsize(450, 400)
        root.resizable(True, True)
        # let the log frame expand when window is resized
        root.columnconfigure(0, weight=1)
        root.rowconfigure(0, weight=1)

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

        # 守护开关 + 触发条件勾选
        gf = ttk.LabelFrame(frm, text="后台守护", padding=10)
        gf.pack(fill=tk.X, pady=6)
        self.lbl_task = ttk.Label(gf, text="计划任务: 检测中...")
        self.lbl_task.pack(anchor=tk.W)

        tf = ttk.Frame(gf)
        tf.pack(fill=tk.X, pady=(6, 0))
        trig_cfg = load_triggers()
        self.trigger_vars = {}
        for i, (key, label) in enumerate(TRIGGER_LABELS):
            v = tk.StringVar(value="1" if trig_cfg.get(key, "1") == "1" else "0")
            self.trigger_vars[key] = v
            ttk.Checkbutton(tf, text=label, variable=v, onvalue="1", offvalue="0").grid(
                row=i // 3, column=i % 3, sticky=tk.W, padx=(0, 10), pady=2)

        bf = ttk.Frame(gf)
        bf.pack(fill=tk.X, pady=(8, 0))
        ttk.Button(bf, text="开启守护", command=self.enable).pack(side=tk.LEFT)
        ttk.Button(bf, text="关闭守护", command=self.disable).pack(side=tk.LEFT, padx=8)
        ttk.Button(bf, text="刷新状态", command=self.refresh).pack(side=tk.LEFT)

        # 日志（读 guard.log，最多100行）
        lf = ttk.LabelFrame(frm, text="日志", padding=6)
        lf.pack(fill=tk.BOTH, expand=True, pady=(10, 0))
        logwrap = ttk.Frame(lf)
        logwrap.pack(fill=tk.BOTH, expand=True)
        self.log = tk.Text(logwrap, height=12, state=tk.DISABLED, wrap=tk.WORD,
                           yscrollcommand=self._on_log_scroll)
        self.log.grid(row=0, column=0, sticky=tk.NSEW)
        self.log_scroll = ttk.Scrollbar(logwrap, orient=tk.VERTICAL, command=self.log.yview)
        self.log_scroll.grid(row=0, column=1, sticky=tk.NS)
        logwrap.columnconfigure(0, weight=1)
        logwrap.columnconfigure(1, weight=0)
        logwrap.rowconfigure(0, weight=1)
        ttk.Button(lf, text="清空显示", command=self.clear_log_display).pack(anchor=tk.E, pady=(4, 0))
        lf.columnconfigure(0, weight=1)
        lf.rowconfigure(0, weight=1)
        self._log_skip = 0  # number of log lines hidden by "clear display"
        self._log_text = ""  # last rendered text, avoid unnecessary rebuild
        self._user_scrolled = False  # True when user scrolled away from bottom

        self.refresh()
        self._poll()
        self._poll_log_now(scroll_bottom=True)  # open UI: scroll to latest once
        self.root.after(3000, self._poll_log)

    def _on_log_scroll(self, *args):
        """Scrollbar callback; track whether user scrolled away from bottom."""
        if len(args) >= 2:
            self.log_scroll.set(args[0], args[1])
        else:
            self.log_scroll.set(*self.log.yview())
        top, bottom = self.log.yview()
        self._user_scrolled = (bottom < 0.99)

    def logline(self, s):
        """GUI 操作日志也写入 guard.log，统一由 _poll_log 显示，避免被轮询冲掉"""
        try:
            import datetime
            ts = datetime.datetime.now().strftime("%H:%M:%S")
            with open(LOGFILE, "a", encoding="utf-8") as f:
                f.write("[%s] %s\n" % (ts, s))
        except Exception:
            pass
        self._poll_log_now(scroll_bottom=True)

    def refresh(self):
        if is_admin():
            self.lbl_admin.configure(text="● 管理员权限", foreground="green")
        else:
            self.lbl_admin.configure(text="● 标准用户（写设置需提权）", foreground="orange")
        st = task_state()
        rst = run_ps("(Get-ScheduledTask -TaskName %s -ErrorAction SilentlyContinue).State" % RESUME_TASK_NAME)
        rst = rst[1].strip() if rst[0] == 0 and rst[1].strip() else "未安装"
        self.lbl_task.configure(text="守护: %s / 唤醒守护: %s" % (st, rst))

    def _poll_log_now(self, scroll_bottom=False):
        """从 guard.log 刷新日志框。内容不变则不动视图；变化时保持当前滚动位置。"""
        try:
            if os.path.exists(LOGFILE):
                with open(LOGFILE, "r", encoding="utf-8", errors="replace") as f:
                    lines = f.read().splitlines()
                shown = lines[self._log_skip:]
                text = "\n".join(shown[-100:])
            else:
                text = "(守护日志尚未生成)"
            if text == self._log_text:
                if scroll_bottom:
                    self.log.see(tk.END)
                return
            view = self.log.yview()  # save scroll position before rebuild
            self._log_text = text
            self.log.configure(state=tk.NORMAL)
            self.log.delete("1.0", tk.END)
            self.log.insert("1.0", text)
            if scroll_bottom or not self._user_scrolled:
                self.log.see(tk.END)
            else:
                self.log.yview_moveto(view[0])  # restore user's position
            self.log.configure(state=tk.DISABLED)
            self._on_log_scroll()
        except Exception:
            pass

    def _poll_log(self):
        """每3秒轮询 guard.log，不自动拉到底，避免打断用户查看历史"""
        self._poll_log_now(scroll_bottom=False)
        self.root.after(3000, self._poll_log)

    def clear_log_display(self):
        """只清 UI 显示，不动 guard.log 文件"""
        try:
            if os.path.exists(LOGFILE):
                with open(LOGFILE, "r", encoding="utf-8", errors="replace") as f:
                    self._log_skip = len(f.read().splitlines())
            else:
                self._log_skip = 0
        except Exception:
            self._log_skip = 0
        self._user_scrolled = False
        self._poll_log_now(scroll_bottom=True)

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
        save_config(low, high, {k: v.get() for k, v in self.trigger_vars.items()})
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
        trig = {k: v.get() for k, v in self.trigger_vars.items()}
        if all(v != "1" for v in trig.values()):
            messagebox.showwarning("提示", "至少勾选一个触发条件")
            return
        save_config(low, high, trig)
        enabled = ",".join(k for k, v in trig.items() if v == "1")
        cmd = '& "%s" -Low %s -High %s -Triggers "%s"' % (INSTALLER, low, high, enabled)
        rc, out = run_ps(cmd, timeout=60)
        self.logline("[开启守护 %s] rc=%d %s" % (enabled, rc, out.strip()))
        self.refresh()

    def disable(self):
        if not self._ensure_admin():
            return
        rc, out = run_ps('Unregister-ScheduledTask -TaskName %s,%s -Confirm:$false -ErrorAction SilentlyContinue' % (
            TASK_NAME, RESUME_TASK_NAME), timeout=30)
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
