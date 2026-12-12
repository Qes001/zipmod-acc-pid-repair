from __future__ import annotations

import io
import os
import re
import sys
import tempfile
import traceback
import zipfile
from dataclasses import dataclass
from pathlib import Path
from typing import Any

UNITYPY_IMPORT_ERROR: BaseException | None = None
try:
    import UnityPy
except BaseException as _import_error:  # 依赖缺失时也要能进入菜单，而不是闪退
    UnityPy = None
    UNITYPY_IMPORT_ERROR = _import_error


APP_NAME = "KK修复饰品头发落地"
APP_VERSION = "1.5"
ACCESSORY_SCRIPT = "ChaAccessoryComponent"
RENDERER_TYPES = {"MeshRenderer", "SkinnedMeshRenderer"}
FIXED_SUFFIX = "_修复版_Fixed"
MOD_SUFFIX = ".zipmod"
CRASH_LOG_NAME = f"{APP_NAME}_错误日志.txt"

STATUS_FIXED = "fixed"
STATUS_CLEAN = "clean"
STATUS_ISSUE = "issue"
STATUS_FAILED = "failed"

MENU_TEXT = """
请选择操作：
  1. 自动扫描程序所在目录里的 .zipmod 并批量修复
  2. 拖入 .zipmod 文件（可多个）后回车，自动识别并修复
  0. 退出
"""

# 逻辑层（Bundle 解析、修复、校验）的提示语。英文版前端会把语言切到 en，
# 这样同一份修复逻辑可以同时服务中文和英文界面，避免两份代码各自演化。
MESSAGES: dict[str, dict[str, str]] = {
    "zh": {
        "unitypy_missing": (
            "缺少 UnityPy 组件，无法解析 UnityBundle{detail}"
            "。源码运行请执行 py -m pip install -r requirements.txt；打包版请用 build.bat 重新构建。"
        ),
        "bundle_not_unique": "Bundle 含多个或缺少资源文件，无法唯一解析本地引用。",
        "component_unreadable": "无法读取组件 {path_id}",
        "renderer_verify_failed": "写入后的 Renderer 引用校验失败。",
        "unnamed": "(未命名)",
        "external_ref": "组件 {path_id} 含外部文件引用，无法安全自动补齐。",
        "no_transform": "组件 {path_id} 没有可读取的 Transform，无法自动匹配 Renderer。",
        "nested_accessory": "组件 {path_id} 的子层级包含另一个饰品组件，Renderer 归属不明确。",
        "no_unique_renderer": "组件 {path_id} 无法唯一匹配缺失的普通 Renderer。",
        "no_serialized_file": "未找到可读取的序列化资源文件。",
        "host_verify_failed": "写入后的 DynamicBone 宿主组件列表校验失败：{path_id}",
        "enabled_verify_failed": "写入后的 DynamicBone 禁用状态校验失败：{path_id}",
        "only_zipmod": "只支持 .zipmod 文件。",
        "file_not_found": "找不到文件：{path}",
        "zip_integrity": "原包 ZIP 完整性检查失败：{entry}",
        "zip_duplicate": "原包包含重复 ZIP 条目名称，无法安全重建。",
        "bundle_read_failed": "Bundle {name} 读取失败：{error}",
        "bundle_clean_failed": "Bundle {name} 清理校验失败：{error}",
        "output_integrity": "修复包完整性检查失败：{entry}",
        "dir_without_mods": "目录里没有找到 {suffix} 文件：{path}",
        "bundle_issue": "{name}：{issue}",
    },
    "en": {
        "unitypy_missing": (
            "UnityPy is not available, so UnityBundles cannot be parsed{detail}. "
            "From source run py -m pip install -r requirements.txt; "
            "for the packaged build rebuild it with build.bat."
        ),
        "bundle_not_unique": "Bundle holds several or no serialized files; local references cannot be resolved.",
        "component_unreadable": "Cannot read component {path_id}",
        "renderer_verify_failed": "Renderer reference verification failed after saving.",
        "unnamed": "(unnamed)",
        "external_ref": "Component {path_id} references an external file and cannot be completed safely.",
        "no_transform": "Component {path_id} has no readable Transform; no Renderer can be matched.",
        "nested_accessory": "Component {path_id} contains another accessory component below it; Renderer ownership is ambiguous.",
        "no_unique_renderer": "Component {path_id} cannot be matched to exactly one missing normal Renderer.",
        "no_serialized_file": "No readable serialized file was found.",
        "host_verify_failed": "DynamicBone host component list verification failed after saving: {path_id}",
        "enabled_verify_failed": "DynamicBone disabled state verification failed after saving: {path_id}",
        "only_zipmod": "Only .zipmod files are supported.",
        "file_not_found": "File not found: {path}",
        "zip_integrity": "Source ZIP integrity check failed: {entry}",
        "zip_duplicate": "Source ZIP contains duplicate entry names and cannot be rebuilt safely.",
        "bundle_read_failed": "Bundle {name} could not be read: {error}",
        "bundle_clean_failed": "Bundle {name} cleanup verification failed: {error}",
        "output_integrity": "Repaired ZIP integrity check failed: {entry}",
        "dir_without_mods": "No {suffix} files found in {path}",
        "bundle_issue": "{name}: {issue}",
    },
}

