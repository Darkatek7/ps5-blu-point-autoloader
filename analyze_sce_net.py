import struct, sys, os
from elftools.elf.elffile import ELFFile

# Firmware path: CLI arg, or FIRMWARE_DIR env var, or the repo firmware/ dir.
default_dir = os.environ.get("FIRMWARE_DIR",
                             os.path.join(os.path.dirname(os.path.abspath(__file__)), "firmware"))
path = sys.argv[1] if len(sys.argv) > 1 else os.path.join(default_dir, "libSceNet.sprx")
data = open(path,'rb').read()
print("magic:", data[:4], "size:", len(data))
f = ELFFile(open(path,'rb'))
print("class:", f.elfclass, "machine:", hex(f.header['e_machine']))
for seg in f.iter_segments():
    if seg['p_type'] == 'PT_LOAD':
        print(f"LOAD off=0x{seg['p_offset']:x} vaddr=0x{seg['p_vaddr']:x} filesz=0x{seg['p_filesz']:x} memsz=0x{seg['p_memsz']:x} flags={seg['p_flags']}")
for sec in f.iter_sections():
    if sec['sh_addr'] or sec.name in ('.text','.data','.bss','.rodata'):
        print(f"SEC {sec.name:20} addr=0x{sec['sh_addr']:x} off=0x{sec['sh_offset']:x} size=0x{sec['sh_size']:x}")
