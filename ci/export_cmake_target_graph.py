#!/usr/bin/env python3
"""Export target source/dependency edges from a CMake file API codemodel."""

import argparse
import json
import platform
from pathlib import Path


RELEVANT_OPTIONS = (
    "BUILD_TESTS",
    "BUILD_EXAMPLES",
    "BUILD_BINDINGS",
    "BUILD_C_API",
    "BUILD_PYTHON_BINDING",
    "BUILD_JAVA_BINDING",
    "BUILD_CSHARP_BINDING",
    "BUILD_CXX_BINDING",
    "BUILD_GPU",
    "BUILD_SHARED_LIBS",
    "ENABLE_NATIVE_ARCH",
    "ENABLE_LTO",
    "BUILD_DOCUMENTATION",
)


def cmake_cache(build_directory):
    path = Path(build_directory) / "CMakeCache.txt"
    values = {}
    for line in path.read_text(encoding="utf-8").splitlines():
        if line.startswith("//") or not line or ":" not in line or "=" not in line:
            continue
        key, value = line.split(":", 1)[0], line.split("=", 1)[1]
        values[key] = value
    return values


def export(index_path):
    index_path = Path(index_path).resolve()
    reply_dir = index_path.parent
    build_directory = reply_dir.parents[3]
    cache = cmake_cache(build_directory)
    index = json.loads(index_path.read_text(encoding="utf-8"))
    codemodel_ref = next(item for item in index["objects"] if item["kind"] == "codemodel")
    codemodel = json.loads((reply_dir / codemodel_ref["jsonFile"]).read_text(encoding="utf-8"))
    source_root = Path(codemodel["paths"]["source"])
    configuration = codemodel["configurations"][0]
    targets = []
    for ref in configuration["targets"]:
        target = json.loads((reply_dir / ref["jsonFile"]).read_text(encoding="utf-8"))
        sources = []
        for source in target.get("sources", []):
            path = Path(source["path"])
            if not path.is_absolute():
                path = source_root / path
            try:
                path = path.resolve().relative_to(source_root.resolve()).as_posix()
            except ValueError:
                try:
                    build_path = path.resolve().relative_to(build_directory.resolve()).as_posix()
                    path = "$BUILD/" + build_path
                except ValueError:
                    path = "$EXTERNAL/" + path.name
            sources.append({"path": path, "generated": source.get("isGenerated", False)})
        targets.append({
            "name": target["name"],
            "type": target["type"],
            "sources": sorted(sources, key=lambda item: item["path"]),
            "dependencies": sorted(
                dependency["id"].split("::", 1)[0]
                for dependency in target.get("dependencies", [])
            ),
            "artifacts": [artifact["path"] for artifact in target.get("artifacts", [])],
        })
    options = {name: cache[name] for name in RELEVANT_OPTIONS if name in cache}
    option_summary = ", ".join(f"{name}={value}" for name, value in options.items())
    host_profile = {
        "host_os": platform.system(),
        "host_architecture": platform.machine(),
    }
    host_profile.update({
        name: cache[name]
        for name in ("CMAKE_SYSTEM_NAME", "CMAKE_SYSTEM_PROCESSOR", "CMAKE_OSX_ARCHITECTURES", "CMAKE_BUILD_TYPE")
        if name in cache and cache[name]
    })
    detected_features = {
        "OpenCL": bool(cache.get("OpenCL_LIBRARY")) and "NOTFOUND" not in cache["OpenCL_LIBRARY"],
        "Metal": bool(cache.get("METAL_FRAMEWORK")) and "NOTFOUND" not in cache["METAL_FRAMEWORK"],
        "OpenMP": bool(cache.get("OpenMP_libomp_LIBRARY")) and "NOTFOUND" not in cache["OpenMP_libomp_LIBRARY"],
        "CUDA": bool(cache.get("CUDA_NVCC_EXECUTABLE")) and "NOTFOUND" not in cache["CUDA_NVCC_EXECUTABLE"],
        "Python3": cache.get("_Python3_INTERPRETER_PROPERTIES", "").split(";")[:4],
        "ROCm/HIP": any("hip" in target["name"].lower() for target in targets),
    }
    return {
        "schema_version": 1,
        "generator": index["cmake"]["generator"]["name"],
        "cmake_version": index["cmake"]["version"]["string"],
        "configuration": configuration.get("name", "single-config"),
        "cmake_options": options,
        "host_profile": host_profile,
        "detected_features": detected_features,
        "limitations": [
            f"Snapshot of one configured build profile ({option_summary}).",
            "Generated source paths outside the source tree use $BUILD or $EXTERNAL placeholders; no host absolute paths are recorded.",
            "Target/source/link edges describe build structure, not copyright ownership, legal independence, license compatibility, or redistribution rights.",
            "Detected host backends, system/imported dependency versions, and exact runtime redistributions are specific to this build and are not resolved by the CMake codemodel.",
        ],
        "targets": sorted(targets, key=lambda item: item["name"]),
    }


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("index", help="CMake file API index-*.json")
    parser.add_argument("output", help="Output JSON file")
    args = parser.parse_args()
    Path(args.output).write_text(json.dumps(export(args.index), indent=2) + "\n", encoding="utf-8")


if __name__ == "__main__":
    main()