LANG = "zh"


def set_language(lang: str) -> None:
    global LANG
    LANG = lang if lang in MESSAGES else "zh"


def t(key: str, **kwargs: Any) -> str:
    return MESSAGES[LANG][key].format(**kwargs)



def require_unitypy() -> None:
    if UnityPy is not None:
        return
    detail = ""
    if UNITYPY_IMPORT_ERROR is not None:
        detail = f" ({type(UNITYPY_IMPORT_ERROR).__name__}: {UNITYPY_IMPORT_ERROR})" if LANG == "en" else f"（{type(UNITYPY_IMPORT_ERROR).__name__}: {UNITYPY_IMPORT_ERROR}）"
    raise RuntimeError(t("unitypy_missing", detail=detail))


@dataclass
class ComponentInfo:
    path_id: int
    tree: dict[str, Any]
    game_object_id: int


@dataclass
class Repair:
    bundle_name: str
    component_path_id: int
    game_object_name: str
    renderer_path_ids: list[int]


@dataclass
class DynamicBoneCleanup:
    bundle_name: str
    component_path_id: int
    game_object_path_id: int


def pointer_id(pointer: dict[str, Any] | None) -> int:
    if not pointer or pointer.get("m_FileID", 0) != 0:
        return 0
    return int(pointer.get("m_PathID", 0))


def analyze_bundle(
    bundle_bytes: bytes, bundle_name: str
) -> tuple[bytes | None, list[Repair], list[DynamicBoneCleanup], list[str]]:
    """一次加载内完成 Renderer 补齐与空根 DynamicBone 清理，避免重复解析同一个 Bundle。

    返回 (合并后的字节或 None, Renderer 修复项, 骨骼清理项, 诊断)。
    """
    require_unitypy()
    environment = UnityPy.load(bundle_bytes)
    if not environment.assets:
        raise ValueError(t("no_serialized_file"))
    if len(environment.assets) != 1:
        return None, [], [], [t("bundle_not_unique")]

    repairs, issues, pending_edits = _inspect_renderers(environment, bundle_name)
    cleanups, expected_hosts = _inspect_dynamic_bones(environment, bundle_name)
    if not repairs and not cleanups:
        return None, [], [], issues
    if issues:
        # Renderer 归属无法判定时整包不写入这些改动，只保留骨骼清理
        repairs = []
    else:
        for component, tree in pending_edits:
            component.save_typetree(tree)
    saved = environment.file.save(packer="original")
    if repairs:
        _verify_renderers(saved, repairs)
    _verify_dynamic_bones(saved, cleanups, expected_hosts)
    return saved, repairs, cleanups, issues


