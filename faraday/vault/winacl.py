"""
Windows access lists: who may open a file or folder. Used through security.py.

``restrict`` leaves the user, the system (so backup and antivirus programs keep
working) and administrators, who can take any file anyway. It replaces whatever
the folder above would pass on.

The user is named by an account number that exists on this PC only. On a drive
that is used with other PCs, or on a network share, such a list would lock the
owner out elsewhere, so ``applies`` says no there and nothing is changed.
"""

import ctypes
import os
import re
from ctypes import wintypes
from functools import lru_cache
from typing import List

_advapi32 = ctypes.WinDLL("advapi32", use_last_error=True)
_kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)

_SE_FILE_OBJECT = 1
_DACL, _PROTECTED_DACL = 0x4, 0x80000000
_TOKEN_QUERY, _TOKEN_USER = 0x8, 1
_FILE_PERSISTENT_ACLS = 0x8
_DRIVE_FIXED = 3
_IOCTL_STORAGE_QUERY_PROPERTY = 0x2D1400
_CARRIED_BUSES = (4, 7, 12)  # FireWire, USB, SD card

# Trustees as Windows abbreviates them: system, administrators (group and built-in account), owner, whoever creates it
_FINE = {"SY", "BA", "LA", "OW", "CO"}
_ACE = re.compile(r"\((\w+);[^;()]*;[^;()]*;[^;()]*;[^;()]*;([^;()]+)")

_kernel32.GetCurrentProcess.restype = wintypes.HANDLE
_kernel32.LocalFree.argtypes = [ctypes.c_void_p]
_kernel32.CloseHandle.argtypes = [wintypes.HANDLE]
_kernel32.CreateFileW.argtypes = [wintypes.LPCWSTR, wintypes.DWORD, wintypes.DWORD, ctypes.c_void_p, wintypes.DWORD,
                                  wintypes.DWORD, wintypes.HANDLE]
_kernel32.CreateFileW.restype = wintypes.HANDLE
_kernel32.DeviceIoControl.argtypes = [wintypes.HANDLE, wintypes.DWORD, ctypes.c_void_p, wintypes.DWORD, ctypes.c_void_p,
                                      wintypes.DWORD, ctypes.POINTER(wintypes.DWORD), ctypes.c_void_p]
_kernel32.GetVolumePathNameW.argtypes = [wintypes.LPCWSTR, wintypes.LPWSTR, wintypes.DWORD]
_kernel32.GetVolumeNameForVolumeMountPointW.argtypes = [wintypes.LPCWSTR, wintypes.LPWSTR, wintypes.DWORD]
_kernel32.GetVolumeInformationW.argtypes = [wintypes.LPCWSTR, wintypes.LPWSTR, wintypes.DWORD,
                                            ctypes.POINTER(wintypes.DWORD), ctypes.POINTER(wintypes.DWORD),
                                            ctypes.POINTER(wintypes.DWORD), wintypes.LPWSTR, wintypes.DWORD]
_kernel32.GetDriveTypeW.argtypes = [wintypes.LPCWSTR]
_advapi32.OpenProcessToken.argtypes = [wintypes.HANDLE, wintypes.DWORD, ctypes.POINTER(wintypes.HANDLE)]
_advapi32.GetTokenInformation.argtypes = [wintypes.HANDLE, ctypes.c_int, ctypes.c_void_p, wintypes.DWORD,
                                          ctypes.POINTER(wintypes.DWORD)]
_advapi32.ConvertSidToStringSidW.argtypes = [ctypes.c_void_p, ctypes.POINTER(ctypes.c_void_p)]
_advapi32.ConvertStringSidToSidW.argtypes = [wintypes.LPCWSTR, ctypes.POINTER(ctypes.c_void_p)]
_advapi32.LookupAccountSidW.argtypes = [wintypes.LPCWSTR, ctypes.c_void_p, wintypes.LPWSTR,
                                        ctypes.POINTER(wintypes.DWORD), wintypes.LPWSTR,
                                        ctypes.POINTER(wintypes.DWORD), ctypes.POINTER(wintypes.DWORD)]
