# -*- coding: utf-8 -*-
import argparse
import os
import time


AUTOCAD_PROG_IDS = (
    "AutoCAD.Application",
    "AutoCAD.Application.25",
    "AutoCAD.Application.24.3",
    "AutoCAD.Application.24.2",
    "AutoCAD.Application.24.1",
    "AutoCAD.Application.24",
    "AutoCAD.Application.23.1",
    "AutoCAD.Application.23",
    "AutoCAD.Application.22",
)


def resolve_dwg_path(path):
    full_path = os.path.abspath(path)
    if not os.path.isfile(full_path):
        raise FileNotFoundError("DWG file not found: %s" % full_path)
    return full_path


def _default_get_active_object(prog_id):
    import win32com.client

    try:
        return win32com.client.GetActiveObject(prog_id)
    except Exception:
        import pythoncom

        return win32com.client.Dispatch(pythoncom.GetActiveObject(prog_id))


def connect_running_autocad(get_active_object=None):
    getter = get_active_object or _default_get_active_object
    failures = []
    for prog_id in AUTOCAD_PROG_IDS:
        try:
            app = getter(prog_id)
        except Exception as exc:
            failures.append("%s: %s" % (prog_id, exc))
            continue
        if app is not None:
            return app
    raise RuntimeError("Could not connect to a running AutoCAD instance. " + " | ".join(failures))


def open_dwg_in_running_autocad(dwg_path, get_active_object=None, sleep_fn=None):
    full_path = resolve_dwg_path(dwg_path)
    app = connect_running_autocad(get_active_object=get_active_object)
    app.Visible = True
    app.Documents.Open(full_path)

    wait = sleep_fn or time.sleep
    wait(2.0)

    active_doc = app.ActiveDocument
    active_name = str(active_doc.Name)
    active_full_name = os.path.abspath(str(active_doc.FullName))
    if active_full_name != full_path:
        raise RuntimeError(
            "AutoCAD active document mismatch: expected %s, got %s" % (full_path, active_full_name)
        )

    return {
        "name": active_name,
        "full_name": active_full_name,
        "app": app,
    }


def main():
    parser = argparse.ArgumentParser(description="Open a DWG in the currently running AutoCAD instance.")
    parser.add_argument("dwg_path", nargs="?", default="2F.dwg")
    args = parser.parse_args()

    result = open_dwg_in_running_autocad(args.dwg_path)
    print("ACTIVE_NAME=%s" % result["name"])
    print("ACTIVE_PATH=%s" % result["full_name"])


if __name__ == "__main__":
    main()