def _inspect_renderers(
    environment: Any, bundle_name: str
) -> tuple[list[Repair], list[str], list[tuple[Any, dict[str, Any]]]]:
    """扫描 ChaAccessoryComponent，返回待写入的修复项（由调用方决定是否落盘）。"""
    objects = {int(obj.path_id): obj for obj in environment.objects}
    trees: dict[int, dict[str, Any]] = {}
    for path_id, obj in objects.items():
        if obj.type.name in {"GameObject", "MonoBehaviour", "MonoScript", "Transform", "RectTransform", *RENDERER_TYPES}:
            try:
                trees[path_id] = obj.read_typetree()
            except Exception as exc:
                raise ValueError(t("component_unreadable", path_id=path_id)) from exc

    script_names: dict[int, str] = {}
    for path_id, obj in objects.items():
        if obj.type.name == "MonoScript":
            tree = trees.get(path_id, {})
            script_names[path_id] = str(tree.get("m_ClassName") or tree.get("m_Name") or "")

    game_object_names: dict[int, str] = {}
    for path_id, obj in objects.items():
        if obj.type.name == "GameObject":
            game_object_names[path_id] = str(trees.get(path_id, {}).get("m_Name", ""))

    transform_for_game_object: dict[int, int] = {}
    children_for_transform: dict[int, list[int]] = {}
    for path_id, obj in objects.items():
        if obj.type.name not in {"Transform", "RectTransform"}:
            continue
        tree = trees.get(path_id, {})
        game_object_id = pointer_id(tree.get("m_GameObject"))
        if game_object_id:
            transform_for_game_object[game_object_id] = path_id
        children_for_transform[path_id] = [
            child_id
            for child in tree.get("m_Children", [])
            if (child_id := pointer_id(child))
        ]

    renderers_for_game_object: dict[int, list[int]] = {}
    for path_id, obj in objects.items():
        if obj.type.name not in RENDERER_TYPES:
            continue
        game_object_id = pointer_id(trees.get(path_id, {}).get("m_GameObject"))
        if game_object_id:
            renderers_for_game_object.setdefault(game_object_id, []).append(path_id)

    accessories: list[ComponentInfo] = []
    for path_id, obj in objects.items():
        if obj.type.name != "MonoBehaviour":
            continue
        tree = trees.get(path_id)
        if not tree or "rendNormal" not in tree:
            continue
        script_name = script_names.get(pointer_id(tree.get("m_Script")), "")
        if script_name != ACCESSORY_SCRIPT:
            continue
        accessories.append(
            ComponentInfo(
                path_id=path_id,
                tree=tree,
                game_object_id=pointer_id(tree.get("m_GameObject")),
            )
        )

    if not accessories:
        return [], [], []

    accessory_by_game_object = {item.game_object_id: item.path_id for item in accessories}
    repairs: list[Repair] = []
    issues: list[str] = []
    pending_edits: list[tuple[Any, dict[str, Any]]] = []

    for accessory in accessories:
        original_refs = accessory.tree.get("rendNormal", [])
        if not isinstance(original_refs, list) or not original_refs:
            continue
        if any(ref.get("m_FileID", 0) != 0 for ref in original_refs if isinstance(ref, dict)):
            issues.append(t("external_ref", path_id=accessory.path_id))
            continue
        null_count = sum(int(ref.get("m_PathID", 0)) == 0 for ref in original_refs)
        if not null_count:
            continue

        root_transform_id = transform_for_game_object.get(accessory.game_object_id, 0)
        if not root_transform_id:
            issues.append(t("no_transform", path_id=accessory.path_id))
            continue

        game_object_order: list[int] = []
        transform_stack = [root_transform_id]
        visited_transforms: set[int] = set()
        while transform_stack:
            transform_id = transform_stack.pop()
            if transform_id in visited_transforms:
                continue
            visited_transforms.add(transform_id)
            transform_tree = trees.get(transform_id, {})
            game_object_id = pointer_id(transform_tree.get("m_GameObject"))
            if game_object_id:
                game_object_order.append(game_object_id)
            transform_stack.extend(reversed(children_for_transform.get(transform_id, [])))

        nested_accessories = [
            accessory_by_game_object[game_object_id]
            for game_object_id in game_object_order[1:]
            if game_object_id in accessory_by_game_object
        ]
        if nested_accessories:
            issues.append(t("nested_accessory", path_id=accessory.path_id))
            continue

        renderer_ids: list[int] = []
        for game_object_id in game_object_order:
            renderer_ids.extend(renderers_for_game_object.get(game_object_id, []))
        renderer_ids = list(dict.fromkeys(renderer_ids))
        existing_ids = [pointer_id(ref) for ref in original_refs if pointer_id(ref)]
        missing_ids = [item for item in renderer_ids if item not in existing_ids]
        if (len(missing_ids) != 1 or any(item not in renderer_ids for item in existing_ids)
                or accessory.tree.get("rendAlpha") or accessory.tree.get("rendHair")):
            issues.append(t("no_unique_renderer", path_id=accessory.path_id))
            continue

        completed_ids = existing_ids + missing_ids
        accessory.tree["rendNormal"] = [
            {"m_FileID": 0, "m_PathID": renderer_id} for renderer_id in completed_ids
        ]
        pending_edits.append((objects[accessory.path_id], accessory.tree))
        repairs.append(
            Repair(
                bundle_name=bundle_name,
                component_path_id=accessory.path_id,
                game_object_name=game_object_names.get(accessory.game_object_id, t("unnamed")),
                renderer_path_ids=completed_ids,
            )
        )

    return repairs, issues, pending_edits


