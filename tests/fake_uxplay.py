"""Stands in for UxPlay: same first log line, then a window like the phone's video."""
import sys, time, tkinter as tk
mode = sys.argv[1]
if mode == "crash":
    print("dnssd_register_raop failed with error code -65537", flush=True); sys.exit(1)
if mode == "novideo":
    print("Initialized server socket(s)\nerror: failed to create video pipeline", flush=True); time.sleep(60)
print("Initialized server socket(s)", flush=True)
time.sleep(1.2)
root = tk.Tk(); root.geometry("640x360+80+80")
root.after(6000, root.destroy)  # the phone disconnects
root.mainloop()
time.sleep(60)
