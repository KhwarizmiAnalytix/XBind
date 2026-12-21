# SPDX-FileCopyrightText: Copyright (c) 2025-2026 XSigma
# SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0 OR LicenseRef-Commercial

"""``xbind`` command line.

xbind parse    --config xbind.toml --out api.json
xbind parse    --module ExampleCore --prefix EXAMPLECORE --include-dir include --out api.json
xbind generate --model api.json --lang python --out build/bindings/python
xbind check    --model api.json
xbind docs     --model api.json --out build/docs   # API reference for each language
xbind outputs  --lang python --module ExampleCore --include-dir include
xbind init     path/to/ExampleCore      # create bindings/, the packaging project
xbind macros   EXAMPLECORE              # annotation macros for the export header
xbind info
"""

from __future__ import annotations

import argparse
import json
import sys
import warnings
from pathlib import Path

from xbind import SCHEMA_VERSION, __version__, plugins
from xbind.annotations import LANGUAGES
from xbind.diagnostics import BindError, Diagnostic, Severity
from xbind.frontend.headers import annotated_headers, digest, discover_headers
from xbind.model import io
from xbind.model.api import Module, TypeIndex

SCHEMA = Path(__file__).parent / "model" / "schema" / "api.schema.json"


def _print(diags: list[Diagnostic]) -> None:
    for d in diags:
        print(d.format(), file=sys.stderr)


def _languages(text: str) -> tuple[str, ...]:
    langs = tuple(x.strip() for x in text.replace(";", ",").split(",") if x.strip())
    unknown = [x for x in langs if x not in plugins.backends()]
    if unknown:
        raise SystemExit(
            f"xbind: unknown language(s): {', '.join(unknown)}; "
            f"available: {', '.join(sorted(plugins.backends()))}"
        )
    return langs


def _imports(paths: list[str]) -> list[Module]:
    return [io.load(Path(p)) for p in paths]


def _stale_imports(imported: list[Module], flags: list[str]) -> list[Diagnostic]:
    """Imported modules built from other headers than the ones on the include path."""
    roots = [Path(f[2:]) for f in flags if f.startswith("-I")]
    out: list[Diagnostic] = []
    for mod in imported:
        root = next(
            (r for r in roots if mod.headers and (r / mod.headers[0]).is_file()), None
        )
        found = digest(roots, mod.headers)
        if mod.headers_digest and root and found != mod.headers_digest:
            out.append(
                Diagnostic(
                    Severity.ERROR,
                    f"the {mod.name} headers in {root} differ from the ones "
                    f"{mod.package or mod.name} was built from; objects passed between the two "
                    "modules would be corrupted",
                    hint=f"build both against the same {mod.name} sources",
                )
            )
    return out


def schema_errors(data: object) -> list[str]:
    import jsonschema

    schema = json.loads(SCHEMA.read_text(encoding="utf-8"))
    validator = jsonschema.Draft202012Validator(schema)
    return [
        f"{'/'.join(str(p) for p in e.absolute_path)}: {e.message}"
        for e in sorted(
            validator.iter_errors(data), key=lambda e: list(e.absolute_path)
        )
    ]


def _headers(args: argparse.Namespace) -> list[Path]:
    out: list[Path] = []
    for h in args.headers or []:
        p = Path(h)
        if not p.is_absolute():
            # Relative headers are relative to the first include directory.
            p = Path(args.include_dir[0]) / p
        out.append(p.resolve())
    return out