def _verify_renderers(saved_bytes: bytes, repairs: list[Repair]) -> None:
    verified = UnityPy.load(saved_bytes)
    lookup = {obj.path_id: obj for obj in verified.objects}
    for repair in repairs:
        refs = lookup[repair.component_path_id].read_typetree()["rendNormal"]
        if ([pointer_id(ref) for ref in refs] != repair.renderer_path_ids
                or any(lookup[pointer_id(ref)].type.name not in RENDERER_TYPES for ref in refs)):
            raise ValueError(t("renderer_verify_failed"))


def unique_output_path(input_path: Path, suffix: str) -> Path:
    candidate = input_path.with_name(f"{input_path.stem}{suffix}{input_path.suffix}")
    index = 2
    while candidate.exists():
        candidate = input_path.with_name(f"{input_path.stem}{suffix}_{index}{input_path.suffix}")
        index += 1
    return candidate


def is_fixed_output(path: Path) -> bool:
    return FIXED_SUFFIX in path.stem


def _inspect_dynamic_bones(
    environment: Any, bundle_name: str
) -> tuple[list[DynamicBoneCleanup], dict[int, list[Any]]]:
    """摘除并禁用空根 DynamicBone，返回清理项与宿主组件的期望状态。"""
    objects = {obj.path_id: obj for obj in environment.objects}
    script_ids = {
        path_id for path_id, obj in objects.items()
        if obj.type.name == "MonoScript" and obj.read_typetree().get("m_ClassName") == "DynamicBone"
    }
    if not script_ids:
        return [], {}

    hosts = {}
    for path_id, obj in objects.items():
        if obj.type.name == "GameObject":
            hosts[path_id] = obj.read_typetree()
    component_hosts = {}
    for host_id, tree in hosts.items():
        for entry in tree["m_Component"]:
            component_hosts.setdefault(pointer_id(entry["component"]), []).append(host_id)

    cleanups = []
    changed_hosts: list[int] = []
    for path_id, obj in objects.items():
        if obj.type.name != "MonoBehaviour":
            continue
        tree = obj.read_typetree()
        if pointer_id(tree.get("m_Script")) not in script_ids:
            continue
        root = tree.get("m_Root")
        if not isinstance(root, dict) or root.get("m_FileID") != 0 or root.get("m_PathID") != 0:
            continue
        host_id = pointer_id(tree.get("m_GameObject"))
        if not host_id or component_hosts.get(path_id) != [host_id] or "m_Enabled" not in tree:
            continue
        host = hosts[host_id]
        host["m_Component"] = [entry for entry in host["m_Component"] if pointer_id(entry["component"]) != path_id]
        if host_id not in changed_hosts:
            changed_hosts.append(host_id)
        tree["m_Enabled"] = 0
        obj.save_typetree(tree)
        cleanups.append(DynamicBoneCleanup(bundle_name, path_id, host_id))

    if not cleanups:
        return [], {}
    expected_hosts: dict[int, list[Any]] = {}
    for host_id in changed_hosts:
        objects[host_id].save_typetree(hosts[host_id])
        expected_hosts[host_id] = hosts[host_id]["m_Component"]
    return cleanups, expected_hosts


def _verify_dynamic_bones(
    saved_bytes: bytes, cleanups: list[DynamicBoneCleanup], expected_hosts: dict[int, list[Any]]
) -> None:
    if not cleanups:
        return
    verified = {obj.path_id: obj for obj in UnityPy.load(saved_bytes).objects}
    for host_id, expected in expected_hosts.items():
        if verified[host_id].read_typetree()["m_Component"] != expected:
            raise ValueError(t("host_verify_failed", path_id=host_id))
    for cleanup in cleanups:
        if verified[cleanup.component_path_id].read_typetree()["m_Enabled"] != 0:
            raise ValueError(t("enabled_verify_failed", path_id=cleanup.component_path_id))


def clean_empty_dynamic_bones(bundle_bytes: bytes, bundle_name: str) -> tuple[bytes, list[DynamicBoneCleanup]]:
    """只做骨骼清理的独立入口，供“整包 Renderer 无法判定”时退化使用。"""
    require_unitypy()
    environment = UnityPy.load(bundle_bytes)
    if not environment.assets:
        raise ValueError(t("no_serialized_file"))
    if len(environment.assets) > 1:
        return bundle_bytes, []
    cleanups, expected_hosts = _inspect_dynamic_bones(environment, bundle_name)
    if not cleanups:
        return bundle_bytes, []
    saved = environment.file.save(packer="original")
    _verify_dynamic_bones(saved, cleanups, expected_hosts)
    return saved, cleanups


