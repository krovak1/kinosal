import pefile, os, ctypes, glob, urllib.request, zipfile, io
def imps(p):
    pe = pefile.PE(p, fast_load=True); pe.parse_data_directories([1, 13]); return pe
pe = imps("libmpv-2.dll")
print("OS min", pe.OPTIONAL_HEADER.MajorSubsystemVersion, pe.OPTIONAL_HEADER.MinorSubsystemVersion, "size", os.path.getsize("libmpv-2.dll"))
s32 = os.environ["SystemRoot"] + r"\System32"
for kind, attr in (("IMPORT", "DIRECTORY_ENTRY_IMPORT"), ("DELAY", "DIRECTORY_ENTRY_DELAY_IMPORT")):
    for e in getattr(pe, attr, []):
        n = e.dll.decode()
        f = [i.name.decode() if i.name else str(i.ordinal) for i in e.imports]
        big = n.lower() in ("kernel32.dll", "user32.dll", "gdi32.dll", "ntdll.dll")
        print(kind, n, "exists" if os.path.exists(os.path.join(s32, n)) or n.startswith("api-") else "MISSING", len(f), " ".join(f) if len(f) < 45 or not big else " ".join(x for x in f if any(k in x for k in ("Dpi", "Thread", "Virtual", "Pseudo", "Precise"))))
for u in ("https://sdk.lunarg.com/sdk/download/latest/windows/vulkan-runtime-components.zip",):
    try:
        b = urllib.request.urlopen(urllib.request.Request(u, headers={"User-Agent": "curl/8"}), timeout=60).read()
        print("zip", len(b), [(i.filename, i.file_size) for i in zipfile.ZipFile(io.BytesIO(b)).infolist()])
    except Exception as e: print(u, e)
print("load:", ctypes.CDLL(os.path.abspath("libmpv-2.dll")))
