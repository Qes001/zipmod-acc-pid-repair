"""English front end for the KK accessory / hair-falling fixer.

The UnityBundle parsing, repair and verification logic lives in
kk_accessory_fixer.py; this module only replaces the console text so both
languages share one implementation.
"""

from __future__ import annotations

import sys
import traceback
from pathlib import Path

import kk_accessory_fixer as core

APP_NAME = "KK Accessory Hair Fixer"
APP_VERSION = core.APP_VERSION
CRASH_LOG_NAME = f"{APP_NAME}_error_log.txt"
FIXED_SUFFIX = "_Fixed"

STATUS_FIXED = core.STATUS_FIXED
STATUS_CLEAN = core.STATUS_CLEAN
STATUS_ISSUE = core.STATUS_ISSUE
STATUS_FAILED = core.STATUS_FAILED

MENU_TEXT = """
Choose an action:
  1. Scan the folder this program sits in (subfolders included) and fix every .zipmod
  2. Drag one or more .zipmod files into this window, press Enter, then fix them
  0. Quit
"""

core.set_language("en")
core.FIXED_SUFFIX = FIXED_SUFFIX


def write_crash_log(details: str) -> Path | None:
    lines = [
        f"{APP_NAME} {APP_VERSION}",
        f"Python: {sys.version}",
        f"Executable: {sys.executable}",
        f"Working directory: {Path.cwd()}",
        "",
        details,
    ]
    text = "\n".join(lines) + "\n"
    for directory in core.crash_log_directories():
        try:
            path = directory / CRASH_LOG_NAME
            path.write_text(text, encoding="utf-8-sig")
            return path
        except Exception:
            continue
    return None


def ask_overwrite() -> bool:
    answer = core.read_line(
        "\nOverwrite the original mod file?\n"
        "  y       Overwrite the original file in place (no copy is kept, cannot be undone)\n"
        "  Enter   Keep the original and write \"..._Fixed.zipmod\" next to it\n"
        "Choice: "
    )
    if answer is None:
        return False
    normalized = answer.strip().strip("\ufeff\u200b").strip().lower()
    return normalized in {"y", "yes"}


def process_one(path_text: str, overwrite: bool = False) -> str:
    input_path = Path(core.clean_path_text(path_text))
    print(f"\nChecking: {input_path}")
    try:
        output_path, repairs, issues, _bundle_count = core.process_mod(input_path, overwrite)
    except Exception as exc:
        print(f"Failed: {type(exc).__name__}: {exc}")
        return STATUS_FAILED

    if output_path:
        print(f"Overwritten: {output_path}" if overwrite else f"Created: {output_path}")
        print(f"Repairs: {len(repairs)}")
        return STATUS_FIXED
    if issues:
        print("Some entries could not be repaired safely; no fixed copy was written.")
        for issue in issues:
            print(f"  - {issue}")
        return STATUS_ISSUE
    print("Nothing needed a safe automatic repair or cleanup.")
    return STATUS_CLEAN


def process_all(paths: list[Path], overwrite: bool = False) -> dict[str, int]:
    summary = {STATUS_FIXED: 0, STATUS_CLEAN: 0, STATUS_ISSUE: 0, STATUS_FAILED: 0}
    total = len(paths)
    for index, path in enumerate(paths, start=1):
        print(f"[{index}/{total}]")
        summary[process_one(str(path), overwrite)] += 1
    return summary


def print_summary(summary: dict[str, int], overwrite: bool = False) -> None:
    print("\n===== Summary =====")
    print(f"Processed: {sum(summary.values())}")
    print(f"{'Overwritten' if overwrite else 'Fixed copies created'}: {summary[STATUS_FIXED]}")
    print(f"Nothing to do: {summary[STATUS_CLEAN]}")
    print(f"Cannot fix automatically: {summary[STATUS_ISSUE]}")
    print(f"Failed: {summary[STATUS_FAILED]}")