def process_mod(
    input_path: Path, overwrite: bool = False
) -> tuple[Path | None, list[Repair | DynamicBoneCleanup], list[str], int]:
    require_unitypy()
    if input_path.suffix.lower() != MOD_SUFFIX:
        raise ValueError(t("only_zipmod"))
    if not input_path.is_file():
        raise FileNotFoundError(t("file_not_found", path=input_path))

    # 只解压 .unity3d 条目：其余条目（贴图、音频等）等确定要写回时再流式读一次，
    # 这样“扫一遍发现没问题”的包不会被整个解压两遍。
    bundle_order: list[str] = []
    bundle_bytes: dict[str, bytes] = {}
    combined_bytes: dict[str, bytes] = {}
    renderer_repaired: set[str] = set()
    cleanups_by_bundle: dict[str, list[DynamicBoneCleanup]] = {}
    repairs: list[Repair | DynamicBoneCleanup] = []
    issues: list[str] = []
    read_failed = False
    bundle_count = 0

    with zipfile.ZipFile(input_path, "r") as source:
        infos = source.infolist()
        entry_names = [entry.filename for entry in infos]
        if len(entry_names) != len(set(entry_names)):
            raise ValueError(t("zip_duplicate"))
        for entry in infos:
            if entry.is_dir() or not entry.filename.lower().endswith(".unity3d"):
                continue
            bundle_count += 1
            bundle_order.append(entry.filename)
            # zipfile 读取时会校验 CRC，异常即代表原包损坏
            contents = source.read(entry.filename)
            bundle_bytes[entry.filename] = contents
            try:
                changed, bundle_repairs, bundle_cleanups, bundle_issues = analyze_bundle(contents, entry.filename)
            except Exception as exc:
                issues.append(
                    t("bundle_read_failed", name=entry.filename, error=f"{type(exc).__name__}: {exc}")
                )
                read_failed = True
                continue
            if changed is not None:
                combined_bytes[entry.filename] = changed
                if bundle_repairs:
                    renderer_repaired.add(entry.filename)
                cleanups_by_bundle[entry.filename] = bundle_cleanups
                repairs.extend(bundle_repairs)
                repairs.extend(bundle_cleanups)
            issues.extend(t("bundle_issue", name=entry.filename, issue=issue) for issue in bundle_issues)

    if read_failed:
        return None, [], issues, bundle_count
    if issues:
        # 与旧行为一致：整包出现无法判定的 Renderer 时丢弃全部 Renderer 改动，只保留可独立完成的骨骼清理
        repairs.clear()
        for entry_name in bundle_order:
            if entry_name in renderer_repaired:
                try:
                    bundle_bytes[entry_name], cleanups = clean_empty_dynamic_bones(bundle_bytes[entry_name], entry_name)
                except Exception as exc:
                    issues.append(
                        t("bundle_clean_failed", name=entry_name, error=f"{type(exc).__name__}: {exc}")
                    )
                    return None, [], issues, bundle_count
                repairs.extend(cleanups)
            elif entry_name in combined_bytes:
                bundle_bytes[entry_name] = combined_bytes[entry_name]
                repairs.extend(cleanups_by_bundle.get(entry_name, []))
    else:
        bundle_bytes.update(combined_bytes)

    if not repairs:
        return None, [], issues, bundle_count

    output_path = input_path if overwrite else unique_output_path(input_path, FIXED_SUFFIX)
    with tempfile.NamedTemporaryFile(
        prefix=f".{output_path.name}.", suffix=".tmp", dir=output_path.parent, delete=False
    ) as temporary_file:
        temporary_path = Path(temporary_file.name)
    try:
        with zipfile.ZipFile(input_path, "r") as source, zipfile.ZipFile(temporary_path, "w") as target:
            for entry in source.infolist():
                data = bundle_bytes.get(entry.filename)
                if data is None:
                    data = source.read(entry.filename)
                target.writestr(entry, data)
        with zipfile.ZipFile(temporary_path, "r") as result:
            bad_entry = result.testzip()
            if bad_entry:
                raise ValueError(t("output_integrity", entry=bad_entry))
        if overwrite:
            temporary_path.replace(output_path)
        else:
            if output_path.exists():
                output_path = unique_output_path(input_path, FIXED_SUFFIX)
            temporary_path.rename(output_path)
    except BaseException:
        temporary_path.unlink(missing_ok=True)
        raise
    return output_path, repairs, issues, bundle_count


