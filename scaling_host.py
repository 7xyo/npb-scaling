"""Host topology and memory limits used by the benchmark runner."""
import os
import platform
import re
from pathlib import Path


def cpu_list(spec):
    result = set()
    for token in spec.strip().split(","):
        limits = token.split("-")
        first, last = int(limits[0]), int(limits[-1])
        if len(limits) > 2 or first < 0 or last < first:
            raise ValueError(f"invalid CPU range {token}")
        result.update(range(first, last + 1))
    return result


def physical_cpus(sysfs=None, allowed=None):
    if sysfs is None and os.name == "nt":
        return windows_physical_cpus()
    if sysfs is None:
        sysfs = Path("/sys/devices/system/cpu")
    allowed = os.sched_getaffinity(0) if allowed is None else allowed
    available = sorted(allowed & cpu_list((sysfs / "online").read_text()))
    groups = {}
    for cpu in available:
        topology = sysfs / f"cpu{cpu}" / "topology"
        siblings = topology / "core_cpus_list"
        if not siblings.is_file():
            siblings = topology / "thread_siblings_list"
        if not siblings.is_file():
            raise ValueError(f"Linux did not expose physical-core topology for CPU {cpu}")
        group = tuple(sorted(cpu_list(siblings.read_text())))
        if cpu not in group:
            raise ValueError(f"inconsistent sibling list for CPU {cpu}")
        groups.setdefault(group, []).append(cpu)
    if not groups:
        raise ValueError("no online physical cores available in the process affinity mask")
    return list(groups.values())


def memory_budget():
    if os.name == "nt":
        return windows_memory_budget()

    import resource

    info = Path("/proc/meminfo").read_text()
    limits = [int(re.search(r"^MemAvailable:\s+(\d+)", info, re.M)[1]) * 1024]
    address_space = resource.getrlimit(resource.RLIMIT_AS)[0]
    if address_space != resource.RLIM_INFINITY:
        limits.append(address_space)
    root = Path("/sys/fs/cgroup")
    for line in Path("/proc/self/cgroup").read_text().splitlines():
        if line.startswith("0::"):
            group = root / line[3:].lstrip("/")
            while group.is_relative_to(root):
                limit = group / "memory.max"
                if limit.is_file() and limit.read_text().strip() != "max":
                    usage = int((group / "memory.current").read_text())
                    limits.append(max(0, int(limit.read_text()) - usage))
                group = group.parent
    return int(0.8 * min(limits))


def cpu_vendor():
    if os.name == "nt":
        import winreg
        try:
            with winreg.OpenKey(winreg.HKEY_LOCAL_MACHINE,
                                r"HARDWARE\DESCRIPTION\System\CentralProcessor\0") as key:
                vendor = winreg.QueryValueEx(key, "VendorIdentifier")[0]
        except OSError:
            return "unknown"
    else:
        vendor = next((line.partition(":")[2].strip() for line in
                       Path("/proc/cpuinfo").read_text().splitlines()
                       if line.startswith("vendor_id")), "")
    return {"GenuineIntel": "intel", "AuthenticAMD": "amd"}.get(vendor, "unknown")


def power_source(root=Path("/sys/class/power_supply")):
    """Return only a power source we can identify from the OS."""
    if os.name == "nt":
        import ctypes as c
        status = (c.c_ubyte * 12)()  # SYSTEM_POWER_STATUS starts with ACLineStatus.
        if c.windll.kernel32.GetSystemPowerStatus(status):
            return {0: "battery", 1: "AC"}.get(status[0], "unknown")
        return "unknown"
    try:
        supplies = [(path, (path / "type").read_text().strip()) for path in root.iterdir()]
        if any(kind in ("Mains", "USB", "USB_C", "USB_PD") and
               (path / "online").read_text().strip() == "1" for path, kind in supplies):
            return "AC"
        if any(kind == "Battery" and (path / "status").read_text().strip() == "Discharging"
               for path, kind in supplies):
            return "battery"
    except OSError:
        pass
    return "unknown"


