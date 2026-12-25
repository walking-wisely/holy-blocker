"""ctypes reader for the histogram channels of the private libIOReport.

Apple publishes no header for it: every signature here is inferred from use.
"""

import ctypes as C

from .bandwidth import CHANNELS

CORE_FOUNDATION = "/System/Library/Frameworks/CoreFoundation.framework/CoreFoundation"
IOREPORT = "/usr/lib/libIOReport.dylib"
GROUP = ("PMP", "DCS BW")
UTF8 = 0x08000100  # CFString.h, kCFStringEncodingUTF8
STATE_FORMAT = 2  # observed on the histogram channels
P = C.c_void_p


class _Reader:
    def __init__(self, library: str):
        cf, io = C.CDLL(CORE_FOUNDATION), C.CDLL(library)

        def bind(lib, name, result, *arguments):
            function = getattr(lib, name)
            function.restype, function.argtypes = result, list(arguments)
            return function

        make_string = bind(cf, "CFStringCreateWithCString", P, P, C.c_char_p, C.c_uint32)
        self._get_string = bind(cf, "CFStringGetCString", C.c_bool, P, C.c_char_p, C.c_long, C.c_uint32)
        self._dict_get = bind(cf, "CFDictionaryGetValue", P, P, P)
        self._array_count = bind(cf, "CFArrayGetCount", C.c_long, P)
        self._array_at = bind(cf, "CFArrayGetValueAtIndex", P, P, C.c_long)
        copy_dict = bind(cf, "CFDictionaryCreateMutableCopy", P, P, C.c_long, P)
        self._release = bind(cf, "CFRelease", None, P)
        all_channels = bind(io, "IOReportCopyAllChannels", P, C.c_uint64, C.c_uint64)
        subscribe = bind(io, "IOReportCreateSubscription", P, P, P, C.POINTER(P), C.c_uint64, P)
        self._sample = bind(io, "IOReportCreateSamples", P, P, P, P)
        self._delta = bind(io, "IOReportCreateSamplesDelta", P, P, P, P)
        self._group = bind(io, "IOReportChannelGetGroup", P, P)
        self._subgroup = bind(io, "IOReportChannelGetSubGroup", P, P)
        self._name = bind(io, "IOReportChannelGetChannelName", P, P)
        self._format = bind(io, "IOReportChannelGetFormat", C.c_int, P)
        self._state_count = bind(io, "IOReportStateGetCount", C.c_int32, P)
        self._state_name = bind(io, "IOReportStateGetNameForIndex", P, P, C.c_int32)
        self._residency = bind(io, "IOReportStateGetResidency", C.c_int64, P, C.c_int32)

        self._key = make_string(None, b"IOReportChannels", UTF8)
        everything = all_channels(0, 0)
        if not everything:
            raise OSError("IOReport returned no channels")
        self._channels = copy_dict(None, 0, everything)
        self._subscribed = P()
        self._subscription = subscribe(None, self._channels, C.byref(self._subscribed), 0, None)
        if not self._subscription:
            raise OSError("IOReport subscription failed")

    def _text(self, string) -> str:
        buffer = C.create_string_buffer(512)
        if not string or not self._get_string(string, buffer, len(buffer), UTF8):
            return ""
        return buffer.value.decode()

    def snap(self):
        return self._sample(self._subscription, self._subscribed, None)

    def histograms(self, before, after) -> dict[str, list]:
        if not before or not after:
            return {}
        delta = self._delta(before, after, None)
        found = {}
        array = delta and self._dict_get(delta, self._key)
        for index in range(self._array_count(array) if array else 0):
            channel = self._array_at(array, index)
            name = self._text(self._name(channel))
            if (
                name in CHANNELS
                and self._text(self._group(channel)) == GROUP[0]
                and self._text(self._subgroup(channel)) == GROUP[1]
                and self._format(channel) == STATE_FORMAT
            ):
                found[name] = [
                    [self._text(self._state_name(channel, s)), self._residency(channel, s)]
                    for s in range(self._state_count(channel))
                ]
        for reference in (delta, before, after):
            if reference:
                self._release(reference)
        return found


def open_reader(library: str = IOREPORT):
    """(reader, None), or (None, why DRAM traffic cannot be read here)."""
    try:
        reader = _Reader(library)
        if not reader.histograms(reader.snap(), reader.snap()):
            return None, f"no {' / '.join(GROUP)} channel"
    except (OSError, AttributeError) as error:
        return None, f"{type(error).__name__}: {error}"
    return reader, None
