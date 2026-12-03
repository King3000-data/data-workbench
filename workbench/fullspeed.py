"""Ask Windows to run this process at full speed.

Data Workbench runs without a console window (pythonw.exe), so Windows 11 treats it as background work. On
processors with performance and efficiency cores, background work is "power throttled": kept on the slow
efficiency cores at low clock speed. That made long jobs on big tables take several times as long as they
should. This turns throttling off for the calling process (the documented SetProcessInformation call; no admin
rights needed). Elsewhere it does nothing.
"""
import os


def full_speed():
    if os.name != 'nt':
        return False
    try:
        import ctypes
        from ctypes import wintypes

        class Throttling(ctypes.Structure):
            _fields_ = [('Version', wintypes.ULONG), ('ControlMask', wintypes.ULONG), ('StateMask', wintypes.ULONG)]

        kernel = ctypes.WinDLL('kernel32', use_last_error=True)
        # declare the types: a process handle is pointer-sized (the pseudo handle -1 must stay 64-bit wide)
        kernel.GetCurrentProcess.restype = wintypes.HANDLE
        kernel.SetProcessInformation.argtypes = [wintypes.HANDLE, ctypes.c_int, ctypes.c_void_p, wintypes.DWORD]
        kernel.SetProcessInformation.restype = wintypes.BOOL
        kernel.SetPriorityClass.argtypes = [wintypes.HANDLE, wintypes.DWORD]
        kernel.SetPriorityClass.restype = wintypes.BOOL
        me = kernel.GetCurrentProcess()
        # ControlMask: execution speed is ours to decide; StateMask 0: never throttle it
        state = Throttling(1, 0x1, 0)
        done = bool(kernel.SetProcessInformation(me, 4, ctypes.byref(state), ctypes.sizeof(state)))  # 4 = ProcessPowerThrottling
        kernel.SetPriorityClass(me, 0x20)  # NORMAL_PRIORITY_CLASS, even when started from a background task
        return done
    except Exception:
        return False


def describe():
    """One line about this computer for logs/update_timing.log: processor, memory, power."""
    import platform
    parts = [platform.platform(), f'{os.cpu_count()} logical processors']
    if os.name == 'nt':
        try:
            import winreg
            with winreg.OpenKey(winreg.HKEY_LOCAL_MACHINE, r'HARDWARE\DESCRIPTION\System\CentralProcessor\0') as key:
                parts.insert(0, winreg.QueryValueEx(key, 'ProcessorNameString')[0].strip())
        except Exception:
            pass
        try:
            import ctypes

            class Power(ctypes.Structure):
                _fields_ = [('ACLineStatus', ctypes.c_byte), ('BatteryFlag', ctypes.c_byte), ('BatteryLifePercent', ctypes.c_byte),
                            ('SystemStatusFlag', ctypes.c_byte), ('BatteryLifeTime', ctypes.c_ulong), ('BatteryFullLifeTime', ctypes.c_ulong)]
            p = Power()
            if ctypes.windll.kernel32.GetSystemPowerStatus(ctypes.byref(p)):
                parts.append({0: 'on battery', 1: 'plugged in'}.get(p.ACLineStatus, 'power unknown')
                             + (', battery saver on' if p.SystemStatusFlag == 1 else ''))
        except Exception:
            pass
    try:
        from .workflow import free_memory
        free = free_memory()
        if free:
            parts.append(f'{free / 1024 ** 3:.1f} GB memory free')
    except Exception:
        pass
    return '; '.join(parts)
