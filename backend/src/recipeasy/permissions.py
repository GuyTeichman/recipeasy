"""Who may open a folder: copying that from one folder to another, for a restore (`backup.py`).

Elsewhere than on Windows it is the folder's mode. On Windows it is its access list, which Python has no function for.
`tempfile.mkdtemp` gives a folder one of its own (its owner, the system and administrators), which it keeps when it is
moved, and which its files inherit; and a folder made with administrator rights is owned by the administrators, so the
user who made it cannot open it without them.
"""

import shutil
import sys
from pathlib import Path


def copy_permissions(source: Path, target: Path) -> None:
    """Let the same people open the folder `target`, and what is in it on Windows, as `source`. OSError if it fails."""
    if sys.platform == 'win32':
        _copy_access_list(str(source), str(target))
    else:
        shutil.copymode(source, target)


if sys.platform == 'win32':
    import ctypes
    from ctypes import wintypes

    _FILE_OBJECT = 1  # SE_OBJECT_TYPE
    _DACL = 0x00000004  # SECURITY_INFORMATION: the access list alone, not the owner
    _PROTECTED, _UNPROTECTED = 0x80000000, 0x20000000  # the same: whether it inherits from the folder above
    _IS_PROTECTED = 0x1000  # SECURITY_DESCRIPTOR_CONTROL

    _advapi32 = ctypes.WinDLL('advapi32')
    _advapi32.GetNamedSecurityInfoW.argtypes = [
        wintypes.LPCWSTR,
        ctypes.c_int,
        wintypes.DWORD,
        ctypes.c_void_p,
        ctypes.c_void_p,
        ctypes.POINTER(ctypes.c_void_p),
        ctypes.c_void_p,
        ctypes.POINTER(ctypes.c_void_p),
    ]
    _advapi32.GetNamedSecurityInfoW.restype = wintypes.DWORD
    _advapi32.SetNamedSecurityInfoW.argtypes = [
        wintypes.LPCWSTR,
        ctypes.c_int,
        wintypes.DWORD,
        ctypes.c_void_p,
        ctypes.c_void_p,
        ctypes.c_void_p,
        ctypes.c_void_p,
    ]
    _advapi32.SetNamedSecurityInfoW.restype = wintypes.DWORD
    _advapi32.GetSecurityDescriptorControl.argtypes = [
        ctypes.c_void_p,
        ctypes.POINTER(wintypes.WORD),
        ctypes.POINTER(wintypes.DWORD),
    ]
    _advapi32.GetSecurityDescriptorControl.restype = wintypes.BOOL
    _kernel32 = ctypes.WinDLL('kernel32')
    _kernel32.LocalFree.argtypes = [ctypes.c_void_p]
    _kernel32.LocalFree.restype = ctypes.c_void_p

    def _copy_access_list(source: str, target: str) -> None:
        access, descriptor = ctypes.c_void_p(), ctypes.c_void_p()
        failed = _advapi32.GetNamedSecurityInfoW(
            source, _FILE_OBJECT, _DACL, None, None, ctypes.byref(access), None, ctypes.byref(descriptor)
        )
        if failed:
            raise ctypes.WinError(failed)
        try:
            control, revision = wintypes.WORD(), wintypes.DWORD()
            if not _advapi32.GetSecurityDescriptorControl(descriptor, ctypes.byref(control), ctypes.byref(revision)):
                raise OSError('GetSecurityDescriptorControl failed')
            if not access:  # a drive without access lists; set as one, this would let everyone in
                return
            inherits = _PROTECTED if control.value & _IS_PROTECTED else _UNPROTECTED
            # Windows passes the change on to what is in the folder and inherits from it.
            failed = _advapi32.SetNamedSecurityInfoW(target, _FILE_OBJECT, _DACL | inherits, None, None, access, None)
            if failed:
                raise ctypes.WinError(failed)
        finally:
            _kernel32.LocalFree(descriptor)