def analyze_one(path_text: str, overwrite: bool = False) -> dict[str, Any]:
    """处理单个 mod 并把结果收敛成可跨进程传递的字典（界面层负责排版）。"""
    input_path = Path(clean_path_text(path_text))
    payload: dict[str, Any] = {
        "status": STATUS_FAILED,
        "input": str(input_path),
        "output": "",
        "repairs": 0,
        "issues": [],
        "error": "",
    }
    try:
        output_path, repairs, issues, _bundle_count = process_mod(input_path, overwrite)
    except Exception as exc:
        payload["error"] = f"{type(exc).__name__}: {exc}"
        return payload

    payload["repairs"] = len(repairs)
    payload["issues"] = list(issues)
    if output_path is not None:
        payload["output"] = str(output_path)
        payload["status"] = STATUS_FIXED
    elif issues:
        payload["status"] = STATUS_ISSUE
    else:
        payload["status"] = STATUS_CLEAN
    return payload


def batch_worker_count(total: int, requested: int = 0) -> int:
    if total <= 1:
        return 1
    if requested > 0:
        return max(1, min(requested, total))
    cpu_count = os.cpu_count() or 1
    return max(1, min(cpu_count, 8, total))


def run_batch(
    paths: list[Path],
    overwrite: bool = False,
    jobs: int = 0,
    on_start: Any = None,
) -> Any:
    """按顺序产出每个文件的处理结果；jobs>1 时用多进程并行。"""
    total = len(paths)
    workers = batch_worker_count(total, jobs)
    if workers <= 1:
        for path in paths:
            if on_start is not None:
                on_start(str(path))
            yield analyze_one(str(path), overwrite)
        return

    try:
        from concurrent.futures import ProcessPoolExecutor

        pool = ProcessPoolExecutor(max_workers=workers)
    except Exception:
        pool = None
    if pool is None:
        for path in paths:
            if on_start is not None:
                on_start(str(path))
            yield analyze_one(str(path), overwrite)
        return

    try:
        futures = [pool.submit(analyze_one, str(path), overwrite) for path in paths]
        for path, future in zip(paths, futures):
            try:
                yield future.result()
            except Exception as exc:
                yield {
                    "status": STATUS_FAILED,
                    "input": str(path),
                    "output": "",
                    "repairs": 0,
                    "issues": [],
                    "error": f"{type(exc).__name__}: {exc}",
                }
    finally:
        pool.shutdown(wait=True)


def parse_cli(arguments: list[str]) -> tuple[list[str], int]:
    """解析 `--serial` / `--jobs N`，其余参数视作待处理的路径。"""
    paths: list[str] = []
    jobs = 0
    index = 0
    while index < len(arguments):
        argument = arguments[index]
        lowered = argument.lower()
        if lowered == "--serial":
            jobs = 1
        elif lowered == "--jobs" and index + 1 < len(arguments):
            index += 1
            jobs = _positive_int(arguments[index], jobs)
        elif lowered.startswith("--jobs="):
            jobs = _positive_int(argument.split("=", 1)[1], jobs)
        elif not argument.startswith("--") and clean_path_text(argument):
            paths.append(argument)
        index += 1
    return paths, jobs


def _positive_int(text: str, fallback: int) -> int:
    try:
        value = int(text.strip())
    except Exception:
        return fallback
    return max(1, min(value, 64))


def configure_console() -> None:
    for name in ("stdout", "stderr"):
        stream = getattr(sys, name, None)
        if stream is None:
            setattr(sys, name, io.StringIO())
            continue
        reconfigure = getattr(stream, "reconfigure", None)
        if reconfigure is None:
            continue
        try:
            reconfigure(errors="replace")
        except Exception:
            pass


def program_directory() -> Path:
    if getattr(sys, "frozen", False):
        return Path(sys.executable).resolve().parent
    return Path(__file__).resolve().parent


def crash_log_directories() -> list[Path]:
    directories: list[Path] = []
    for candidate in (program_directory(), Path(tempfile.gettempdir()), Path.cwd()):
        try:
            resolved = Path(candidate)
        except Exception:
            continue
        if resolved not in directories:
            directories.append(resolved)
    return directories