_advapi32.ConvertStringSecurityDescriptorToSecurityDescriptorW.argtypes = [
    wintypes.LPCWSTR, wintypes.DWORD, ctypes.POINTER(ctypes.c_void_p), ctypes.c_void_p]
_advapi32.ConvertSecurityDescriptorToStringSecurityDescriptorW.argtypes = [
    ctypes.c_void_p, wintypes.DWORD, wintypes.DWORD, ctypes.POINTER(ctypes.c_void_p), ctypes.c_void_p]
_advapi32.GetSecurityDescriptorDacl.argtypes = [ctypes.c_void_p, ctypes.POINTER(wintypes.BOOL),
                                                ctypes.POINTER(ctypes.c_void_p), ctypes.POINTER(wintypes.BOOL)]
_advapi32.GetNamedSecurityInfoW.argtypes = [wintypes.LPCWSTR, ctypes.c_int, wintypes.DWORD, ctypes.c_void_p,
                                            ctypes.c_void_p, ctypes.c_void_p, ctypes.c_void_p,
                                            ctypes.POINTER(ctypes.c_void_p)]
_advapi32.GetNamedSecurityInfoW.restype = wintypes.DWORD
_advapi32.SetNamedSecurityInfoW.argtypes = [wintypes.LPCWSTR, ctypes.c_int, wintypes.DWORD, ctypes.c_void_p,
                                            ctypes.c_void_p, ctypes.c_void_p, ctypes.c_void_p]
_advapi32.SetNamedSecurityInfoW.restype = wintypes.DWORD


def _check(ok) -> None:
    if not ok:
        raise ctypes.WinError(ctypes.get_last_error())


def _take_text(pointer: ctypes.c_void_p) -> str:
    try:
        return ctypes.wstring_at(pointer)
    finally:
        _kernel32.LocalFree(pointer)


@lru_cache(maxsize=1)
def user_sid() -> str:
    token, needed, text = wintypes.HANDLE(), wintypes.DWORD(), ctypes.c_void_p()
    _check(_advapi32.OpenProcessToken(_kernel32.GetCurrentProcess(), _TOKEN_QUERY, ctypes.byref(token)))
    try:
        _advapi32.GetTokenInformation(token, _TOKEN_USER, None, 0, ctypes.byref(needed))
        info = ctypes.create_string_buffer(needed.value)
        _check(_advapi32.GetTokenInformation(token, _TOKEN_USER, info, needed, ctypes.byref(needed)))
        sid = ctypes.cast(info, ctypes.POINTER(ctypes.c_void_p))[0]  # TOKEN_USER starts with the SID pointer
        _check(_advapi32.ConvertSidToStringSidW(sid, ctypes.byref(text)))
        return _take_text(text)
    finally:
        _kernel32.CloseHandle(token)


# ------------------------------------------------------------------ which drives

def _is_carried(volume: str) -> bool:
    """True for a drive on a bus meant for plugging in. A USB disk says it is a fixed one, so ask for the bus."""
    name = ctypes.create_unicode_buffer(64)
    if not _kernel32.GetVolumeNameForVolumeMountPointW(volume, name, len(name)):
        return False  # not a disk of its own, for example a folder made into a drive letter
    handle = _kernel32.CreateFileW(name.value.rstrip("\\"), 0, 0x3, None, 3, 0, None)
    if handle in (None, wintypes.HANDLE(-1).value):
        return False
    try:
        query, answer, size = (ctypes.c_uint32 * 3)(), (ctypes.c_uint32 * 256)(), wintypes.DWORD()
        if not _kernel32.DeviceIoControl(handle, _IOCTL_STORAGE_QUERY_PROPERTY, query, ctypes.sizeof(query), answer,
                                         ctypes.sizeof(answer), ctypes.byref(size), None) or size.value < 32:
            return False
        return answer[7] in _CARRIED_BUSES  # STORAGE_DEVICE_DESCRIPTOR.BusType
    finally:
        _kernel32.CloseHandle(handle)


@lru_cache(maxsize=32)
def _volume_applies(volume: str, serial: int, flags: int) -> bool:
    return (bool(flags & _FILE_PERSISTENT_ACLS) and _kernel32.GetDriveTypeW(volume) == _DRIVE_FIXED
            and not _is_carried(volume))


