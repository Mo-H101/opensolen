from __future__ import annotations

from email.message import Message
import importlib.util
import json
from pathlib import Path
import sys
from types import ModuleType

from app.core.config import REPO_ROOT


def _load_checker_module() -> ModuleType:
    script_path = REPO_ROOT / "scripts" / "check_python_wheels.py"
    spec = importlib.util.spec_from_file_location("check_python_wheels", script_path)
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = module
    spec.loader.exec_module(module)
    return module


class _FakeDist:
    def __init__(
        self,
        name: str,
        version: str = "1.0.0",
        *,
        license_field: str = "",
        license_expression: str = "",
        classifiers: list[str] | None = None,
        files: list[str] | None = None,
    ) -> None:
        self.version = version
        self.files = files if files is not None else [f"{name}-{version}.dist-info/LICENSE"]
        msg = Message()
        msg["Name"] = name
        if license_field:
            msg["License"] = license_field
        if license_expression:
            msg["License-Expression"] = license_expression
        for classifier in classifiers or []:
            msg["Classifier"] = classifier
        self.metadata = msg


def test_detects_copyleft_tokens_and_ignores_permissive() -> None:
    checker = _load_checker_module()
    assert "GPL" in checker.detect_copyleft_tokens(license_field="GPL-3.0-or-later")
    assert "AGPL" in checker.detect_copyleft_tokens(license_field="Dual Licensed - GNU AFFERO GPL 3.0")
    assert "LGPL" in checker.detect_copyleft_tokens(license_expression="LGPL-3.0-only AND MIT")
    assert "SSPL" in checker.detect_copyleft_tokens(license_field="SSPL-1.0")
    assert "BUSL" in checker.detect_copyleft_tokens(license_field="BUSL-1.1")
    assert "CPAL" in checker.detect_copyleft_tokens(license_field="CPAL-1.0")
    assert "EUPL" in checker.detect_copyleft_tokens(license_field="EUPL-1.2")

    assert checker.detect_copyleft_tokens(
        license_field="Apache-2.0",
        classifiers=["License :: OSI Approved :: Apache Software License"],
    ) == ()

    # Deep third-party GCC runtime exception inside a BSD LICENSE.txt should not false-positive
    bsd_with_deep_gcc_notice = "\n".join(
        [
            "Copyright (c) Example Developers",
            "Redistribution and use in source and binary forms, with or without modification,",
            "are permitted provided that the following conditions are met:",
            *[f"Clause {i}" for i in range(1, 20)],
            "License: GPL-3.0-or-later WITH GCC-exception-3.1",
        ]
    )
    assert checker.detect_copyleft_tokens(
        license_field=bsd_with_deep_gcc_notice,
        classifiers=["License :: OSI Approved :: BSD License"],
    ) == ()


def test_banned_package_and_allowlist_behavior(tmp_path: Path) -> None:
    checker = _load_checker_module()

    dists = [
        _FakeDist("fastapi", "0.115.0", license_expression="MIT"),
        _FakeDist("pymupdf", "2.3", license_field="GNU AFFERO GPL 3.0"),
        _FakeDist("espeakng-loader", "0.2.4", files=[]),
        _FakeDist("new-gpl-tool", "0.1.0", license_expression="GPL-3.0-only"),
    ]

    allowlist_path = tmp_path / "allowlist.json"
    allowlist_path.write_text(
        json.dumps(
            {
                "packages": [
                    {"name": "pymupdf", "target_milestone": "M1.2"},
                    {"name": "espeakng-loader", "target_milestone": "M1.3"},
                ]
            }
        ),
        encoding="utf-8",
    )
    allowlist = checker.load_allowlist(allowlist_path)

    report = checker.audit_distributions(dists, allowlist=allowlist)
    assert report.total_distributions == 4
    assert {f.normalized_name for f in report.allowlisted} == {"pymupdf", "espeakng-loader"}
    assert [f.normalized_name for f in report.violations] == ["new-gpl-tool"]
    assert report.missing_license_files == ("espeakng-loader==0.2.4",)


def test_allowlist_allows_clean_pass_when_no_unapproved_copyleft_exists(tmp_path: Path) -> None:
    checker = _load_checker_module()
    dists = [
        _FakeDist("fastapi", "0.115.0", license_expression="MIT"),
        _FakeDist("phonemizer", "3.6.0", license_field="GNU GENERAL PUBLIC LICENSE\nVersion 3"),
    ]
    report = checker.audit_distributions(dists, allowlist={"phonemizer": "M1.3"})
    assert report.violations == ()
    assert len(report.allowlisted) == 1
    assert report.allowlisted[0].target_milestone == "M1.3"