# ---------------------------------------------------------------------- commands
def cmd_parse(args: argparse.Namespace) -> int:
    from xbind.frontend import flags as flagmod
    from xbind.frontend.headers import write_depfile
    from xbind.frontend.parser import ParseOptions, parse
    from xbind.model.resolve import resolve
    from xbind.model.validate import validate

    expose: dict[str, list[str]] = {}
    annotations: dict[str, list[str]] = {}
    if args.config:
        from xbind import project

        config = project.load(args.config)
        roots, headers = project.paths(args.config, config)
        args.module = args.module or config.target
        args.prefix = args.prefix or config.prefix
        args.package = args.package or config.package
        args.namespace = args.namespace or config.namespace
        args.version = args.version or config.version
        args.excel_prefix = args.excel_prefix or config.excel_prefix
        args.languages = args.languages or ",".join(config.languages)
        args.include_dir = args.include_dir or [str(p) for p in roots]
        args.headers = args.headers or [str(p) for p in headers]
        expose = config.expose
        annotations = config.annotations
    if not args.module or not args.prefix or not args.include_dir:
        raise BindError(
            [
                Diagnostic(
                    Severity.ERROR,
                    "provide --config or --module, --prefix and --include-dir",
                )
            ]
        )
    args.languages = args.languages or "python"
    flags: list[str] = []
    for f in args.flags_file or []:
        flags += flagmod.read_flags_file(Path(f))
    for f in args.cmake_options or []:
        flags += flagmod.cmake_options(Path(f))
    if args.compile_commands:
        flags += flagmod.from_compile_commands(
            Path(args.compile_commands), Path(args.include_dir[0])
        )
    flags += [f"-I{p}" for p in args.I or []] + [f"-D{d}" for d in args.D or []]
    opts = ParseOptions(
        module=args.module,
        prefix=args.prefix,
        namespace=args.namespace or "",
        package=args.package or "",
        excel_prefix=args.excel_prefix or "",
        version=args.version or "",
        include_dirs=[Path(p) for p in args.include_dir],
        headers=_headers(args),
        std=args.std,
        flags=flags,
        libclang=args.libclang,
        config=args.config,
        collect_dependencies=bool(args.depfile),
        expose=expose,
        annotations=annotations,
    )
    result = parse(opts)
    imported = _imports(args.imports or [])
    from xbind.frontend.abi import record

    record(result, opts, imported)
    result.module.imports = sorted(m.name for m in imported)
    libraries = {
        name: args.package or args.module.lower() for name in args.library or []
    }
    for m in imported:
        libraries.update(m.libraries)
    result.module.libraries = dict(sorted(libraries.items()))
    index = resolve(result.module, result.support, imported)
    diags = [
        *result.diagnostics.items,
        *_stale_imports(imported, flags),
        *validate(result.module, index, _languages(args.languages)),
    ]
    _print(diags)
    if any(d.severity is Severity.ERROR for d in diags):
        n = sum(d.severity is Severity.ERROR for d in diags)
        print(f"xbind: {n} error(s); api.json not written", file=sys.stderr)
        return 1
    out = Path(args.out)
    if args.check:
        current = out.read_text(encoding="utf-8") if out.exists() else ""
        if current != io.dumps(result.module):
            print(
                f"xbind: {out} is out of date; regenerate it with `xbind parse`",
                file=sys.stderr,
            )
            return 1
        return 0
    if args.depfile:
        write_depfile(args.depfile, out, result.dependencies)
    io.save(result.module, out)
    if args.verbose:
        for s in result.module.skipped:
            print(f"{s.location}: skipped {s.name}: {s.reason}", file=sys.stderr)
    return 0


def cmd_generate(args: argparse.Namespace) -> int:
    from xbind.backends import GenerateOptions, write_files

    module = io.load(Path(args.model))
    imported = _imports(args.imports or [])
    index = TypeIndex(module, imported)
    backend_cls = plugins.backends()[args.lang]
    if SCHEMA_VERSION not in backend_cls.schema_versions:
        raise SystemExit(
            f"xbind: backend '{args.lang}' does not read schema "
            f"version {SCHEMA_VERSION}"
        )
    options = GenerateOptions(
        extensions_dir=Path(args.extensions) if args.extensions else None,
        templates_dir=Path(args.templates) if args.templates else None,
        license_header=args.license_header.read_text(encoding="utf-8-sig")
        if args.license_header
        else "",
    )
    with warnings.catch_warnings(record=True) as caught:
        warnings.simplefilter("always")
        files = backend_cls().generate(module, index, options)
    for w in caught:
        print(f"warning: {w.message}", file=sys.stderr)
    write_files(Path(args.out), files)
    if args.verbose:
        for f in files:
            print(Path(args.out) / f.path)
    return 0