def write_crash_log(details: str) -> Path | None:
    lines = [
        f"{APP_NAME} {APP_VERSION}",
        f"Python：{sys.version}",
        f"可执行文件：{sys.executable}",
        f"工作目录：{Path.cwd()}",
        "",
        details,
    ]
    text = "\n".join(lines) + "\n"
    for directory in crash_log_directories():
        try:
            path = directory / CRASH_LOG_NAME
            path.write_text(text, encoding="utf-8-sig")
            return path
        except Exception:
            continue
    return None


def read_line(prompt: str) -> str | None:
    try:
        return input(prompt)
    except (EOFError, KeyboardInterrupt):
        print()
        return None
    except Exception:
        return None


def wait_for_enter(prompt: str) -> None:
    stdin = getattr(sys, "stdin", None)
    if stdin is None:
        return
    try:
        if not stdin.isatty():
            return
    except Exception:
        return
    read_line(prompt)


def clean_path_text(text: str) -> str:
    return text.replace("\u200b", "").strip().strip('"').strip("'").strip()


def is_cancelled(answer: str) -> bool:
    normalized = answer.strip().strip("\ufeff\u200b").strip().replace(" ", "").lower()
    return normalized in {"n", "no", "q", "cancel", "取消"}


def find_mods(directory: Path) -> list[Path]:
    found: list[Path] = []
    for path in sorted(directory.rglob(f"*{MOD_SUFFIX}")):
        if not path.is_file() or path.name.startswith(".") or is_fixed_output(path):
            continue
        found.append(path)
    return found


def split_paths(text: str) -> list[str]:
    tokens = [
        clean_path_text(quoted or bare)
        for quoted, bare in re.findall(r'"([^"]*)"|(\S+)', text)
    ]
    tokens = [token for token in tokens if token]
    paths: list[str] = []
    index = 0
    while index < len(tokens):
        merged = tokens[index]
        next_index = index + 1
        while not Path(merged).exists() and next_index < len(tokens):
            merged = f"{merged} {tokens[next_index]}"
            next_index += 1
        paths.append(merged)
        index = next_index
    return paths


def collect_targets(paths: list[str]) -> list[Path]:
    targets: list[Path] = []
    for item in paths:
        path = Path(item)
        if path.is_dir():
            found = find_mods(path)
            if not found:
                print(t("dir_without_mods", suffix=MOD_SUFFIX, path=path))
            targets.extend(found)
        else:
            targets.append(path)
    unique: list[Path] = []
    seen: set[str] = set()
    for path in targets:
        key = str(path.resolve()).casefold()
        if key in seen:
            continue
        seen.add(key)
        unique.append(path)
    return unique


def ask_overwrite() -> bool:
    answer = read_line(
        "\n是否直接覆盖原始 mod？\n"
        "  y  覆盖原文件（不再生成修复版副本，原包将被替换，无法还原）\n"
        "  回车 保留原包，另存为 _修复版_Fixed 副本\n"
        "请选择后按 Enter："
    )
    if answer is None:
        return False
    normalized = answer.strip().strip("\ufeff\u200b").strip().lower()
    return normalized in {"y", "yes", "是", "覆盖"}


def announce(path_text: str) -> None:
    print(f"\n检查：{path_text}")


def report_result(result: dict[str, Any], overwrite: bool = False) -> str:
    status = str(result.get("status", STATUS_FAILED))
    if status == STATUS_FAILED:
        print(f"失败：{result.get('error') or '未知错误'}")
        return STATUS_FAILED
    if status == STATUS_FIXED:
        print(f"已覆盖原包：{result['output']}" if overwrite else f"已生成：{result['output']}")
        print(f"修复条目：{result['repairs']}")
        return STATUS_FIXED
    if status == STATUS_ISSUE:
        print("发现无法安全自动修复的条目，没有生成修复包。")
        for issue in result["issues"]:
            print(f"  - {issue}")
        return STATUS_ISSUE
    print("没有发现可安全自动修复或清理的条目。")
    return STATUS_CLEAN


def process_all(paths: list[Path], overwrite: bool = False, jobs: int = 0) -> dict[str, int]:
    summary = {STATUS_FIXED: 0, STATUS_CLEAN: 0, STATUS_ISSUE: 0, STATUS_FAILED: 0}
    total = len(paths)
    serial = batch_worker_count(total, jobs) <= 1
    for index, result in enumerate(run_batch(paths, overwrite, jobs, announce if serial else None), start=1):
        print(f"[{index}/{total}]")
        if not serial:
            print(f"\n检查：{result['input']}")
        summary[report_result(result, overwrite)] += 1
    return summary


