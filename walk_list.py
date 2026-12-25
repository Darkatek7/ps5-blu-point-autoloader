import gdb
N = 0x826024000
def rd(addr):
    return int(gdb.parse_and_eval(f"*(unsigned long*){addr:#x}"))
out = open("list_baseline.txt", "w")
head = rd(N + 0x64270)
out.write(f"N={N:#x} head={head:#x}\n")
p = head
seen = set()
for i in range(64):
    if p == 0:
        out.write("END\n"); break
    if p in seen:
        out.write(f"CYCLE at {p:#x}\n"); break
    seen.add(p)
    nxt = rd(p + 0x38); v50 = rd(p + 0x50); v58 = rd(p + 0x58)
    out.write(f"node[{i}] {p:#x} next={nxt:#x} +0x50={v50:#x} +0x58={v58:#x} off={p-N:#x}\n")
    p = nxt
else:
    out.write("LIMIT 64\n")
out.close()
print("written list_baseline.txt")