def cmd_docs(args: argparse.Namespace) -> int:
    from xbind.backends import GenerateOptions, write_files
    from xbind.reference import render

    module = io.load(Path(args.model))
    index = TypeIndex(module, _imports(args.imports or []))
    available = plugins.backends()
    if args.languages:
        languages = _languages(args.languages)
        missing = [x for x in languages if not hasattr(available[x], "reference")]
        if missing:
            raise SystemExit(f"xbind: no API reference for: {', '.join(missing)}")
    else:
        order = ("python", "java", "csharp", "capi", "excel")
        languages = tuple(
            sorted(
                (n for n in available if hasattr(available[n], "reference")),
                key=lambda n: (order.index(n) if n in order else len(order), n),
            )
        )
    options = GenerateOptions(
        extensions_dir=Path(args.extensions) if args.extensions else None
    )
    refs = []
    with warnings.catch_warnings(record=True) as caught:
        warnings.simplefilter("always")
        for name in languages:
            refs.append(available[name]().reference(module, index, options))  # type: ignore[attr-defined]
    for w in caught:
        print(f"warning: {w.message}", file=sys.stderr)
    files = render(module, refs)
    write_files(Path(args.out), files)
    if args.verbose:
        for f in files:
            print(Path(args.out) / f.path)
    return 0


def _checked_model(path: Path) -> Module:
    text = path.read_text(encoding="utf-8")
    try:
        errors = schema_errors(json.loads(text))
    except json.JSONDecodeError as exc:
        errors = [str(exc)]
    if errors:
        raise BindError(
            [Diagnostic(Severity.ERROR, f"{path}: schema: {e}") for e in errors]
        )
    return io.loads(text, str(path))


def cmd_check(args: argparse.Namespace) -> int:
    from xbind.model.compatibility import breaking_changes
    from xbind.model.validate import validate

    module = _checked_model(Path(args.model))
    index = TypeIndex(module, _imports(args.imports or []))
    languages = _languages(args.languages)
    diags = validate(module, index, languages)
    if args.baseline:
        diags.extend(
            breaking_changes(
                _checked_model(args.baseline), module, languages, index.imported
            )
        )
    _print(diags)
    return 1 if any(d.severity is Severity.ERROR for d in diags) else 0


def cmd_outputs(args: argparse.Namespace) -> int:
    from xbind.backends import OutputSpec

    roots = [Path(p).resolve() for p in args.include_dir]
    headers = _headers(args) or discover_headers(roots)
    rel: list[str] = []
    for h in headers:
        for root in roots:
            try:
                rel.append(h.resolve().relative_to(root).as_posix())
                break
            except ValueError:
                continue
    ext_files: list[str] = []
    if args.extensions:
        d = Path(args.extensions) / args.lang
        if d.is_dir():
            ext_files = sorted(str(p) for p in d.iterdir() if p.is_file())
    spec = OutputSpec(
        module=args.module,
        package=args.package or "",
        headers=tuple(rel),
        extension_files=tuple(ext_files),
    )
    for path in plugins.backends()[args.lang]().outputs(spec):
        print(path)
    return 0


def cmd_init(args: argparse.Namespace) -> int:
    from xbind import project

    repo = Path(args.repo).resolve()
    overrides = {
        k: getattr(args, k) or ""
        for k in ("target", "prefix", "namespace", "package", "version", "include_dir")
    }
    for path in project.init(repo, overrides, args.force):
        print(f"wrote {path}")
    config = project.load(project.config_file(repo))
    roots = [repo / d for d in config.include]
    if not config.expose and not annotated_headers(
        discover_headers(roots), config.prefix
    ):
        print(
            f"next: select declarations in [expose] or add the output of `xbind "
            f"macros {config.prefix}` to the export header and annotate the API."
        )
    return 0


def cmd_merge_jars(args: argparse.Namespace) -> int:
    from xbind.project.jars import merge_jars

    merge_jars(args.jars, args.out)
    return 0


