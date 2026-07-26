#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-2.0-or-later
#
# Validates the GtkBuilder .ui files and their use from the Python sources
# without needing a display or the GTK libraries:
#
# - every .ui file is well-formed XML;
# - <style> elements only contain <class> children (raw CSS inside <style>
#   is silently ignored by GtkBuilder);
# - every Gtk.Template.Child() in piper/*.py resolves to an object id in the
#   corresponding template .ui file;
# - every Gtk.Template.Callback() in piper/*.py is referenced by a <signal>
#   handler in the corresponding template .ui file, and vice versa;
# - every template resource path used in piper/*.py maps to an existing .ui
#   file that is listed in data/piper.gresource.xml.in.

import ast
import sys
import xml.etree.ElementTree as ElementTree
from pathlib import Path

errors = []


def error(message: str) -> None:
    errors.append(message)


def parse_ui_files(ui_dir: Path):
    ui_files = {}
    for path in sorted(ui_dir.glob("*.ui")):
        try:
            root = ElementTree.parse(path).getroot()
        except ElementTree.ParseError as e:
            error(f"{path.name}: XML parse error: {e}")
            continue

        for style in root.iter("style"):
            for child in style:
                if child.tag != "class":
                    error(f"{path.name}: <style> contains <{child.tag}>")
            if (style.text or "").strip():
                error(f"{path.name}: <style> contains raw text (ignored by GtkBuilder)")

        template = root.find("template")
        if template is None:
            error(f"{path.name}: no <template> element")
            continue

        ids = {
            obj.get("id")
            for obj in root.iter()
            if obj.tag in ("object", "menu") and obj.get("id")
        }
        handlers = {
            signal.get("handler")
            for signal in root.iter("signal")
            if signal.get("handler")
        }
        ui_files[template.get("class")] = {
            "path": path,
            "ids": ids,
            "handlers": handlers,
        }
    return ui_files


def parse_python_templates(piper_dir: Path):
    classes = {}
    for path in sorted(piper_dir.glob("*.py")):
        tree = ast.parse(path.read_text(), filename=str(path))
        for node in ast.walk(tree):
            if not isinstance(node, ast.ClassDef):
                continue

            resource = None
            for decorator in node.decorator_list:
                if isinstance(decorator, ast.Call):
                    for keyword in decorator.keywords:
                        if keyword.arg == "resource_path" and isinstance(
                            keyword.value, ast.Constant
                        ):
                            resource = keyword.value.value
            if resource is None:
                continue

            gtype = None
            children = []
            callbacks = []
            for item in node.body:
                if isinstance(item, ast.Assign):
                    for target in item.targets:
                        if (
                            isinstance(target, ast.Name)
                            and target.id == "__gtype_name__"
                            and isinstance(item.value, ast.Constant)
                        ):
                            gtype = item.value.value
                if (
                    isinstance(item, ast.AnnAssign)
                    and isinstance(item.value, ast.Call)
                    and isinstance(item.value.func, ast.Attribute)
                    and item.value.func.attr == "Child"
                ):
                    children.append(item.target.id)
            for item in ast.walk(node):
                if (
                    isinstance(item, ast.Call)
                    and isinstance(item.func, ast.Attribute)
                    and item.func.attr == "Callback"
                    and item.args
                    and isinstance(item.args[0], ast.Constant)
                ):
                    callbacks.append(item.args[0].value)

            classes[gtype] = {
                "file": path.name,
                "resource": resource,
                "children": children,
                "callbacks": callbacks,
            }
    return classes


def main() -> int:
    if len(sys.argv) != 2:
        print(f"usage: {sys.argv[0]} <source root>", file=sys.stderr)
        return 1

    source_root = Path(sys.argv[1])
    ui_dir = source_root / "data" / "ui"
    piper_dir = source_root / "piper"
    gresource = source_root / "data" / "piper.gresource.xml.in"

    ui_files = parse_ui_files(ui_dir)
    classes = parse_python_templates(piper_dir)
    gresource_text = gresource.read_text()

    for gtype, info in classes.items():
        ui_name = info["resource"].rsplit("/", 1)[-1]
        if not (ui_dir / ui_name).exists():
            error(f"{info['file']}: {gtype}: resource {ui_name} does not exist")
            continue
        if f">ui/{ui_name}<" not in gresource_text:
            error(f"{info['file']}: {gtype}: ui/{ui_name} missing from gresource")
        if gtype not in ui_files:
            error(f"{info['file']}: {gtype}: no template with that class in data/ui")
            continue

        ui = ui_files[gtype]
        for child in info["children"]:
            if child not in ui["ids"]:
                error(
                    f"{info['file']}: {gtype}: template child '{child}' "
                    f"not in {ui['path'].name}"
                )
        for callback in info["callbacks"]:
            if callback not in ui["handlers"]:
                error(
                    f"{info['file']}: {gtype}: callback '{callback}' has no "
                    f"<signal> handler in {ui['path'].name}"
                )
        for handler in ui["handlers"]:
            if handler not in info["callbacks"]:
                error(
                    f"{ui['path'].name}: handler '{handler}' has no "
                    f"Gtk.Template.Callback in {info['file']}"
                )

    for line in errors:
        print(line, file=sys.stderr)
    if not errors:
        print(f"checked {len(ui_files)} ui files and {len(classes)} templates: OK")
    return 1 if errors else 0


if __name__ == "__main__":
    sys.exit(main())
