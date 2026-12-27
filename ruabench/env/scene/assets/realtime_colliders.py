"""Pre-baked realtime collider overlay manifest, validation, and path resolution."""

from __future__ import annotations

import json
import os
from dataclasses import dataclass
from functools import lru_cache
from pathlib import Path

from ruabench.core.config import (
    configured_asset_root,
    resource_root_path,
)

MANIFEST_FILENAME = "MANIFEST.json"

_MANIFEST_CACHE: dict[tuple[str, int, int, int], dict] = {}


def _assets_root(assets_root: Path | None = None) -> Path:
    if assets_root is not None:
        return Path(assets_root).expanduser().resolve()
    return (configured_asset_root() or resource_root_path() / "assets").resolve()


def realtime_colliders_root(*, assets_root: Path | None = None) -> Path:
    """Resolve the realtime_colliders overlay directory.

    Resolution order:
    1. RUABENCH_REALTIME_COLLIDERS env var if non-empty.
    2. <asset_root>/realtime_colliders.
    """
    if env_dir := os.environ.get("RUABENCH_REALTIME_COLLIDERS", "").strip():
        return Path(env_dir).expanduser().resolve()
    return _assets_root(assets_root) / "realtime_colliders"


def _missing_colliders_error(
    missing: list[Path | str], *, assets_dir: Path, rt_root: Path
) -> FileNotFoundError:
    env_override = os.environ.get("RUABENCH_REALTIME_COLLIDERS", "").strip()
    location = (
        f"RUABENCH_REALTIME_COLLIDERS={rt_root} (asset_root={assets_dir})"
        if env_override
        else f"{rt_root} (asset_root={assets_dir})"
    )
    listed = "\n".join(f"  - {path}" for path in missing)
    return FileNotFoundError(
        f"This realtime scene requires collision layers under {location}, "
        f"but the following files or manifest entries are missing:\n{listed}\n"
        "Set RUABENCH_REALTIME_COLLIDERS to the directory containing MANIFEST.json "
        "and the matching layers for these assets."
    )


def load_manifest(
    *,
    assets_root: Path | None = None,
    realtime_root: Path | None = None,
    pack_version: str | None = None,
) -> tuple[Path, dict]:
    """Load and validate <realtime_root>/MANIFEST.json without silent fallback.

    A run that already recorded a pack_version refuses any other installed pack.
    """
    assets_dir = _assets_root(assets_root)
    rt_root = (
        Path(realtime_root).expanduser().resolve()
        if realtime_root is not None
        else realtime_colliders_root(assets_root=assets_dir)
    )
    manifest_path = rt_root / MANIFEST_FILENAME
    if not manifest_path.is_file():
        raise _missing_colliders_error([manifest_path], assets_dir=assets_dir, rt_root=rt_root)
    st = manifest_path.stat()
    cache_key = (str(manifest_path), st.st_mtime_ns, st.st_size, st.st_ino)
    data = _MANIFEST_CACHE.get(cache_key)
    if data is None:
        data = json.loads(manifest_path.read_text(encoding="utf-8"))
        if (
            not isinstance(data, dict)
            or data.get("schema_version") != 1
            or not isinstance(data.get("pack_version"), str)
            or not data["pack_version"].strip()
            or not isinstance(data.get("assets"), dict)
            or not isinstance(data.get("unchanged", []), list)
            or not all(isinstance(k, str) for k in data.get("unchanged", ()))
        ):
            raise ValueError(f"invalid realtime colliders manifest: {manifest_path}")
        overlap = data["assets"].keys() & set(data.get("unchanged", ()))
        if overlap:
            raise ValueError(f"Collider entries also listed as unchanged: {sorted(overlap)}")
        if len(_MANIFEST_CACHE) >= 32:
            _MANIFEST_CACHE.clear()
        _MANIFEST_CACHE[cache_key] = data
    if pack_version is not None and data["pack_version"] != pack_version:
        raise ValueError(
            f"Collider pack changed during this run: selected {pack_version!r}, "
            f"installed {data['pack_version']!r} at {manifest_path}"
        )
    return rt_root, data