def cmd_config(args: argparse.Namespace) -> int:
    """Resolve all paths once for CMake, using the CLI's TOML reader."""
    from xbind import project

    c = project.load(args.config)
    roots, headers = project.paths(args.config, c)
    print(
        json.dumps(
            {
                "target": c.target,
                "prefix": c.prefix,
                "namespace": c.namespace,
                "package": c.package,
                "version": c.version,
                "excel_prefix": c.excel_prefix,
                "languages": ";".join(c.languages),
                "include_dir": ";".join(p.as_posix() for p in roots),
                "headers": ";".join(p.as_posix() for p in headers),
            }
        )
    )
    return 0


def cmd_macros(args: argparse.Namespace) -> int:
    from xbind.project import macro_block

    print(macro_block(args.prefix), end="")
    return 0


def cmd_info(args: argparse.Namespace) -> int:
    print(f"XBind {__version__} (api.json schema {SCHEMA_VERSION})")
    print(f"cmake dir      : {Path(__file__).parent / 'cmake'}")
    try:
        from xbind.frontend import libclang

        info = libclang.configure(args.libclang)
        print(f"libclang       : {info.library or '(bundled with the libclang wheel)'}")
        print(f"  version      : {info.version}")
        print(f"  chosen by    : {info.source}")
        print(f"  resource dir : {info.resource_dir or '(none found)'}")
    except Exception as exc:  # noqa: BLE001 - report, don't crash
        print(f"libclang       : unavailable ({exc})")
    for group, names in plugins.describe().items():
        status = []
        for n in names:
            if group == "backends" and not plugins.backends()[n].implemented:
                status.append(f"{n} (planned)")
            else:
                status.append(n)
        print(f"{group:<15}: {', '.join(status) or '-'}")
    return 0


def cmd_cmake_dir(_args: argparse.Namespace) -> int:
    print(Path(__file__).parent / "cmake")
    return 0


# ---------------------------------------------------------------------- parser
def _common_module(p: argparse.ArgumentParser, required: bool = True) -> None:
    p.add_argument("--module", required=required, help="library name, e.g. ExampleCore")
    p.add_argument("--package", help="Python import name, e.g. example.dates")
    p.add_argument(
        "--include-dir",
        action="append",
        required=required,
        help="public include directory (repeatable); only declarations under it "
        "are read",
    )
    p.add_argument(
        "--headers",
        nargs="*",
        help="headers to parse (default: every header "
        "under the include directories that uses <PREFIX>_EXPOSE)",
    )


