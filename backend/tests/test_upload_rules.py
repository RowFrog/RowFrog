"""Stale copies rules 2 and 3 (test plan rows 39 and 40) for scripts/publish_static.py.

Rule 2: every file the publisher puts in the site folder reaches the uploader (PUBLISH_UPLOAD),
so it goes online in this run and not only with the Pi's full copy afterwards.
Rule 3: a file that names other files (an index, a lake's satellite file) goes up after them,
so a phone never reads a name before the file behind it is online.

The stale copies audit (12 Dec 2026) found both broken in places that bypassed write():
the weather maps, the satellite pictures and the ice map. Those places have their own tests
in test_publish.py. The checks here read the publisher's code, so a new place that writes a
file, or names one, fails here until it says how its files go online.
"""

import ast
import importlib.util
from pathlib import Path

SCRIPT = Path(__file__).resolve().parents[2] / "scripts" / "publish_static.py"

_spec = importlib.util.spec_from_file_location("publish_static", SCRIPT)
publish = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(publish)

# Calls that put a file on disk (pathlib, shutil, os, open for writing).
WRITE_METHODS = {"write_bytes", "write_text", "rename", "symlink_to", "copytree", "copy", "copy2", "copyfile", "move"}

# Functions that write a site file and hand it to the uploader themselves.
UPLOADS_ITS_FILES = {
    "write": "this_run.uploader.add after each changed file",
    "publish_ice_map": "_upload(ice.png)",
    "_commit_staged": "_upload for each staged file and tile",
}
# Functions that write site files only under _staged() names; _commit_staged puts them in place and uploads them.
WRITES_STAGED = {"_picture_entry", "_sharp"}
# Functions that write only outside the site folder: nothing of theirs is published.
NOT_PUBLISHED = {
    "State._save": "run state next to --state",
    "_write_whole": "helper for the state files",
    "save_ice_kept": "kept satellite ice in the state folder",
    "dwd_ladder_shadow": "comparison log in the state folder",
    "_append_json_line": "the DWD lakes shadow's comparison log in the state folder",
    "_keep_deferred": "this_run.deferred_pictures list in the state folder",
    "Uploader.send": "temporary list of files for PUBLISH_UPLOAD",
    "record_deleted_files": "site_files and deleted_files lists in the state folder",
}

# Calls that hand a file to the uploader, that send what is waiting, and that write a file naming others.
UPLOAD_CALLS = {"_upload", "_commit_staged"}
SEND_CALLS = {"_upload_waiting"}
NAMING_CALLS = {"write"}


def _functions(tree, prefix=""):
    for node in tree.body:
        if isinstance(node, ast.FunctionDef | ast.AsyncFunctionDef):
            yield prefix + node.name, node
        elif isinstance(node, ast.ClassDef):
            yield from _functions(node, node.name + ".")


def _is_write(node: ast.Call) -> bool:
    f = node.func
    if isinstance(f, ast.Attribute):
        # os.replace(a, b) and path.replace(target); str.replace has two arguments, datetime.replace keywords.
        replace = f.attr == "replace" and (
            (isinstance(f.value, ast.Name) and f.value.id == "os") or (len(node.args) == 1 and not node.keywords)
        )
        return f.attr in WRITE_METHODS or f.attr == "NamedTemporaryFile" or replace
    if isinstance(f, ast.Name):
        mode = node.args[1] if len(node.args) > 1 else None
        opened = f.id == "open" and isinstance(mode, ast.Constant) and bool(set(str(mode.value)) & set("wax"))
        return opened or f.id == "_write_whole"
    return False


def _writes(fn) -> list[ast.Call]:
    return [node for node in ast.walk(fn) if isinstance(node, ast.Call) and _is_write(node)]


def writers(source: str) -> dict[str, list[ast.Call]]:
    return {name: calls for name, fn in _functions(ast.parse(source)) if (calls := _writes(fn))}


def _call_name(node: ast.Call) -> str:
    f = node.func
    if isinstance(f, ast.Name):
        return f.id
    if isinstance(f, ast.Attribute) and isinstance(f.value, ast.Name | ast.Attribute):
        inner = _call_name(ast.Call(func=f.value, args=[], keywords=[]))
        return f"{inner}.{f.attr}" if inner else ""
    return ""


def _step(node: ast.Call) -> str | None:
    """What a call does for rule 3: hands a file to the uploader, sends what waits, or writes a naming file.

    this_run.uploader.add of an index counts as a naming file, this_run.uploader.add of anything else as an upload.
    """
    call = _call_name(node)
    if call in UPLOAD_CALLS:
        return "upload"
    if call in SEND_CALLS or call == "this_run.uploader.send":
        return "send"
    if call in NAMING_CALLS:
        return "names"
    if call == "this_run.uploader.add":
        return "names" if "index" in ast.unparse(node.args[0]) else "upload"
    return None


def naming_before_send(source: str) -> list[str]:
    """Places where a file is handed to the uploader and then a file naming it is written with no send between.

    Read in the order of the lines of each function.
    """
    problems = []
    for name, fn in _functions(ast.parse(source)):
        if name in UPLOADS_ITS_FILES or name in {"_upload", "_upload_waiting"}:
            continue
        steps = sorted((node.lineno, step) for node in ast.walk(fn)
                       if isinstance(node, ast.Call) and (step := _step(node)))
        waiting = None
        for line, step in steps:
            if step == "upload":
                waiting = waiting or line
            elif step == "send":
                waiting = None
            elif waiting:
                problems.append(f"{name}: line {line} writes a naming file while line {waiting}'s upload still waits")
                waiting = None
    return problems


