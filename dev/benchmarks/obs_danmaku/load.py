"""Wall process time and busiest Windows GPU engine, excluding the capture helper and DWM."""
import ctypes as c
import os
import time


class Item(c.Structure):
    _fields_ = [('name', c.c_wchar_p), ('status', c.c_ulong), ('value', c.c_double)]


def check(result, expected=0):
    if result & 0xffffffff != expected:
        raise OSError(f'PDH status {result & 0xffffffff:#x}')


def gui_cycles():
    kernel = c.windll.kernel32
    kernel.GetCurrentThread.restype = c.c_void_p
    kernel.QueryThreadCycleTime.argtypes = (c.c_void_p, c.POINTER(c.c_ulonglong))
    value = c.c_ulonglong()
    if not kernel.QueryThreadCycleTime(kernel.GetCurrentThread(), c.byref(value)):
        raise c.WinError()
    return value.value


def measure(settle, seconds):
    pdh = c.WinDLL('pdh')
    query, counter = c.c_void_p(), c.c_void_p()
    check(pdh.PdhOpenQueryW(None, 0, c.byref(query)))
    try:
        path = r'\GPU Engine(*)\Utilization Percentage'
        check(pdh.PdhAddEnglishCounterW(query, path, 0, c.byref(counter)))
        check(pdh.PdhCollectQueryData(query))
        start, cpu, cycles = time.perf_counter(), time.process_time(), gui_cycles()
        settle(seconds)
        cycles = gui_cycles() - cycles
        cpu = time.process_time() - cpu
        elapsed = time.perf_counter() - start
        check(pdh.PdhCollectQueryData(query))
        size, count = c.c_ulong(), c.c_ulong()
        read = pdh.PdhGetFormattedCounterArrayW
        check(read(counter, 0x200, c.byref(size), c.byref(count), None), 0x800007D2)
        buffer = c.create_string_buffer(size.value)
        check(read(counter, 0x200, c.byref(size), c.byref(count), buffer))
        items = (Item * count.value).from_buffer(buffer)
        engines = [(item.value, item.name.split('engtype_')[-1]) for item in items
                   if item.name.startswith(f'pid_{os.getpid()}_') and item.status in (0, 1)]
        gpu, engine = max(engines)
        return dict(seconds=round(elapsed, 3), cpu_one_core=round(cpu * 100 / elapsed, 2),
                    gui_mcycles_per_second=round(cycles / elapsed / 1e6, 2),
                    gpu_percent=round(gpu, 2), engine=engine)
    finally:
        pdh.PdhCloseQuery(query)
