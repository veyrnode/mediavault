"""Offer a completed local file through the native Windows Shell."""

import ctypes
import os
from pathlib import Path
from uuid import UUID


_GUID = ctypes.c_byte * 16
_PTR = ctypes.c_void_p
_HRESULT = ctypes.c_long


def _guid(text):
    return _GUID.from_buffer_copy(UUID(text).bytes_le)


def _method(interface, index, return_type, *arguments):
    table = ctypes.cast(interface, ctypes.POINTER(ctypes.POINTER(_PTR)))[0]
    return ctypes.WINFUNCTYPE(return_type, _PTR, *arguments)(table[index])


def _check(result):
    if result < 0:
        raise OSError("Windows could not start the file drag.")


def drag_file(path: Path, window_handle: int) -> bool:
    if os.name != "nt" or not path.is_file():
        return False
    shell = ctypes.windll.shell32
    ole = ctypes.windll.ole32
    ole.OleInitialize.argtypes = [_PTR]
    ole.OleInitialize.restype = _HRESULT
    ole.OleUninitialize.argtypes = []
    ole.OleUninitialize.restype = None
    shell.SHCreateItemFromParsingName.argtypes = [
        ctypes.c_wchar_p, _PTR, ctypes.POINTER(_GUID), ctypes.POINTER(_PTR),
    ]
    shell.SHCreateItemFromParsingName.restype = _HRESULT
    shell.SHDoDragDrop.argtypes = [_PTR, _PTR, _PTR, ctypes.c_ulong, ctypes.POINTER(ctypes.c_ulong)]
    shell.SHDoDragDrop.restype = _HRESULT
    item_id = _guid("43826d1e-e718-42ee-bc55-a1e261c37bfe")
    handler_id = _guid("b8c0bd9f-ed24-455c-83e6-d5390c4fe8c4")
    data_id = _guid("0000010e-0000-0000-c000-000000000046")
    item, data = _PTR(), _PTR()
    _check(ole.OleInitialize(None))
    try:
        _check(shell.SHCreateItemFromParsingName(str(path.resolve(strict=True)), None,
                                                ctypes.byref(item_id), ctypes.byref(item)))
        bind = _method(item, 3, _HRESULT, _PTR, ctypes.POINTER(_GUID),
                       ctypes.POINTER(_GUID), ctypes.POINTER(_PTR))
        _check(bind(item, None, ctypes.byref(handler_id), ctypes.byref(data_id), ctypes.byref(data)))
        effect = ctypes.c_ulong()
        # Restrict the transfer to copy so dropping into Explorer cannot move the library file.
        _check(shell.SHDoDragDrop(window_handle, data, None, 1, ctypes.byref(effect)))
        return bool(effect.value & 1)
    finally:
        if data:
            _method(data, 2, ctypes.c_ulong)(data)
        if item:
            _method(item, 2, ctypes.c_ulong)(item)
        ole.OleUninitialize()