def handle_directory_scan() -> None:
    default_dir = core.program_directory()
    print(f"\nDefault folder: {default_dir}")
    text = core.read_line("Press Enter to scan it, or paste/drag another folder path: ")
    if text is None:
        return
    text = core.clean_path_text(text)
    target = Path(text) if text else default_dir
    if not target.is_dir():
        print(f"Not a valid folder: {target}")
        return
    found = core.find_mods(target)
    if not found:
        print(f"No {core.MOD_SUFFIX} files found (already fixed copies are skipped): {target}")
        return
    print(f"\nFound {len(found)} {core.MOD_SUFFIX} file(s):")
    for path in found:
        print(f"  - {path}")
    answer = core.read_line("\nPress Enter to start, type n to cancel: ")
    if answer is None or core.is_cancelled(answer):
        print("Cancelled.")
        return
    overwrite = ask_overwrite()
    print_summary(process_all(found, overwrite), overwrite)


def handle_drag_drop() -> None:
    print(f"\nDrag one or more {core.MOD_SUFFIX} files into this window, then press Enter.")
    print("(A folder holding zipmods also works; it will be scanned.)")
    text = core.read_line("> ")
    if text is None:
        return
    paths = core.split_paths(text)
    if not paths:
        print("No path recognised, please drag the files in again.")
        return
    print("\nRecognised:")
    for item in paths:
        print(f"  - {item}")
    targets = core.collect_targets(paths)
    if not targets:
        print(f"No {core.MOD_SUFFIX} files to process.")
        return
    overwrite = ask_overwrite()
    print_summary(process_all(targets, overwrite), overwrite)


def main() -> int:
    dragged = [arg for arg in sys.argv[1:] if core.clean_path_text(arg)]
    if dragged:
        targets = core.collect_targets(dragged)
        overwrite = ask_overwrite()
        summary = process_all(targets, overwrite)
        print_summary(summary, overwrite)
        core.wait_for_enter("Done. Press Enter to close this window.")
        return 0 if summary[STATUS_FAILED] == 0 else 1

    print(f"{APP_NAME} {APP_VERSION}")
    print(f"Tip: dropping {core.MOD_SUFFIX} files onto this program also starts it.")
    if core.UnityPy is None:
        print("\nWarning: UnityPy could not be loaded, fixing is unavailable.")
        if core.UNITYPY_IMPORT_ERROR is not None:
            print(f"  Reason: {type(core.UNITYPY_IMPORT_ERROR).__name__}: {core.UNITYPY_IMPORT_ERROR}")
        print("  From source: py -m pip install -r requirements.txt")
        print("  Packaged build: rebuild it with build.bat.")
    while True:
        print(MENU_TEXT)
        choice = core.read_line("Enter a number and press Enter: ")
        if choice is None:
            return 0
        choice = choice.strip().lower()
        if not choice:
            continue
        if choice in {"0", "q", "quit", "exit"}:
            return 0
        if choice == "1":
            handle_directory_scan()
        elif choice == "2":
            handle_drag_drop()
        else:
            print("Invalid input, please enter 1, 2 or 0.")


def run() -> int:
    core.configure_console()
    try:
        return main()
    except SystemExit:
        raise
    except BaseException:
        details = traceback.format_exc()
        try:
            print("\nThe program stopped unexpectedly. Details:")
            print(details)
        except Exception:
            pass
        log_path = write_crash_log(details)
        if log_path is None:
            try:
                print("\nThe error log could not be written; please screenshot the text above.")
            except Exception:
                pass
        else:
            try:
                print(f"\nError log: {log_path}")
            except Exception:
                pass
        core.wait_for_enter("Press Enter to close this window.")
        return 1


if __name__ == "__main__":
    try:
        exit_code = run()
    except SystemExit:
        raise
    except BaseException:
        raise SystemExit(1)
    raise SystemExit(exit_code)
