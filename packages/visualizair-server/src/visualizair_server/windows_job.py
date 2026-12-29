"""A job object of Windows: a process with everything that it starts. Windows has no groups that can be ended as on Linux.

The system ends the job with its last handle. The server has the only one, so the processes end with it even if it is
killed, and whatever they are doing then. While a process handles files it holds one, too: see ``lifeline.py``.
"""

from __future__ import annotations

import ctypes
import subprocess
import uuid
from ctypes import wintypes

_KILL_ON_JOB_CLOSE = 0x2000
_ALL_ACCESS = 0x1F001F
_BASIC_ACCOUNTING, _EXTENDED_LIMITS = 1, 9


class _BasicLimits(ctypes.Structure):
    _fields_ = (
        ("PerProcessUserTimeLimit", wintypes.LARGE_INTEGER),
        ("PerJobUserTimeLimit", wintypes.LARGE_INTEGER),
        ("LimitFlags", wintypes.DWORD),
        ("MinimumWorkingSetSize", ctypes.c_size_t),
        ("MaximumWorkingSetSize", ctypes.c_size_t),
        ("ActiveProcessLimit", wintypes.DWORD),
        ("Affinity", ctypes.c_size_t),
        ("PriorityClass", wintypes.DWORD),
        ("SchedulingClass", wintypes.DWORD),
    )


class _ExtendedLimits(ctypes.Structure):
    _fields_ = (
        ("BasicLimitInformation", _BasicLimits),
        ("IoInfo", ctypes.c_ulonglong * 6),
        ("ProcessMemoryLimit", ctypes.c_size_t),
        ("JobMemoryLimit", ctypes.c_size_t),
        ("PeakProcessMemoryUsed", ctypes.c_size_t),
        ("PeakJobMemoryUsed", ctypes.c_size_t),
    )


class _Accounting(ctypes.Structure):
    _fields_ = (
        ("TotalUserTime", wintypes.LARGE_INTEGER),
        ("TotalKernelTime", wintypes.LARGE_INTEGER),
        ("ThisPeriodTotalUserTime", wintypes.LARGE_INTEGER),
        ("ThisPeriodTotalKernelTime", wintypes.LARGE_INTEGER),
        ("TotalPageFaultCount", wintypes.DWORD),
        ("TotalProcesses", wintypes.DWORD),
        ("ActiveProcesses", wintypes.DWORD),
        ("TotalTerminatedProcesses", wintypes.DWORD),
    )


def _library() -> ctypes.CDLL:
    system = ctypes.WinDLL("kernel32", use_last_error=True)
    system.CreateJobObjectW.argtypes = (ctypes.c_void_p, wintypes.LPCWSTR)
    system.CreateJobObjectW.restype = wintypes.HANDLE
    system.OpenJobObjectW.argtypes = (wintypes.DWORD, wintypes.BOOL, wintypes.LPCWSTR)
    system.OpenJobObjectW.restype = wintypes.HANDLE
    system.SetInformationJobObject.argtypes = (
        *(wintypes.HANDLE, ctypes.c_int),
        *(ctypes.c_void_p, wintypes.DWORD),
    )
    system.QueryInformationJobObject.argtypes = (
        *(wintypes.HANDLE, ctypes.c_int),
        *(ctypes.c_void_p, wintypes.DWORD, ctypes.c_void_p),
    )
    system.AssignProcessToJobObject.argtypes = (wintypes.HANDLE, wintypes.HANDLE)
    system.TerminateJobObject.argtypes = (wintypes.HANDLE, wintypes.UINT)
    system.CloseHandle.argtypes = (wintypes.HANDLE,)
    return system


class Job:
    """Raises ``OSError`` if the system refuses."""

    def __init__(self) -> None:
        self._system = _library()
        #: For ``Hold``. Nobody can guess it.
        self.name = f"Local\\visualizair-{uuid.uuid4().hex}"
        self._handle = self._system.CreateJobObjectW(None, self.name)
        self._check(self._handle)
        limits = _ExtendedLimits()
        limits.BasicLimitInformation.LimitFlags = _KILL_ON_JOB_CLOSE
        self._check(
            self._system.SetInformationJobObject(
                self._handle, _EXTENDED_LIMITS, ctypes.byref(limits), ctypes.sizeof(limits)
            )
        )

    def add(self, process: subprocess.Popen[bytes]) -> None:
        """What it starts from now on belongs to the job, too."""
        self._check(self._system.AssignProcessToJobObject(self._handle, int(process._handle)))

    def count(self) -> int:
        """The processes that run."""
        found = _Accounting()
        self._check(
            self._system.QueryInformationJobObject(
                self._handle, _BASIC_ACCOUNTING, ctypes.byref(found), ctypes.sizeof(found), None
            )
        )
        return found.ActiveProcesses

    def end(self) -> None:
        self._system.TerminateJobObject(self._handle, 1)

    def __del__(self) -> None:
        if handle := getattr(self, "_handle", None):
            self._system.CloseHandle(handle)

    @staticmethod
    def _check(worked: object) -> None:
        if not worked:
            raise ctypes.WinError(ctypes.get_last_error())


class Hold:
    """In a process of the job: keeps the job from ending with the server, until ``release``."""

    def __init__(self, name: str) -> None:
        self._system = _library()
        self._handle = self._system.OpenJobObjectW(_ALL_ACCESS, False, name)  # None if it cannot be had

    def release(self) -> None:
        if self._handle:
            self._system.CloseHandle(self._handle)
            self._handle = None
