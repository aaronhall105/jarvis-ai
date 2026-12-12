"""Guest-only independent semantic oracle for the retained speech candidate."""

from __future__ import annotations

import json
import os
from pathlib import Path
import subprocess
import time

from tools.supervised_development_staging_io import read_json, unique, save_new

ORACLE_ROOT = Path("/home/aaron/.local/share/jarvis-staging/oracle")
ORIGINAL = Path("/home/aaron/jarvis-unified-production-worktree/bridge/app/speech_corrections.py")

PROBE = """import asyncio,json,tempfile,sys
sys.path[:0]=['/workspace','/workspace/bridge']
from app.speech_corrections import SpeechCorrectionEngine
async def main():
    result={}
    for name,wrong,text in [('whole_word','hall','The HALL is quiet'),('multiword','big hall','The BIG HALL is quiet'),('quoted',"'hall'","The 'hall' is quiet"),('hyphen','-hall','The -hall is quiet')]:
        with tempfile.TemporaryDirectory() as d:
            e=SpeechCorrectionEngine(d+'/speech.sqlite3')
            await e.learn_explicit('When I say '+wrong+', I mean lounge','owner',{'lounge'})
            result[name]=(await e.apply(text,'owner'))[0]
    print(json.dumps(result))
asyncio.run(main())
"""


def probe(root):
    from tools.supervised_development_environment import verify_worker_environment
    from tools.supervised_development_worker import BoundedDevelopmentWorker

    if os.getuid() != 1000:
        raise RuntimeError("independent_oracle_identity")
    worker = BoundedDevelopmentWorker(root, worktree_root=root.parent)
    code, output = worker._sandbox_run(
        root,
        [str(verify_worker_environment()), "-I", "-B", "-c", PROBE],
        time.monotonic() + 20,
        verification=True,
    )
    if code:
        raise RuntimeError("semantic_oracle_failed:" + output[-2000:])
    return json.loads(output)


def retained_oracle(retained, evidence):
    from tools.supervised_development_staging_guest import guest_gate, LIB, require

    guest_gate(root=True)
    evidence.mkdir()
    root = ORACLE_ROOT
    root.mkdir()
    values = read_json(retained)
    require(
        set(values)
        == {"bridge/app/speech_corrections.py", "bridge/tests/test_speech_corrections.py"},
        "oracle_scope",
    )
    outputs = {}
    for kind in ("original", "candidate"):
        tree = root / kind
        (tree / "bridge/app").mkdir(parents=True)
        src = ORIGINAL
        (tree / "bridge/app/speech_corrections.py").write_text(
            src.read_text() if kind == "original" else values["bridge/app/speech_corrections.py"]
        )
        for directory in (root, tree, tree / "bridge", tree / "bridge/app"):
            directory.chmod(0o755)
        (tree / "bridge/app/speech_corrections.py").chmod(0o444)
        p = subprocess.run(
            [
                "/usr/bin/python3",
                "-I",
                "-B",
                "-c",
                "import sys,json;sys.path.insert(0,"
                + repr(str(LIB))
                + ");from pathlib import Path;from tools.supervised_development_staging_oracle import probe;print(json.dumps(probe(Path(sys.argv[1]))))",
                str(tree),
            ],
            user=1000,
            group=1000,
            extra_groups=[],
            capture_output=True,
            text=True,
            timeout=30,
            env={"PATH": "/usr/bin:/bin", "LANG": "C.UTF-8", "HOME": "/nonexistent"},
        )
        save_new(
            evidence / (kind + ".json"),
            {"exit": p.returncode, "stdout": p.stdout, "stderr": p.stderr},
        )
        require(p.returncode == 0, "oracle_process:" + p.stderr[-2000:])
        observation = json.loads(p.stdout, object_pairs_hook=unique)
        require(
            isinstance(observation, dict)
            and set(observation) == {"whole_word", "multiword", "quoted", "hyphen"}
            and all(isinstance(v, str) for v in observation.values()),
            "oracle_observation",
        )
        outputs[kind] = observation
    differences = [
        name
        for name in outputs["original"]
        if outputs["original"][name] != outputs["candidate"][name]
    ]
    return {
        "regressions_detected": bool(differences),
        "differences": differences,
        "observations": outputs,
        "authority": "independent staging semantic oracle; never changes production task outcome",
    }
