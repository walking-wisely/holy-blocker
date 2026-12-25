import ctypes as C
cf = C.CDLL("/System/Library/Frameworks/CoreFoundation.framework/CoreFoundation")
io = C.CDLL("/usr/lib/libIOReport.dylib")
P = C.c_void_p
def sig(lib, name, res, *args):
    f = getattr(lib, name); f.restype = res; f.argtypes = list(args); return f
mk = sig(cf, "CFStringCreateWithCString", P, P, C.c_char_p, C.c_uint32)
getc = sig(cf, "CFStringGetCString", C.c_bool, P, C.c_char_p, C.c_long, C.c_uint32)
dget = sig(cf, "CFDictionaryGetValue", P, P, P)
alen = sig(cf, "CFArrayGetCount", C.c_long, P)
aat = sig(cf, "CFArrayGetValueAtIndex", P, P, C.c_long)
dcopy = sig(cf, "CFDictionaryCreateMutableCopy", P, P, C.c_long, P)
all_ = sig(io, "IOReportCopyAllChannels", P, C.c_uint64, C.c_uint64)
subscribe = sig(io, "IOReportCreateSubscription", P, P, P, C.POINTER(P), C.c_uint64, P)
sample = sig(io, "IOReportCreateSamples", P, P, P, P)
delta = sig(io, "IOReportCreateSamplesDelta", P, P, P, P)
group = sig(io, "IOReportChannelGetGroup", P, P)
subgroup = sig(io, "IOReportChannelGetSubGroup", P, P)
cname = sig(io, "IOReportChannelGetChannelName", P, P)
unit = sig(io, "IOReportChannelGetUnitLabel", P, P)
fmt = sig(io, "IOReportChannelGetFormat", C.c_int, P)
value = sig(io, "IOReportSimpleGetIntegerValue", C.c_int64, P, C.c_int32)
def s(x):
    if not x: return ""
    b = C.create_string_buffer(512); getc(x, b, 512, 0x08000100); return b.value.decode()
KEY = mk(None, b"IOReportChannels", 0x08000100)

class Reader:
    def __init__(self):
        self.ch = dcopy(None, 0, all_(0, 0))
        out = P()
        self.sub = subscribe(None, self.ch, C.byref(out), 0, None)
        self.sub_ch = out
    def snap(self):
        return sample(self.sub, self.sub_ch, None)
    def diff(self, a, b):
        arr = dget(delta(a, b, None), KEY)
        for i in range(alen(arr)):
            c = aat(arr, i)
            if fmt(c) == 1:
                yield (s(group(c)), s(subgroup(c)), s(cname(c))), value(c, 0), s(unit(c)).strip()
