# -*- coding: utf-8 -*-
"""
华为笔记本充电阈值 - 提权探测脚本 v2
用途：验证管理员权限下能否通过管家 WMI 接口读写 EC 充电阈值
模式表（从 WmiUtil.dll 0x1800127a0 逆向）：
  1=home(40/70) 2=office(70/90) 3=travel(95/100)
  4=smart(40/70) 5=highTemp(40/70) 6=acLongTerm(40/70)
"""
import ctypes

WMIUTIL = r"C:\Program Files\Huawei\PCManager\WmiUtil.dll"
HAL = r"C:\Program Files\Huawei\PCManager\HardwareHal.dll"

def probe():
    print("=== Charge Threshold Probe v2 ===")
    admin = bool(ctypes.windll.shell32.IsUserAnAdmin())
    print("IsAdmin:", admin)
    if not admin:
        print(">>> 请在【管理员身份】的 PowerShell 里运行本脚本")
        return

    ole32 = ctypes.WinDLL("ole32")
    ole32.CoInitialize(None)
    wmi = ctypes.WinDLL(WMIUTIL)

    # 只读：当前模式
    f = getattr(wmi, "?GetSmartChargeMode@BiosWmi@HwSDK@@SAHAEAW4SmartChargeMode@2@@Z")
    f.restype = ctypes.c_int
    f.argtypes = [ctypes.POINTER(ctypes.c_int)]
    v = ctypes.c_int(-1)
    r = f(ctypes.byref(v))
    print("GetSmartChargeMode  ret=%s  mode=%s" % (r, v.value))

    # 设置：家用模式 (mode=1, enable=true, low=40, high=70, acDuration=72)
    print("\n--- SetSmartChargeMode(home=1, enable=True, 40, 70, 72) ---")
    sf = getattr(wmi, "?SetSmartChargeMode@BiosWmi@HwSDK@@SAHW4SmartChargeMode@2@_NHHH@Z")
    sf.restype = ctypes.c_int
    sf.argtypes = [ctypes.c_int, ctypes.c_bool, ctypes.c_int, ctypes.c_int, ctypes.c_int]
    r = sf(1, True, 40, 70, 72)
    print("SetSmartChargeMode returned:", r)

    # 读回验证
    v2 = ctypes.c_int(-1)
    r2 = f(ctypes.byref(v2))
    print("GetSmartChargeMode after  ret=%s  mode=%s" % (r2, v2.value))

    # 用 GetChargeThreshold 读回阈值（管理员下）
    print("\n--- GetChargeThreshold readback ---")
    try:
        hal = ctypes.WinDLL(HAL)
        gf = getattr(hal, "?GetChargeThreshold@Battery@@QEAA_NAEAUStBatteryChangeThresholdLimit@@@Z")
        gf.restype = ctypes.c_bool
        gf.argtypes = [ctypes.c_void_p, ctypes.c_void_p]
        this = ctypes.create_string_buffer(16)
        buf = ctypes.create_string_buffer(64)
        ok = gf(ctypes.cast(this, ctypes.c_void_p), ctypes.cast(buf, ctypes.c_void_p))
        print("GetChargeThreshold ret=", ok, " bytes=", buf.raw[:4].hex(" "))
    except Exception as e:
        print("GetChargeThreshold EXC:", e)

    print("\n=== DONE ===")

if __name__ == "__main__":
    probe()