@lru_cache(maxsize=32)
def _volume_of(folder: str) -> str:
    """The root of the drive a folder is on. Remembered because it takes milliseconds; the rest takes microseconds."""
    volume = ctypes.create_unicode_buffer(1024)
    _check(_kernel32.GetVolumePathNameW(folder, volume, len(volume)))
    return volume.value


def applies(path: str) -> bool:
    """True on a drive inside this PC that keeps access lists."""
    if path.startswith("\\\\") and not re.match(r"\\\\[?.]\\[A-Za-z]:", path):
        return False  # a network share: whoever runs it decides, and asking could take seconds
    volume = _volume_of(os.path.dirname(os.path.abspath(path)))
    serial, flags = wintypes.DWORD(), wintypes.DWORD()  # asked every time: another drive may have this letter by now
    if _kernel32.GetDriveTypeW(volume) != _DRIVE_FIXED:
        return False
    _check(_kernel32.GetVolumeInformationW(volume, None, 0, ctypes.byref(serial), None, ctypes.byref(flags),
                                           None, 0))
    return _volume_applies(volume, serial.value, flags.value)


# ------------------------------------------------------------------ access lists

def restrict(path: str, is_folder: bool) -> None:
    """Only the user, the system and administrators. For a folder, also whatever is or will be in it."""
    inherit = "OICI" if is_folder else ""
    sddl = "D:P" + "".join(f"(A;{inherit};FA;;;{who})" for who in ("SY", "BA", user_sid()))
    descriptor, dacl = ctypes.c_void_p(), ctypes.c_void_p()
    present, default = wintypes.BOOL(), wintypes.BOOL()
    _check(_advapi32.ConvertStringSecurityDescriptorToSecurityDescriptorW(sddl, 1, ctypes.byref(descriptor), None))
    try:
        _check(_advapi32.GetSecurityDescriptorDacl(descriptor, ctypes.byref(present), ctypes.byref(dacl),
                                                   ctypes.byref(default)))
        error = _advapi32.SetNamedSecurityInfoW(path, _SE_FILE_OBJECT, _DACL | _PROTECTED_DACL, None, None, dacl, None)
        if error:
            raise ctypes.WinError(error)
    finally:
        _kernel32.LocalFree(descriptor)


def read(path: str) -> str:
    """The access list of ``path`` in Windows' text form (SDDL)."""
    descriptor, text = ctypes.c_void_p(), ctypes.c_void_p()
    error = _advapi32.GetNamedSecurityInfoW(path, _SE_FILE_OBJECT, _DACL, None, None, None, None, ctypes.byref(descriptor))
    if error:
        raise ctypes.WinError(error)
    try:
        _check(_advapi32.ConvertSecurityDescriptorToStringSecurityDescriptorW(descriptor, 1, _DACL, ctypes.byref(text), None))
    finally:
        _kernel32.LocalFree(descriptor)
    return _take_text(text)


def trustees(sddl: str) -> List[str]:
    """Who an access list lets in, as Windows abbreviates them. Entries that deny access do not count."""
    if "NO_ACCESS_CONTROL" in sddl:  # no list at all lets everyone in
        return ["WD"]
    return [who for kind, who in _ACE.findall(sddl) if kind in ("A", "OA", "XA", "ZA")]


def others(path: str) -> List[str]:
    """Everyone let in besides the user, the system and administrators."""
    return [who for who in trustees(read(path)) if who not in _FINE and who != user_sid()]


@lru_cache(maxsize=256)
def name_of(trustee: str) -> str:
    """The name Windows shows for an account, or the account number if it has none."""
    sid = ctypes.c_void_p()
    if not _advapi32.ConvertStringSidToSidW(trustee, ctypes.byref(sid)):
        return trustee
    try:
        name, domain = ctypes.create_unicode_buffer(256), ctypes.create_unicode_buffer(256)
        size, domain_size, kind = wintypes.DWORD(256), wintypes.DWORD(256), wintypes.DWORD()
        found = _advapi32.LookupAccountSidW(None, sid, name, ctypes.byref(size), domain, ctypes.byref(domain_size),
                                            ctypes.byref(kind))
        return name.value if found and name.value else trustee
    finally:
        _kernel32.LocalFree(sid)
