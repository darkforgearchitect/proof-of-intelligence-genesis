"""What this computer has: processor, memory, disk and graphics. Reads only; needs no extra packages."""
from __future__ import annotations
import ctypes
import os
import platform
import shutil
import subprocess
from pathlib import Path

GB = 10**9


def memory():
    """Return (total, available) bytes of RAM."""
    if os.name == 'nt':
        class Status(ctypes.Structure):
            _fields_ = [('length', ctypes.c_ulong), ('load', ctypes.c_ulong), *((name, ctypes.c_ulonglong) for name in ('total', 'available', 'page_total', 'page_available', 'virtual_total', 'virtual_available', 'extended'))]
        status = Status(length=ctypes.sizeof(Status))
        if not ctypes.windll.kernel32.GlobalMemoryStatusEx(ctypes.byref(status)):
            raise ctypes.WinError()
        return status.total, status.available
    try:
        values = {line.split(':')[0]: int(line.split()[1]) * 1024 for line in Path('/proc/meminfo').read_text('ascii').splitlines() if line.endswith('kB')}
        return values['MemTotal'], values['MemAvailable']
    except OSError:
        total = os.sysconf('SC_PAGE_SIZE') * os.sysconf('SC_PHYS_PAGES')
        return total, total // 2  # macOS does not say simply; assume half


def _ask(command):
    options = {'creationflags': subprocess.CREATE_NO_WINDOW} if os.name == 'nt' else {}
    try:
        return subprocess.run(command, capture_output=True, text=True, errors='replace', stdin=subprocess.DEVNULL, timeout=20, **options).stdout.strip()
    except (OSError, subprocess.TimeoutExpired):
        return ''


def _windows(query):
    return [line.strip() for line in _ask(['powershell', '-NoProfile', '-NonInteractive', '-Command', query]).splitlines() if line.strip()]


def processor():
    """Return (name, physical cores or None, threads)."""
    threads = os.cpu_count() or 1
    if os.name == 'nt':
        found = _windows('$p = @(Get-CimInstance Win32_Processor); $p[0].Name; ($p | Measure-Object NumberOfCores -Sum).Sum')
        return (found[0], int(found[1]), threads) if len(found) == 2 and found[1].isdecimal() else (platform.processor(), None, threads)
    try:
        lines = Path('/proc/cpuinfo').read_text('utf-8', 'replace').splitlines()
        name = next((line.split(':', 1)[1].strip() for line in lines if line.startswith('model name')), platform.processor())
        cores = len({tuple(line.split(':', 1)[1].strip() for line in block if line.startswith(('physical id', 'core id'))) for block in _blocks(lines)} - {()})
        return name, cores or None, threads
    except OSError:
        return platform.processor(), None, threads


def _blocks(lines):
    block = []
    for line in [*lines, '']:
        if line.strip():
            block.append(line)
        elif block:
            yield block
            block = []


def graphics():
    if os.name == 'nt':
        return _windows('(Get-CimInstance Win32_VideoController).Name')
    return [line.split(': ', 1)[1] for line in _ask(['lspci']).splitlines() if ' VGA ' in line or ' 3D ' in line]


def detect(state='.'):
    name, cores, threads = processor()
    total, available = memory()
    place = Path(state).resolve()
    while not place.exists():
        place = place.parent
    disk = shutil.disk_usage(place)
    return {'system': platform.platform(), 'processor': name, 'cores': cores, 'threads': threads, 'memory_gb': round(total / GB, 1), 'free_memory_gb': round(available / GB, 1),
            'disk_gb': round(disk.total / GB, 1), 'free_disk_gb': round(disk.free / GB, 1), 'graphics': graphics()}


def workers(each_gb=2):
    """How many compilers can run at once without crowding out memory or every core."""
    return max(1, min(4, (os.cpu_count() or 2) // 2, int(memory()[1] / GB // each_gb)))
