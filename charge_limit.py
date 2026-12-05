# -*- coding: utf-8 -*-
"""
华为 MagicBook 充电上限守护工具
==============================
通过管家 WmiUtil.dll 的 SetSmartChargeMode 直接写 EC，绕开管家前台。
调用需要管理员权限（计划任务以最高权限运行）。

用法：
  python charge_limit.py            设置阈值（默认 40/70）
  python charge_limit.py 40 80      设置 40% 恢复 / 80% 停止
  python charge_limit.py --status   只读查询当前模式

原理（逆向自 WmiUtil.dll）：
  SetSmartChargeMode(mode, enable, low, high, acDuration)
    mode: 1=home 2=office 3=travel 4=smart 5=highTemp 6=acLongTerm
    low  = 低于此值开始充电
    high = 高于此值停止充电
  EC 状态会被管家退出/休眠/拔电重置，所以需要定时重下。
"""
import ctypes
import sys

WMIUTIL = r"C:\Program Files\Huawei\PCManager\WmiUtil.dll"

MODE_NAMES = {
    1: "home", 2: "office", 3: "travel",
    4: "smart", 5: "highTemp", 6: "acLongTerm",
}


def get_mode(wmi):
    f = getattr(wmi, "?GetSmartChargeMode@BiosWmi@HwSDK@@SAHAEAW4SmartChargeMode@2@@Z")
    f.restype = ctypes.c_int
    f.argtypes = [ctypes.POINTER(ctypes.c_int)]
    v = ctypes.c_int(-1)
    ret = f(ctypes.byref(v))
    return ret, v.value


def set_limit(low, high, mode=1, ac_duration=72):
    # 关键：bool 参数必须为 False 才会把自定义 low/high 写进 EC。
    # enable=True 时 WmiUtil 内部改用预设表(home=40/70)，传入的 low/high 被丢弃。
    # WMI 数据布局(逆向自 0x180004979)：
    #   byte[2]=mode, byte[3]=acDuration, byte[4]=low, byte[5]=high  (bool=False)
    sf = getattr(_wmi(), "?SetSmartChargeMode@BiosWmi@HwSDK@@SAHW4SmartChargeMode@2@_NHHH@Z")
    sf.restype = ctypes.c_int
    sf.argtypes = [ctypes.c_int, ctypes.c_bool, ctypes.c_int, ctypes.c_int, ctypes.c_int]
    r = sf(mode, False, ac_duration, low, high)
    print("[%s] set %d/%d mode=%d ac=%d ret=%d" % (
        __import__("datetime").datetime.now().strftime("%H:%M:%S"),
        low, high, mode, ac_duration, r))
    return r == 0


_wmi_cache = None
def _wmi():
    global _wmi_cache
    if _wmi_cache is None:
        ole32 = ctypes.WinDLL("ole32")
        ole32.CoInitialize(None)
        _wmi_cache = ctypes.WinDLL(WMIUTIL)
    return _wmi_cache


def set_resume(flag):
    """恢复充电开关 (旁路控制): SetResumeChargingFlag(bool)
       True  = 立即恢复充电到 100%（临时退出充电上限）
       False = 不被 EC 支持(-13)，不要用
    """
    sf = getattr(_wmi(), "?SetResumeChargingFlag@BiosWmi@HwSDK@@SAH_N@Z")
    sf.restype = ctypes.c_int
    sf.argtypes = [ctypes.c_bool]
    r = sf(flag)
    print("[%s] SetResumeChargingFlag(%s) ret=%d" % (
        __import__("datetime").datetime.now().strftime("%H:%M:%S"), flag, r))
    return r == 0


def _set_mode(mode, enable, low, high, ac=72):
    sf = getattr(_wmi(), "?SetSmartChargeMode@BiosWmi@HwSDK@@SAHW4SmartChargeMode@2@_NHHH@Z")
    sf.restype = ctypes.c_int
    sf.argtypes = [ctypes.c_int, ctypes.c_bool, ctypes.c_int, ctypes.c_int, ctypes.c_int]
    r = sf(mode, enable, low, high, ac)
    _, after = get_mode(_wmi())
    print("[%s] set mode=%d enable=%s %d/%d ret=%d mode_now=%s" % (
        __import__("datetime").datetime.now().strftime("%H:%M:%S"),
        mode, enable, low, high, r, MODE_NAMES.get(after, after)))
    return r == 0


def restore_smart():
    """恢复系统默认的智能充电模式 (mode=4, enable=True) → 72小时规则管理"""
    return _set_mode(4, True, 40, 70, 72)


def charge_full():
    """差旅模式 (mode=3, 95/100) → 充满到100%，可靠替代 SetResumeChargingFlag"""
    return _set_mode(3, True, 95, 100, 72)


def main():
    args = sys.argv[1:]
    if not args or args[0] == "--status":
        ret, mode = get_mode(_wmi())
        print("GetSmartChargeMode ret=%d mode=%d (%s)" % (
            ret, mode, MODE_NAMES.get(mode, "unknown")))
        return
    if args[0] == "--resume-status":
        gf = getattr(_wmi(), "?GetResumeChargingFlag@BiosWmi@HwSDK@@SAHAEA_N@Z")
        gf.restype = ctypes.c_int
        gf.argtypes = [ctypes.POINTER(ctypes.c_bool)]
        v = ctypes.c_bool(False)
        r = gf(ctypes.byref(v))
        print("GetResumeChargingFlag ret=%d flag=%s" % (r, v.value))
        return
    if args[0] == "--resume":
        set_resume(True)
        return
    if args[0] == "--no-resume":
        set_resume(False)
        return
    if args[0] == "--smart":
        restore_smart()
        return
    if args[0] == "--full":
        charge_full()
        return
    if len(args) == 2 and args[0].isdigit() and args[1].isdigit():
        set_limit(int(args[0]), int(args[1]))
    else:
        set_limit(40, 70)


if __name__ == "__main__":
    main()