def print_summary(summary: dict[str, int], overwrite: bool = False) -> None:
    print("\n===== 汇总 =====")
    print(f"共处理：{sum(summary.values())}")
    print(f"{'已覆盖原包' if overwrite else '已生成修复包'}：{summary[STATUS_FIXED]}")
    print(f"无需处理：{summary[STATUS_CLEAN]}")
    print(f"无法自动修复：{summary[STATUS_ISSUE]}")
    print(f"处理失败：{summary[STATUS_FAILED]}")


def handle_directory_scan(jobs: int = 0) -> None:
    default_dir = program_directory()
    print(f"\n默认扫描目录：{default_dir}")
    text = read_line("按 Enter 直接扫描该目录，或粘贴/拖入其他目录路径：")
    if text is None:
        return
    text = clean_path_text(text)
    target = Path(text) if text else default_dir
    if not target.is_dir():
        print(f"不是有效目录：{target}")
        return
    found = find_mods(target)
    if not found:
        print(f"目录里没有找到 {MOD_SUFFIX} 文件（已跳过修复产物）：{target}")
        return
    print(f"\n找到 {len(found)} 个 {MOD_SUFFIX} 文件：")
    for path in found:
        print(f"  - {path}")
    answer = read_line("\n按 Enter 开始修复，输入 n 取消：")
    if answer is None or is_cancelled(answer):
        print("已取消。")
        return
    overwrite = ask_overwrite()
    print_summary(process_all(found, overwrite, jobs), overwrite)


def handle_drag_drop(jobs: int = 0) -> None:
    print(f"\n请把 1 个或多个 {MOD_SUFFIX} 文件直接拖进本窗口，然后按 Enter。")
    print("（也可以拖入存放 zipmod 的目录，程序会扫描其中的 zipmod）")
    text = read_line("> ")
    if text is None:
        return
    paths = split_paths(text)
    if not paths:
        print("没有识别到路径，请重新拖入。")
        return
    print("\n识别到：")
    for item in paths:
        print(f"  - {item}")
    targets = collect_targets(paths)
    if not targets:
        print(f"没有可处理的 {MOD_SUFFIX} 文件。")
        return
    overwrite = ask_overwrite()
    print_summary(process_all(targets, overwrite, jobs), overwrite)


def main() -> int:
    dragged, jobs = parse_cli(sys.argv[1:])
    if dragged:
        targets = collect_targets(dragged)
        overwrite = ask_overwrite()
        summary = process_all(targets, overwrite, jobs)
        print_summary(summary, overwrite)
        wait_for_enter("处理结束。按 Enter 关闭窗口。")
        return 0 if summary[STATUS_FAILED] == 0 else 1

    print(f"{APP_NAME} {APP_VERSION}")
    print("提示：把 .zipmod 拖到本程序图标上也可以直接开始。")
    if UnityPy is None:
        print("\n警告：UnityPy 组件未加载，修复功能不可用。")
        if UNITYPY_IMPORT_ERROR is not None:
            print(f"  原因：{type(UNITYPY_IMPORT_ERROR).__name__}: {UNITYPY_IMPORT_ERROR}")
        print("  源码运行：py -m pip install -r requirements.txt")
        print("  打包版：用 build.bat 重新构建。")
    while True:
        print(MENU_TEXT)
        choice = read_line("请输入序号后按 Enter：")
        if choice is None:
            return 0
        choice = choice.strip().lower()
        if not choice:
            continue
        if choice in {"0", "q", "quit", "exit", "退出"}:
            return 0
        if choice in {"1", "１"}:
            handle_directory_scan(jobs)
        elif choice in {"2", "２"}:
            handle_drag_drop(jobs)
        else:
            print("无效输入，请输入 1、2 或 0。")


def run() -> int:
    configure_console()
    try:
        return main()
    except SystemExit:
        raise
    except BaseException:
        details = traceback.format_exc()
        try:
            print("\n程序异常终止，详细信息如下：")
            print(details)
        except Exception:
            pass
        log_path = write_crash_log(details)
        if log_path is None:
            try:
                print("\n无法写入错误日志，请截图上面的信息反馈。")
            except Exception:
                pass
        else:
            try:
                print(f"\n错误日志：{log_path}")
            except Exception:
                pass
        wait_for_enter("按 Enter 关闭窗口。")
        return 1


if __name__ == "__main__":
    from multiprocessing import freeze_support

    freeze_support()
    try:
        exit_code = run()
    except SystemExit:
        raise
    except BaseException:
        raise SystemExit(1)
    raise SystemExit(exit_code)
