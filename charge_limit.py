# -*- coding: utf-8 -*-
"""
华为/荣耀 MagicBook 充电上限核心（直接 WMI 版）
================================================
通过 hwmi.ps1 直接调用 BIOS WMI (OemWMIMethod.OemWMIfun) 读写 EC 充电阈值，
不依赖华为电脑管家的 DLL，管家装不装、什么版本都无所谓。

底层命令码（逆向自 huawei-wmi.c / Honor-PC-Helper / WmiUtil.dll）：
  0x1003 设阈值  0x1103 读阈值
  0x1503 设模式  0x1603 读模式
  0x1203 设参数  0x1303 读参数

用法：
  python charge_limit.py            设置阈值（默认 40/70）
  python charge_limit.py 40 80      设置 40% 恢复 / 80% 停止
  python charge_limit.py --status   读当前阈值+模式（带读回验证）
  python charge_limit.py --smart    恢复智能模式（72小时规则）
  python charge_limit.py --full     充满到100%（0/0 -> 0/100）

需要管理员权限（GUI 自动 UAC 提权；计划任务以最高权限运行）。
"""
import json
import os
import subprocess
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
HWMI = os.path.join(HERE, "hwmi.ps1")
LOGFILE = os.path.join(HERE, "guard.log")

MODE_NAMES = {0: "disabled", 1: "home", 2: "office", 3: "travel",
              4: "smart", 5: "highTemp", 6: "acLongTerm"}

# File logging: pythonw.exe has no stdout, so write to guard.log as well.
def log(s):
    print(s)
    try:
        with open(LOGFILE, "a", encoding="utf-8") as f:
            f.write(s + "\n")
    except Exception:
        pass


def hwmi(action, **kwargs):
    """调用 hwmi.ps1，返回解析后的 JSON dict"""
    args = ["powershell", "-NoProfile", "-NonInteractive",
            "-ExecutionPolicy", "Bypass", "-File", HWMI, "-Action", action]
    for k, v in kwargs.items():
        args += ["-" + k, str(v)]
    try:
        p = subprocess.run(args, capture_output=True, text=True, timeout=30,
                           encoding="utf-8", errors="replace",
                           creationflags=0x08000000)  # CREATE_NO_WINDOW
        out = (p.stdout or "").strip()
        if not out:
            return {"ok": False, "error": "no output: " + (p.stderr or "")[:200]}
        return json.loads(out)
    except Exception as e:
        return {"ok": False, "error": str(e)}


def _ts():
    import datetime
    return datetime.datetime.now().strftime("%H:%M:%S")


def set_limit(low, high):
    r = hwmi("set-thresholds", Start=low, End=high)
    if r.get("ok"):
        d = r["data"]
        log("[%s] set %d/%d -> actual %s/%s" % (
            _ts(), low, high, d.get("actual_start"), d.get("actual_end")))
        ok = (d.get("actual_start") == low and d.get("actual_end") == high)
    else:
        log("[%s] set failed: %s" % (_ts(), r.get("error")))
        ok = False
    return ok


def restore_smart():
    """设模式 4（智能），72小时规则；unknown=72 对应 acDuration"""
    r = hwmi("set-mode", Mode=4, Unknown=72, Start=40, End=70)
    if r.get("ok"):
        d = r["data"]
        log("[%s] smart mode -> actual_mode=%s" % (_ts(), d.get("actual_mode")))
    else:
        log("[%s] smart mode failed: %s" % (_ts(), r.get("error")))
    return r.get("ok", False)


def charge_full():
    """恢复充电到100%：Linux驱动 battery_reset 方式 0/0 -> sleep 1s -> 0/100"""
    r = hwmi("resume-full")
    if r.get("ok"):
        d = r["data"]
        log("[%s] resume-full -> actual %s/%s" % (
            _ts(), d.get("actual_start"), d.get("actual_end")))
    else:
        log("[%s] resume-full failed: %s" % (_ts(), r.get("error")))
    return r.get("ok", False)


def status():
    t = hwmi("get-thresholds")
    m = hwmi("get-mode")
    if t.get("ok"):
        d = t["data"]
        mode = m.get("data", {}).get("mode") if m.get("ok") else None
        log("thresholds: start=%s end=%s  mode=%s(%s)" % (
            d.get("start"), d.get("end"), mode, MODE_NAMES.get(mode, "?")))
    else:
        log("read failed: %s" % t.get("error"))


def ensure(low, high, delay=0, checks=1, interval=4):
    """守护用：先读回比对，不符才写。
       delay   = 首次检查前延迟秒数（唤醒后 EC 还没初始化完，写早了会被覆盖）
       checks  = 检查次数（唤醒后阈值是延迟几秒才丢的，要多查几次）
       interval= 每次检查间隔秒数
    """
    import time
    if delay > 0:
        time.sleep(delay)
    for i in range(checks):
        if i > 0:
            time.sleep(interval)
        r = hwmi("get-thresholds")
        d = r.get("data", {}) if r.get("ok") else {}
        start, end = d.get("start"), d.get("end")
        if start == low and end == high:
            log("[%s] ensure %d/%d check %d/%d: OK (%s/%s)" % (
                _ts(), low, high, i + 1, checks, start, end))
            continue
        log("[%s] ensure %d/%d check %d/%d: got %s/%s -> rewrite" % (
            _ts(), low, high, i + 1, checks, start, end))
        set_limit(low, high)


def main():
    args = sys.argv[1:]
    if not args or args[0] == "--status":
        status()
        return
    if args[0] == "--smart":
        restore_smart()
        return
    if args[0] == "--full" or args[0] == "--resume":
        charge_full()
        return
    if args[0] == "--ensure":
        # --ensure <low> <high> [delay] [checks] [interval]
        lo = int(args[1]) if len(args) > 1 and args[1].isdigit() else 40
        hi = int(args[2]) if len(args) > 2 and args[2].isdigit() else 70
        dl = int(args[3]) if len(args) > 3 and args[3].isdigit() else 0
        ck = int(args[4]) if len(args) > 4 and args[4].isdigit() else 1
        iv = int(args[5]) if len(args) > 5 and args[5].isdigit() else 4
        ensure(lo, hi, dl, ck, iv)
        return
    if args[0] == "--ensure-config":
        # Read thresholds from charge_gui.ini so the guard follows GUI changes.
        # --ensure-config [delay] [checks] [interval]
        import configparser
        c = configparser.ConfigParser()
        c.read(os.path.join(HERE, "charge_gui.ini"), encoding="utf-8")
        try:
            lo = int(c.get("charge", "low"))
            hi = int(c.get("charge", "high"))
        except Exception:
            lo, hi = 40, 70
        dl = int(args[1]) if len(args) > 1 and args[1].isdigit() else 0
        ck = int(args[2]) if len(args) > 2 and args[2].isdigit() else 1
        iv = int(args[3]) if len(args) > 3 and args[3].isdigit() else 4
        ensure(lo, hi, dl, ck, iv)
        return
    if len(args) == 2 and args[0].isdigit() and args[1].isdigit():
        set_limit(int(args[0]), int(args[1]))
    else:
        set_limit(40, 70)


if __name__ == "__main__":
    main()