def cpu_model():
    if os.name == "nt":
        import winreg

        try:
            with winreg.OpenKey(winreg.HKEY_LOCAL_MACHINE,
                                r"HARDWARE\DESCRIPTION\System\CentralProcessor\0") as key:
                return winreg.QueryValueEx(key, "ProcessorNameString")[0].strip()
        except OSError:
            return platform.processor() or platform.machine()
    for line in Path("/proc/cpuinfo").read_text().splitlines():
        if line.startswith("model name"):
            return line.partition(":")[2].strip()
    return platform.machine()


def windows_core_groups(topology, allowed_mask):
    """Read variable-sized Win32 topology records for one x64 processor group."""
    import struct

    groups = []
    offset = 0
    while offset < len(topology):
        if len(topology) - offset < 8:
            raise ValueError("invalid Windows CPU topology record")
        relation, length = struct.unpack_from("<II", topology, offset)
        if relation != 0 or not 48 <= length <= len(topology) - offset:
            raise ValueError("invalid Windows physical-core topology record")
        # PROCESSOR_RELATIONSHIP.GroupCount and the first GROUP_AFFINITY.
        group_count, mask, group = struct.unpack_from("<HQH", topology, offset + 30)
        if group_count != 1 or group != 0:
            raise ValueError("this Windows build supports one processor group")
        mask &= allowed_mask
        if mask:
            groups.append([cpu for cpu in range(64) if mask & (1 << cpu)])
        offset += length
    if not groups:
        raise ValueError("no physical cores available in the Windows process affinity mask")
    return sorted(groups)


def windows_physical_cpus():
    import ctypes as c
    from ctypes import wintypes as w

    win = c.WinDLL("kernel32", use_last_error=True)
    win.GetActiveProcessorGroupCount.restype = w.WORD
    if win.GetActiveProcessorGroupCount() != 1:
        raise ValueError("this Windows build supports one processor group")

    win.GetCurrentProcess.restype = w.HANDLE
    mask_pointer = c.POINTER(c.c_size_t)
    win.GetProcessAffinityMask.argtypes = (w.HANDLE, mask_pointer, mask_pointer)
    win.GetProcessAffinityMask.restype = w.BOOL
    allowed, system = c.c_size_t(), c.c_size_t()
    if not win.GetProcessAffinityMask(win.GetCurrentProcess(), c.byref(allowed), c.byref(system)):
        raise c.WinError(c.get_last_error())

    query = win.GetLogicalProcessorInformationEx
    query.argtypes = (c.c_int, c.c_void_p, c.POINTER(w.DWORD))
    query.restype = w.BOOL
    size = w.DWORD()
    if not query(0, None, c.byref(size)) and c.get_last_error() != 122:
        raise c.WinError(c.get_last_error())
    buffer = c.create_string_buffer(size.value)
    if not query(0, buffer, c.byref(size)):
        raise c.WinError(c.get_last_error())
    return windows_core_groups(buffer.raw[:size.value], allowed.value & system.value)


def windows_memory_budget():
    import ctypes as c
    from ctypes import wintypes as w

    class MemoryStatus(c.Structure):
        _fields_ = [("length", w.DWORD), ("load", w.DWORD)] + [
            (name, c.c_uint64) for name in ("total_physical", "available_physical",
                                           "total_commit", "available_commit",
                                           "total_virtual", "available_virtual", "extended_virtual")]

    win = c.WinDLL("kernel32", use_last_error=True)
    win.GlobalMemoryStatusEx.argtypes = (c.POINTER(MemoryStatus),)
    win.GlobalMemoryStatusEx.restype = w.BOOL
    status = MemoryStatus(length=c.sizeof(MemoryStatus))
    if not win.GlobalMemoryStatusEx(c.byref(status)):
        raise c.WinError(c.get_last_error())
    return 4 * min(status.available_physical, status.available_commit,
                   status.available_virtual) // 5