@lru_cache(maxsize=8)
def _source_aliases(assets_dir: Path, keys: tuple[str, ...]) -> dict[Path, str]:
    # Resolved episode configs may follow an asset symlink into a shared store.
    aliases = {}
    for key in keys:
        relative = key.partition("#")[0]
        if Path(relative).is_absolute() or ".." in Path(relative).parts:
            raise ValueError(f"Invalid collider source key: {relative!r}")
        target = (assets_dir / relative).resolve()
        if aliases.setdefault(target, relative) != relative:
            raise ValueError(f"Ambiguous collider source alias: {target}")
    return aliases


def _relative_usd_key(source: Path | str, assets_dir: Path, manifest: dict) -> str | None:
    absolute = Path(os.path.abspath(source))
    if absolute.is_relative_to(assets_dir):
        return absolute.relative_to(assets_dir).as_posix()
    keys = (*manifest["assets"], *manifest.get("unchanged", ()))
    resolved = absolute.resolve()
    known = _source_aliases(assets_dir, keys).get(resolved)
    if known and (assets_dir / known).resolve() == resolved:
        return known
    # A project checkout may have switched its asset links between episodes.
    _source_aliases.cache_clear()
    return _source_aliases(assets_dir, keys).get(resolved)


def _overlay_path(rt_root: Path, entry: dict) -> Path:
    if (
        not isinstance(entry, dict)
        or not isinstance(entry.get("overlay"), str)
        or not entry["overlay"]
    ):
        raise ValueError(f"invalid realtime collider manifest entry: {entry!r}")
    count = entry.get("hull_count")
    if count is not None and (isinstance(count, bool) or not isinstance(count, int) or count < 0):
        raise ValueError(f"Invalid realtime collider hull_count: {count!r}")
    relative = entry["overlay"]
    if Path(relative).is_absolute():
        raise ValueError(f"realtime collider overlay path must be relative: {relative!r}")
    candidate = (rt_root / relative).resolve()
    if not candidate.is_relative_to(rt_root.resolve()):
        raise ValueError(f"realtime collider overlay escapes root: {relative!r}")
    return candidate


@dataclass
class ColliderOverlay:
    """A selected file and the manifest values used to resolve it."""

    path: Path
    pack_version: str
    hull_count: int | None


def resolve_realtime_collider_overlay(source, selection, *, pack_version=None):
    """An unselected object uses its own USD and does not need a pack."""
    if selection is False or selection is None:
        return None
    if selection is not True and (not isinstance(selection, str) or not selection.isidentifier()):
        raise ValueError(f"Invalid realtime_collider selection: {selection!r}")
    if not source:
        raise ValueError("A realtime_collider selection requires a USD path")
    if not Path(source).is_file():
        raise FileNotFoundError(f"Missing source USD for realtime collider: {source}")
    assets_dir = _assets_root()
    rt_root, manifest = load_manifest(assets_root=assets_dir, pack_version=pack_version)
    return _select_layer(source, selection, assets_dir, rt_root, manifest)


def _select_layer(source, selection, assets_dir, rt_root, manifest):
    rel = _relative_usd_key(source, assets_dir, manifest)
    if isinstance(selection, str) and rel is not None:
        rel = f"{rel}#{selection}"
    if rel in manifest.get("unchanged", ()):
        return None
    if rel not in manifest["assets"]:
        raise _missing_colliders_error(
            [f"{rt_root / MANIFEST_FILENAME} (missing entry for {rel or source})"],
            assets_dir=assets_dir,
            rt_root=rt_root,
        )
    entry = manifest["assets"][rel]
    overlay = _overlay_path(rt_root, entry)
    if not overlay.is_file():
        raise _missing_colliders_error([overlay], assets_dir=assets_dir, rt_root=rt_root)
    return ColliderOverlay(overlay, manifest["pack_version"], entry.get("hull_count"))


def collider_selection(parameters):
    """Use the baked counterpart of an existing fit unless the recipe overrides it."""
    if parameters.get("visual_only") or parameters.get("reuse_prim"):
        return False
    if "realtime_collider" in parameters:
        return parameters["realtime_collider"]
    return bool(
        parameters.get("simplify_convex_collider")
        or parameters.get("simplify_concave_collider")
        or parameters.get("simplify_convex_parts")
        or parameters.get("simplify_mug_body_collider")
    )


