import os
import gdb
# PID to attach to: set TARGET_PID in the environment before `gdb -x gdb_catch.py`
# (defaults to the previously-used 58 for convenience).
pid = os.environ.get("TARGET_PID", "58")
gdb.execute("set confirm off")
gdb.execute("handle SIGSTOP nostop noprint pass")
gdb.execute(f"attach {pid}")
gdb.execute("continue")
print("=== CRASH STOPPED ===", flush=True)
gdb.execute("info registers rip rsp r13 rbx")
gdb.execute("bt 10")
gdb.execute("x/4i $pc-8")
print("=== END ===", flush=True)
