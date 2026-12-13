"""One-time install of the YouTube-link fallback on Tyler's PC. Run inside F:\\Apps\\Clipper:
    python install_pc_links.py
It downloads pc_links.py, backs up post_queue.py and adds one call to it. Safe to run twice."""
import os, shutil, sys, urllib.request

BRANCH = "claude/project-thread-ikwilm"
URL = f"https://raw.githubusercontent.com/hilltyler2x/cliponce-worker/{BRANCH}/pc/pc_links.py"
here = os.path.dirname(os.path.abspath(__file__))
pq = os.path.join(here, "post_queue.py")
if not os.path.exists(pq):
    sys.exit("post_queue.py not found. Put this file in F:\\Apps\\Clipper and run it there.")

with urllib.request.urlopen(URL, timeout=60) as r:
    code = r.read().decode("utf-8")
compile(code, "pc_links.py", "exec")
open(os.path.join(here, "pc_links.py"), "w", encoding="utf-8").write(code)
print("pc_links.py saved")

s = open(pq, encoding="utf-8").read()
if "import pc_links" in s:
    print("post_queue.py already calls pc_links, nothing to change")
else:
    anchor = '            note(f"[brands] sync failed: {e}")\n'
    if s.count(anchor) != 1:
        sys.exit("Could not find the brand sync block in post_queue.py. Nothing changed. Send this message to Claude.")
    add = ('        try:  # YouTube links pasted on the account page that the cloud could not download (every 4 minutes)\n'
           '            import pc_links\n'
           '            pc_links.run()\n'
           '        except Exception as e:\n'
           '            note(f"[links] failed: {e}")\n')
    new = s.replace(anchor, anchor + add, 1)
    compile(new, "post_queue.py", "exec")
    shutil.copy(pq, pq + ".bak-20261213")
    open(pq, "w", encoding="utf-8").write(new)
    print("post_queue.py updated (backup: post_queue.py.bak-20261213)")

import pc_links
print(pc_links.run(force=True), "link job(s) sent. All set: your PC now picks up blocked YouTube links every few minutes.")
