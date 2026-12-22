#!/usr/bin/env python3
"""Release gate for source, imports, assets, metadata and workflow structure."""
from __future__ import annotations
import argparse
import ast
import compileall
import json
from pathlib import Path
import re
import sys

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT))


def main():
    parser=argparse.ArgumentParser()
    parser.add_argument("--version",required=True)
    args=parser.parse_args()
    checks=[]
    def check(value,label):
        if not value: raise AssertionError(label)
        checks.append(label)
    check(compileall.compile_dir(str(ROOT),quiet=1,
          rx=re.compile(r"[\\/](?:\.git|validation|__pycache__)[\\/]")),"All Python syntax")
    from packaging.version import Version
    from packaging.requirements import Requirement
    for line in (ROOT/"requirements.txt").read_text(encoding="utf-8").splitlines():
        if line.strip() and not line.lstrip().startswith("#"):
            Requirement(line)
    checks.append("Dependency requirement syntax")
    from jarvis_version import VERSION, BUILD, CHANNEL
    check(str(Version(args.version))==VERSION,"Prepared release version matches request")
    check(CHANNEL=="preview" and "desktop." in BUILD,"Canonical build identity")
    import gui_reference_release_1312
    import gui_reference_final_1312
    import gui_conversation_shell
    import gui_reference_exact_v3
    import gui
    from jarvis_voice_lifecycle_136 import VoiceLifecycle136Mixin
    check(issubclass(gui_reference_release_1312.JarvisGUI, gui_reference_final_1312.JarvisGUI),
          "Release shell preserves approved 1.3.12 reference shell inheritance")
    check(issubclass(gui_reference_final_1312.JarvisGUI, gui_conversation_shell.JarvisGUI),
          "Final reference shell preserves production conversation shell inheritance")
    check(issubclass(gui_conversation_shell.JarvisGUI, gui_reference_exact_v3.JarvisGUI),
          "Stable shell preserves responsive UI inheritance")
    check(gui_reference_exact_v3.JarvisGUI.__bases__==(gui.JarvisGUI,),
          "Responsive UI keeps single controller inheritance")
    check(gui_conversation_shell.JarvisGUI.__bases__==(VoiceLifecycle136Mixin, gui_reference_exact_v3.JarvisGUI),
          "Stable shell composes exactly one voice lifecycle owner")
    check(gui_conversation_shell.JarvisGUI.mro().count(VoiceLifecycle136Mixin)==1,
          "Voice lifecycle mixin is unique in shell MRO")
    from jarvis_ui_render import OrbRenderer
    image=OrbRenderer().render(100,.5)
    check(image.size==(100,100) and image.mode=="RGBA","Procedural 3D renderer imports and renders")
    from PIL import Image
    for name in ("jarvis.ico","installer/jarvis_small.png","installer/jarvis_wizard.png"):
        with Image.open(ROOT/name) as asset:
            asset.verify()
        checks.append("Decoded asset: "+name)
    from jarvis_reference_orb import load_orb_image
    legacy=load_orb_image()
    legacy.load()
    check(legacy.width>0 and legacy.height>0,"Retained legacy orb asset decodes")
    reference_asset = ROOT / "data" / "jarvis_reference_scene_1440p.jpg"
    check(reference_asset.is_file(),"Prepared 1.3.12 reference scene is staged")
    with Image.open(reference_asset) as asset:
        check(tuple(asset.size)==(2560,1440) and str(asset.format or "").upper()=="JPEG",
              "Prepared reference scene decodes at 2560x1440")
    for path in sorted(ROOT.glob("*.json")):
        json.loads(path.read_text(encoding="utf-8-sig"))
    checks.append("Root JSON metadata syntax")
    entry=(ROOT/"main.py").read_text(encoding="utf-8")
    ast.parse(entry)
    check("from gui_reference_release_1312 import JarvisGUI" in entry,"Canonical prepared entry point")
    check(entry.index("multiprocessing.freeze_support()") < entry.index("app = JarvisGUI("),
          "Frozen worker dispatch precedes GUI construction")
    import yaml
    for path in sorted((ROOT/".github"/"workflows").glob("*.yml")):
        data=yaml.load(path.read_text(encoding="utf-8"),Loader=yaml.BaseLoader)
        check(isinstance(data,dict) and "jobs" in data and "on" in data,"Workflow parses: "+path.name)
    if sys.platform=="win32":
        import voice_engine, sounddevice, vosk, webrtcvad, _webrtcvad
        import pystray._win32, send2trash
        checks.append("Windows production voice/tray imports")
    result={"ok":True,"version":VERSION,"build":BUILD,"checks":checks,
            "note":"Live microphone, neural TTS and physical monitor transitions require device acceptance testing."}
    out=ROOT/"validation";out.mkdir(exist_ok=True)
    (out/"preflight-report.json").write_text(json.dumps(result,indent=2,ensure_ascii=False),encoding="utf-8")
    print(f"JARVIS UI PREFLIGHT: PASS ({len(checks)} checks)")


if __name__=="__main__":
    main()