def test_every_place_that_writes_a_file_says_how_it_goes_online():
    found = writers(SCRIPT.read_text(encoding="utf-8"))
    known = UPLOADS_ITS_FILES.keys() | WRITES_STAGED | NOT_PUBLISHED.keys()
    new = sorted(found.keys() - known)
    assert not new, (
        f"{new} write files: hand site files to the uploader (write(), _upload or _staged + _commit_staged) "
        "and add the function to UPLOADS_ITS_FILES or WRITES_STAGED, or to NOT_PUBLISHED with where it writes"
    )
    gone = sorted(known - found.keys())
    assert not gone, f"{gone} no longer write files: take them off the lists here"


def test_the_writers_that_upload_call_the_uploader():
    source = SCRIPT.read_text(encoding="utf-8")
    functions = dict(_functions(ast.parse(source)))
    for name in UPLOADS_ITS_FILES:
        calls = {_call_name(n) for n in ast.walk(functions[name]) if isinstance(n, ast.Call)}
        assert calls & {"_upload", "this_run.uploader.add"}, f"{name} writes site files but never hands them to the uploader"


def test_staged_writers_write_only_under_staged_names():
    # _picture_entry and _sharp write new pictures under "<name>.new" (stale copies audit #14); only
    # _commit_staged moves them in place, and it uploads each one. A direct write would skip the upload.
    source = SCRIPT.read_text(encoding="utf-8")
    functions = dict(_functions(ast.parse(source)))
    for name in WRITES_STAGED:
        fn = functions[name]
        staged_names = {
            target.id
            for node in ast.walk(fn)
            if isinstance(node, ast.Assign) and isinstance(node.value, ast.Call) and _call_name(node.value) == "_staged"
            for target in node.targets
            if isinstance(target, ast.Name)
        }
        for call in _writes(fn):
            where = call.args[-1] if isinstance(call.func, ast.Attribute) and call.func.attr == "copytree" else call.func.value
            text = ast.unparse(where)
            root = where
            while isinstance(root, ast.BinOp):
                root = root.left
            assert "_staged(" in text or (isinstance(root, ast.Name) and root.id in staged_names), (
                f"{name} line {call.lineno} writes {text} directly; write it under _staged() so it is uploaded"
            )


def test_only_the_weather_maps_get_the_site_folder_from_the_publisher():
    # Another module that writes into the site folder would bypass write() and the uploader; the maps
    # are the one such module, and weather_maps uploads their files (test_new_weather_maps_go_to_the_uploader).
    tree = ast.parse(SCRIPT.read_text(encoding="utf-8"))
    modules = {alias.asname or alias.name for node in ast.walk(tree) if isinstance(node, ast.ImportFrom | ast.Import)
               for alias in node.names}
    handed = set()
    for node in ast.walk(tree):
        if not isinstance(node, ast.Call):
            continue
        name = _call_name(node)
        module = name.split(".")[0] if "." in name else ""
        if module in modules and any(ast.unparse(a) in {"out", "args.out"} for a in node.args):
            handed.add(name)
    assert handed == {"icon_d2_maps.build"}


def test_naming_files_go_up_after_the_files_they_name():
    assert naming_before_send(SCRIPT.read_text(encoding="utf-8")) == []


def test_the_order_check_finds_a_missing_send():
    # The check above would pass on any code if it never looked: take out the send before the
    # satellite file and before the maps index, and it names both places.
    source = SCRIPT.read_text(encoding="utf-8")
    broken = source.replace("_upload_waiting()  # the pictures first", "pass  # the pictures first")
    broken = broken.replace("            this_run.uploader.send()\n            this_run.uploader.add(out / \"maps\" / \"index\")",
                            "            this_run.uploader.add(out / \"maps\" / \"index\")")
    assert broken.count("_upload_waiting()") == source.count("_upload_waiting()") - 1
    problems = naming_before_send(broken)
    assert [p.split(":")[0] for p in problems] == ["PictureLooks.look", "weather_maps"], problems


def test_the_writer_check_finds_a_new_writer():
    source = SCRIPT.read_text(encoding="utf-8") + "\n\ndef new_part(out):\n    (out / 'x').write_text('y')\n"
    assert "new_part" in writers(source)


def test_commit_puts_every_staged_file_and_tile_in_place_and_uploads_it(tmp_path, monkeypatch):
    out = tmp_path / "v1"
    folder = out / "lakes" / "see"
    folder.mkdir(parents=True)
    (folder / "satellite-latest-tiles").mkdir()
    (folder / "satellite-latest-tiles" / "0-0.jpg").write_bytes(b"old tile")
    added = []
    monkeypatch.setattr(publish.this_run, "uploader", type("Recorder", (), {"add": lambda self, p: added.append(p)})())
    staged: list = []
    publish._staged(folder / "satellite-latest.jpg", staged).write_bytes(b"new")
    tiles = publish._staged(folder / "satellite-latest-tiles", staged)
    tiles.mkdir()
    for name in ("0-0.jpg", "0-1.jpg"):
        (tiles / name).write_bytes(b"new tile")
    publish._commit_staged(staged)
    on_disk = sorted(p.relative_to(out).as_posix() for p in out.rglob("*") if p.is_file())
    assert sorted(p.relative_to(out).as_posix() for p in added) == on_disk == [
        "lakes/see/satellite-latest-tiles/0-0.jpg", "lakes/see/satellite-latest-tiles/0-1.jpg",
        "lakes/see/satellite-latest.jpg",
    ]
    assert (folder / "satellite-latest-tiles" / "0-0.jpg").read_bytes() == b"new tile"
