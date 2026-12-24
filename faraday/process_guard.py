"""
Keeps other ordinary programs out of Faraday's memory while it runs (Windows).

``protect()`` is called first thing by the packaged programs:

* Other programs of the same user may see that the process exists, wait for it
  and end it, but may not open it to read or write its memory or to copy its
  handles. Windows checks this whenever a program asks for access.
* If Faraday crashes, the report Windows writes leaves out the heap, which is
  where an open vault lives.

It is a barrier to simple memory readers, not to malware built to get around
it: that can still load code into Faraday through its threads or a Windows
hook. Nor does it stop administrators, or a program that started Faraday itself
and so already holds a handle to it (see SECURITY.md).

It also keeps Windows' Restart Manager, and so Setup, from closing Faraday.
Setup asks the user to do it (AppMutex in packaging/faraday.iss).
"""

import sys

# PROCESS_TERMINATE, PROCESS_QUERY_LIMITED_INFORMATION and SYNCHRONIZE
ALLOWED = 0x0001 | 0x1000 | 0x00100000
_DACL_SECURITY_INFORMATION = 0x4
_TOKEN_QUERY, _TOKEN_USER = 0x8, 1
_WER_FAULT_REPORTING_FLAG_NOHEAP = 1


def _user_sid(advapi32, kernel32) -> str:
    import ctypes
    from ctypes import wintypes
    token, needed, text = wintypes.HANDLE(), wintypes.DWORD(), ctypes.c_void_p()
    if not advapi32.OpenProcessToken(kernel32.GetCurrentProcess(), _TOKEN_QUERY, ctypes.byref(token)):
        raise ctypes.WinError(ctypes.get_last_error())
    try:
        advapi32.GetTokenInformation(token, _TOKEN_USER, None, 0, ctypes.byref(needed))
        info = ctypes.create_string_buffer(needed.value)
        if not advapi32.GetTokenInformation(token, _TOKEN_USER, info, needed, ctypes.byref(needed)):
            raise ctypes.WinError(ctypes.get_last_error())
        sid = ctypes.cast(info, ctypes.POINTER(ctypes.c_void_p))[0]  # TOKEN_USER starts with the SID pointer
        if not advapi32.ConvertSidToStringSidW(ctypes.c_void_p(sid), ctypes.byref(text)):
            raise ctypes.WinError(ctypes.get_last_error())
        try:
            return ctypes.wstring_at(text)
        finally:
            kernel32.LocalFree(text)
    finally:
        kernel32.CloseHandle(token)


def _restrict_access() -> None:
    import ctypes
    from ctypes import wintypes
    advapi32 = ctypes.WinDLL("advapi32", use_last_error=True)
    kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
    kernel32.GetCurrentProcess.restype = wintypes.HANDLE
    kernel32.LocalFree.argtypes = [ctypes.c_void_p]
    kernel32.CloseHandle.argtypes = [wintypes.HANDLE]
    advapi32.OpenProcessToken.argtypes = [wintypes.HANDLE, wintypes.DWORD, ctypes.POINTER(wintypes.HANDLE)]
    advapi32.GetTokenInformation.argtypes = [wintypes.HANDLE, ctypes.c_int, ctypes.c_void_p, wintypes.DWORD,
                                             ctypes.POINTER(wintypes.DWORD)]
    advapi32.ConvertSidToStringSidW.argtypes = [ctypes.c_void_p, ctypes.POINTER(ctypes.c_void_p)]
    advapi32.ConvertStringSecurityDescriptorToSecurityDescriptorW.argtypes = [
        wintypes.LPCWSTR, wintypes.DWORD, ctypes.POINTER(ctypes.c_void_p), ctypes.c_void_p]
    advapi32.SetKernelObjectSecurity.argtypes = [wintypes.HANDLE, wintypes.DWORD, ctypes.c_void_p]
    # The owner of a process can normally rewrite its access list; the entry for OWNER RIGHTS (OW) takes that away.
    sddl = (f"D:P(A;;{ALLOWED:#x};;;OW)(A;;{ALLOWED:#x};;;{_user_sid(advapi32, kernel32)})(A;;GA;;;SY)")
    descriptor = ctypes.c_void_p()
    if not advapi32.ConvertStringSecurityDescriptorToSecurityDescriptorW(sddl, 1, ctypes.byref(descriptor), None):
        raise ctypes.WinError(ctypes.get_last_error())
    try:
        if not advapi32.SetKernelObjectSecurity(kernel32.GetCurrentProcess(), _DACL_SECURITY_INFORMATION, descriptor):
            raise ctypes.WinError(ctypes.get_last_error())
    finally:
        kernel32.LocalFree(descriptor)


def _no_heap_in_crash_reports() -> None:
    import ctypes
    if ctypes.WinDLL("kernel32").WerSetFlags(_WER_FAULT_REPORTING_FLAG_NOHEAP) != 0:
        raise OSError("WerSetFlags failed")


def protect() -> bool:
    """Apply both. Returns False if Windows refused any of it; Faraday runs all the same."""
    if sys.platform != "win32":
        return False
    done = True
    for step in (_restrict_access, _no_heap_in_crash_reports):
        try:
            step()
        except (OSError, AttributeError):
            done = False
    return done