def build_parser() -> argparse.ArgumentParser:
    ap = argparse.ArgumentParser(
        prog="xbind",
        description=__doc__,
        formatter_class=argparse.RawDescriptionHelpFormatter,
    )
    ap.add_argument("--version", action="version", version=f"XBind {__version__}")
    sub = ap.add_subparsers(dest="command", required=True)

    p = sub.add_parser("parse", help="C++ annotations or TOML selection -> api.json")
    _common_module(p, False)
    p.add_argument("--config", type=Path, help="xbind.toml configuration")
    p.add_argument("--prefix", help="annotation macro prefix, e.g. EXAMPLECORE")
    p.add_argument("--namespace", help="C++ namespace, e.g. examplecore")
    p.add_argument("--excel-prefix", help="Excel function prefix, e.g. DT")
    p.add_argument(
        "--version", dest="version", help="library version recorded in api.json"
    )
    p.add_argument(
        "--flags-file", action="append", help="file with one compiler flag per line"
    )
    p.add_argument(
        "--compile-commands", help="compile_commands.json to take flags from"
    )
    p.add_argument("-I", action="append", help="extra include directory")
    p.add_argument("-D", action="append", help="extra preprocessor definition")
    p.add_argument("--std", default="c++20", help="C++ standard (default: c++20)")
    p.add_argument("--cmake-options", action="append", help=argparse.SUPPRESS)
    p.add_argument("--libclang", help="libclang shared library to use")
    p.add_argument(
        "--import",
        dest="imports",
        action="append",
        help="api.json of a dependency whose types this module uses",
    )
    p.add_argument(
        "--library",
        action="append",
        metavar="NAME",
        help="shared library that the package ships (repeatable)",
    )
    p.add_argument(
        "--languages",
        help="languages to validate for (comma separated; default: python)",
    )
    p.add_argument("--out", required=True, help="api.json to write")
    p.add_argument(
        "--depfile", type=Path, help="write Clang include dependencies for --out"
    )
    p.add_argument(
        "--check",
        action="store_true",
        help="fail if --out differs from what would be written (CI)",
    )
    p.add_argument(
        "-v", "--verbose", action="store_true", help="list skipped declarations"
    )
    p.set_defaults(func=cmd_parse)

    p = sub.add_parser("generate", help="api.json -> bindings for one language")
    p.add_argument("--model", required=True)
    p.add_argument(
        "--lang", required=True, choices=sorted(plugins.backends()) or LANGUAGES
    )
    p.add_argument("--out", required=True)
    p.add_argument("--import", dest="imports", action="append")
    p.add_argument("--extensions", help="bindings/extensions directory")
    p.add_argument(
        "--license-header",
        type=Path,
        help="UTF-8 plain text for generated source notices",
    )
    p.add_argument(
        "--templates", help="bindings/templates directory (overrides; discouraged)"
    )
    p.add_argument("-v", "--verbose", action="store_true", help="list written files")
    p.set_defaults(func=cmd_generate)

    p = sub.add_parser(
        "docs", help="api.json -> Markdown API reference, one page per language"
    )
    p.add_argument("--model", required=True)
    p.add_argument("--out", required=True, help="directory for index.md and the pages")
    p.add_argument("--import", dest="imports", action="append")
    p.add_argument(
        "--languages",
        help="languages to document (comma separated; default: every built-in one)",
    )
    p.add_argument("--extensions", help="bindings/extensions directory")
    p.add_argument("-v", "--verbose", action="store_true", help="list written files")
    p.set_defaults(func=cmd_docs)

    p = sub.add_parser("check", help="validate an api.json (schema and binding rules)")
    p.add_argument("--model", required=True)
    p.add_argument("--import", dest="imports", action="append")
    p.add_argument("--languages", default="python")
    p.add_argument(
        "--baseline",
        type=Path,
        help="fail on breaking changes from this earlier api.json",
    )
    p.set_defaults(func=cmd_check)

    p = sub.add_parser(
        "outputs", help="list the files `generate` writes (for build systems)"
    )
    _common_module(p)
    p.add_argument("--lang", required=True)
    p.add_argument("--extensions")
    p.set_defaults(func=cmd_outputs)

    p = sub.add_parser(
        "init",
        help="create or refresh <repo>/bindings/, the project that builds the packages",
    )
    p.add_argument(
        "repo", nargs="?", default=".", help="root of the library (default: .)"
    )
    for name, text in (
        ("target", "CMake library target"),
        ("prefix", "annotation macro prefix"),
        ("namespace", "C++ namespace"),
        ("package", "Python import name"),
        ("version", "library version"),
    ):
        p.add_argument(f"--{name}", help=f"{text} (default: read from the repository)")
    p.add_argument(
        "--force", action="store_true", help="overwrite files written by hand"
    )
    p.add_argument(
        "--include-dir", help="public header directory relative to the repository"
    )
    p.set_defaults(func=cmd_init)

    p = sub.add_parser("config", help="print resolved project settings for build tools")
    p.add_argument("config", type=Path)
    p.set_defaults(func=cmd_config)

    p = sub.add_parser("merge-jars", help="combine platform builds of one Java binding")
    p.add_argument("jars", nargs="+", type=Path)
    p.add_argument("--out", type=Path, required=True)
    p.set_defaults(func=cmd_merge_jars)

    p = sub.add_parser(
        "macros", help="print the annotation macros for an export header"
    )
    p.add_argument("prefix", help="macro prefix, e.g. EXAMPLECORE")
    p.set_defaults(func=cmd_macros)

    p = sub.add_parser("info", help="show libclang, plugin and CMake information")
    p.add_argument("--libclang")
    p.set_defaults(func=cmd_info)

    p = sub.add_parser(
        "cmake-dir", help="print the directory holding XBindConfig.cmake"
    )
    p.set_defaults(func=cmd_cmake_dir)
    return ap


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    try:
        return int(args.func(args))
    except BindError as exc:
        _print(exc.diagnostics)
        return 1
    except FileNotFoundError as exc:
        print(f"xbind: {exc}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
