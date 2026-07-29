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
#   file that is listed in data/piper.gresource.xml.in;
# - every style class referenced from a .ui file or from add_css_class() is
#   either provided by libadwaita/GTK or defined in data/style.css (an unknown
#   class is not an error at runtime, it simply does nothing, so nothing else
#   catches a typo here);
# - every .ui file declares the same GTK and libadwaita minimum versions as
#   meson.build. These drifted apart once already: the stylesheet started using
#   a CSS media query, which needs GTK 4.20, while the .ui files still claimed
#   4.14 and the query was silently dropped.

import ast
import re
import sys
import xml.etree.ElementTree as ElementTree
from pathlib import Path

# Style classes libadwaita and GTK provide. Only the ones we actually use need
# to be listed; anything else has to come from our own stylesheet.
TOOLKIT_STYLE_CLASSES = {
    "accent",
    "background",
    "body",
    "boxed-list",
    "boxed-list-separate",
    "caption",
    "caption-heading",
    "card",
    "circular",
    "destructive-action",
    "dimmed",
    "document",
    "error",
    "flat",
    "frame",
    "heading",
    "icon-dropshadow",
    "inline",
    "linked",
    "lowres-icon",
    "monospace",
    "navigation-sidebar",
    "numeric",
    "osd",
    "pill",
    "property",
    "raised",
    "round",
    "success",
    "suggested-action",
    "title-1",
    "title-2",
    "title-3",
    "title-4",
    "toolbar",
    "view",
    "warning",
}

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


def check_required_versions(ui_dir: Path, meson_build: Path) -> None:
    build = meson_build.read_text()

    expected = {}
    for lib, prefix in (("gtk", "gtk"), ("libadwaita", "adw")):
        major = re.search(rf"^{prefix}_major_version\s*=\s*(\d+)", build, re.M)
        minor = re.search(rf"^{prefix}_minor_version\s*=\s*(\d+)", build, re.M)
        if major is None or minor is None:
            error(f"meson.build does not define {prefix}_major/minor_version")
            return
        expected[lib] = f"{major.group(1)}.{minor.group(1)}"

    for path in sorted(ui_dir.glob("*.ui")):
        try:
            root = ElementTree.parse(path).getroot()
        except ElementTree.ParseError:
            continue  # already reported

        declared = {
            requires.get("lib"): requires.get("version")
            for requires in root.iter("requires")
        }
        for lib, version in expected.items():
            if lib not in declared:
                error(f'{path.name}: missing <requires lib="{lib}"/>')
            elif declared[lib] != version:
                error(
                    f"{path.name}: requires {lib} {declared[lib]}, but meson.build "
                    f"sets the floor at {version}"
                )


def check_style_classes(ui_dir: Path, piper_dir: Path, stylesheet: Path) -> None:
    # Classes our own stylesheet defines, i.e. every `.name` in a selector.
    css = stylesheet.read_text()
    defined = set(re.findall(r"\.([A-Za-z_][\w-]*)", css))
    known = defined | TOOLKIT_STYLE_CLASSES

    used = {}
    for path in sorted(ui_dir.glob("*.ui")):
        try:
            root = ElementTree.parse(path).getroot()
        except ElementTree.ParseError:
            continue  # already reported
        for style in root.iter("style"):
            for child in style:
                if child.tag == "class" and child.get("name"):
                    used.setdefault(child.get("name"), path.name)

    for path in sorted(piper_dir.glob("*.py")):
        for match in re.finditer(r'add_css_class\(\s*"([\w-]+)"', path.read_text()):
            used.setdefault(match.group(1), path.name)

    for name, where in sorted(used.items()):
        if name not in known:
            error(
                f"{where}: style class '{name}' is neither a known toolkit class "
                f"nor defined in {stylesheet.name}"
            )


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

    stylesheet = source_root / "data" / "style.css"

    ui_files = parse_ui_files(ui_dir)
    classes = parse_python_templates(piper_dir)
    gresource_text = gresource.read_text()

    if "style.css" not in gresource_text:
        error("data/style.css is missing from the gresource manifest")
    check_style_classes(ui_dir, piper_dir, stylesheet)
    check_required_versions(ui_dir, source_root / "meson.build")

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