def validate_realtime_colliders(entities, resolver, scene_imports, *, pack_version=None):
    """Validate the sampled selection before starting Isaac or rebuilding a scene."""

    def selections():
        for entity in entities:
            if entity.role == "robot":
                continue
            selection = collider_selection(entity.parameters)
            if selection is not False and selection is not None:
                yield resolver.resolve(entity).usd_path, selection
        for item in scene_imports:
            if item.get("visual_only"):
                continue
            alternate = item.get("realtime_asset_path")
            if alternate and not resolver.asset_path(alternate).is_file():
                raise FileNotFoundError(f"Missing realtime import: {alternate}")
            if "realtime_collider" in item:
                source = alternate or item["asset_path"]
                yield source and resolver.asset_path(source), item["realtime_collider"]

    version = None
    for source, selection in selections():
        if selection is False or selection is None:
            continue
        if version is None:
            _, manifest = load_manifest(pack_version=pack_version)
            version = manifest["pack_version"]
        resolve_realtime_collider_overlay(source, selection, pack_version=version)
    return version


def add_collider_overlay(prim, overlay: ColliderOverlay, source_prim=None):
    """Author the stronger reference on this instance and check its composed shapes."""
    from pxr import Sdf, Usd

    layer = prim.GetStage().GetRootLayer().realPath
    path = (
        os.path.relpath(overlay.path, Path(layer).parent).replace("\\", "/")
        if layer
        else str(overlay.path)
    )
    refs = prim.GetReferences()
    reference = Sdf.Reference(path, source_prim or Sdf.Path.emptyPath)
    if not refs.AddReference(reference, position=Usd.ListPositionFrontOfPrependList):
        raise RuntimeError(f"failed to reference collider overlay: {overlay.path}")
    try:
        _check_overlay_composition(prim, overlay)
    except Exception:
        refs.RemoveReference(reference)
        raise


def _prim_custom_flag(prim, key: str) -> bool:
    getter = getattr(prim, "GetCustomDataByKey", None)
    return bool(getter(key)) if getter is not None else False


def _check_overlay_composition(prim, expected):
    from pxr import Usd, UsdPhysics

    path = expected.path
    spec = next((s for s in prim.GetPrimStack() if s.layer.realPath == str(path)), None)
    if (
        not spec
        or spec.customData.get("ruabench", {}).get("realtime_collider") is not True
        or not _prim_custom_flag(prim, "ruabench:realtime_collider")
    ):
        raise ValueError(f"Missing realtime collider marker on {prim.GetPath()} from {path}")

    # Only one subtree may be baked. Follow the unbranched overrides to the
    # marked subprim rather than charging the cart for its four sibling wheels.
    scope = node = prim
    while True:
        tags = spec.customData.get("ruabench", {})
        if tags.get("realtime_collider") is True:
            if not node or not _prim_custom_flag(node, "ruabench:realtime_collider"):
                raise ValueError(f"Missing collider subprim {spec.path} in {path}")
            scope = node
            version = tags.get("collider_pack_version")
            composed = scope.GetCustomDataByKey("ruabench:collider_pack_version")
            if version != expected.pack_version or version != composed:
                raise ValueError(
                    f"Collider pack version mismatch for {path} at {scope.GetPath()}: "
                    f"expected {expected.pack_version!r}, layer {version!r}, composed {composed!r}"
                )
            if not spec.nameChildren:
                raise ValueError(f"Empty realtime collider overlay: {path}")
        if len(spec.nameChildren) != 1:
            break
        spec = next(iter(spec.nameChildren.values()))
        node = node.GetChild(spec.name) if node else None

    if expected.hull_count is not None:
        count = sum(
            1
            for p in Usd.PrimRange(scope)
            if p.HasAPI(UsdPhysics.CollisionAPI)
            and UsdPhysics.CollisionAPI(p).GetCollisionEnabledAttr().Get() is not False
        )
        if count != expected.hull_count:
            raise ValueError(
                f"Collider hull_count mismatch for {path} at {scope.GetPath()}: expected {expected.hull_count}, got {count}"
            )
