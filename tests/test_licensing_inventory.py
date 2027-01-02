import tempfile
from contextlib import redirect_stderr
import unittest
import json
import io
import hashlib
import tarfile
import zipfile
from pathlib import Path
from unittest.mock import patch

from ci.artifact_sbom import make_sbom
from ci.cmake_source_area_report import build_profile_report
from ci.release_artifact_content_audit import local_asset_path, make_content_audit, validate_asset_url
from ci.release_artifact_inventory import fetch_releases, make_inventory
from ci.research_image_license_leads import make_report as make_research_image_license_leads
from ci.verify_release_asset_notices import verify_assets
from ci.licensing_inventory import (
    cli,
    container_image_references,
    configured_dependencies,
    inventory_drift,
    load_manifest,
    parse_git_history_evidence,
    refresh_inventory,
    git_output,
    unrecorded_dependencies,
    validate_component_assessments,
    validate_dependency_exceptions,
    validate_notice_files,
)


class LicensingInventoryTests(unittest.TestCase):
    def test_refresh_preserves_reviews_and_marks_new_files_unreviewed(self):
        reviewed = {"path": "src/a.c", "component": "native-library", "source_area": "core",
                    "review_status": "reviewed", "license_expression": "MIT",
                    "evidence": ["notice"], "copyright_holders": ["author"]}
        manifest = {"tracked_files": [reviewed, {"path": "removed.c"}]}
        with patch("ci.licensing_inventory.header_observations", return_value={"status": "fixture"}):
            result = refresh_inventory(manifest, {"src/a.c", "src/b.c"})
            self.assertEqual(result["tracked_files"][0], reviewed)
            added = result["tracked_files"][1]
            self.assertEqual(added["review_status"], "unreviewed")
            self.assertIsNone(added["license_expression"])
            self.assertEqual(added["historical_path_status"], "not_assessed")
            self.assertEqual(result["component_assessments"][0]["tracked_path_count"], 2)
            self.assertEqual(refresh_inventory(result, {"src/a.c", "src/b.c"}), result)

    def test_invalid_review_metadata_and_duplicate_paths_are_rejected(self):
        cases = [
            ([{"path": "a.c", "review_status": "approved"}], "invalid review status"),
            ([{"path": "a.c", "review_status": "reviewed", "license_expression": "BSD-3-Clause"}],
             "needs license evidence and copyright holders"),
            ([{"path": "a.c", "review_status": "reviewed", "license_expression": "NOASSERTION",
               "evidence": ["notice"], "copyright_holders": ["holder"]}],
             "needs license evidence and copyright holders"),
            ([{"path": "a.c", "review_status": "unreviewed", "owner": "team", "remediation": "review"}] * 2,
             "duplicate tracked path"),
        ]
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "manifest.json"
            for files, error in cases:
                path.write_text(json.dumps({"schema_version": 1, "records": [], "tracked_files": files}))
                with self.subTest(error=error), self.assertRaisesRegex(ValueError, error):
                    load_manifest(path)

    def test_cli_fails_when_manifest_validation_fails(self):
        with patch("ci.licensing_inventory.main", side_effect=ValueError("invalid manifest")):
            output = io.StringIO()
            with redirect_stderr(output):
                self.assertEqual(cli(), 1)
            self.assertIn("invalid manifest", output.getvalue())

    def test_release_asset_downloads_allow_only_github_https_hosts(self):
        good = "https://github.com/owner/repo/releases/download/v1/package.zip"
        self.assertEqual(validate_asset_url(good), good)
        for unsafe in (
            "http://github.com/owner/repo/package.zip",
            "file:///tmp/package.zip",
            "https://github.com.evil.test/package.zip",
            "https://user@github.com/owner/repo/package.zip",
        ):
            with self.subTest(url=unsafe), self.assertRaises(ValueError):
                validate_asset_url(unsafe)

    def test_release_inventory_rejects_malformed_repository_path(self):
        with self.assertRaisesRegex(ValueError, "GitHub owner/name"):
            fetch_releases("owner/../attacker")

    def test_scanner_license_leads_remain_explicitly_unreviewed(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "fixture.spdx.json"
            path.write_text(json.dumps({
                "packages": [
                    {"SPDXID": "SPDXRef-Package-a", "name": "a", "versionInfo": "1.0",
                     "licenseDeclared": "MIT"},
                    {"SPDXID": "SPDXRef-Package-b", "name": "b", "versionInfo": "2.0",
                     "licenseDeclared": "NOASSERTION"},
                ],
            }), encoding="utf-8")
            report = make_research_image_license_leads([path])
        self.assertEqual(report["source_sboms"][0]["package_count"], 2)
        self.assertEqual(report["source_sboms"][0]["packages_with_scanner_license_value"], 1)
        packages = report["package_observations"]
        self.assertEqual(packages[0]["scanner_reported_license"], "MIT")
        self.assertEqual(packages[1]["scanner_reported_license"], None)
        self.assertTrue(all(package["review_status"] == "unreviewed" for package in packages))
        self.assertTrue(all(package["owner"] and package["remediation"] for package in packages))

    def test_cmake_source_report_maps_inventory_areas_to_targets(self):
        graph = {
            "configuration": "Release",
            "targets": [
                {"name": "poker_core", "dependencies": ["OpenMP"], "sources": [
                    {"path": "src/core/eval.c", "generated": False},
                    {"path": "$BUILD/generated.c", "generated": True},
                ]},
            ],
        }
        report = build_profile_report(graph, [
            {"path": "src/core/eval.c", "source_area": "core-legacy-evaluation"},
            {"path": "include/poker_eval/core/eval.h", "source_area": "core-legacy-evaluation"},
        ])
        self.assertEqual(report["mapped_distinct_tracked_source_count"], 1)
        self.assertEqual(report["generated_or_external_source_path_count"], 1)
        self.assertEqual(report["target_dependency_edge_count"], 1)
        area = report["areas"][0]
        self.assertEqual(area["tracked_path_count"], 2)
        self.assertEqual(area["distinct_tracked_paths_in_targets"], 1)
        self.assertEqual(area["target_names"], ["poker_core"])

    def test_stale_and_new_paths_are_reported(self):
        new, stale = inventory_drift({"current.c", "new.c"}, {"current.c", "removed.c"})
        self.assertEqual(new, ["new.c"])
        self.assertEqual(stale, ["removed.c"])

    def test_new_dependency_is_reported_as_unrecorded(self):
        current = [{"name": "Threads"}, {"name": "NewLib"}]
        recorded = [{"name": "Threads"}]
        self.assertEqual(unrecorded_dependencies(current, recorded), ["NewLib"])

    def test_dependency_exception_is_scoped_approved_and_expires(self):
        exception = {
            "id": "newlib-1.2",
            "name": "newlib",
            "versions_or_constraints": ["1.2.0"],
            "rationale": "Reviewed declaration for a time-bounded migration.",
            "evidence": ["docs/governance/reviews/newlib-1.2.md"],
            "approved_by": "maintainer-reviewer",
            "approved_on": "2026-12-01",
            "expires_on": "2027-06-01",
            "status": "approved",
        }
        validate_dependency_exceptions([exception])
        current = [{"name": "newlib", "versions_or_constraints": ["1.2.0"]}]
        self.assertEqual(
            unrecorded_dependencies(current, [], [exception], as_of="2026-12-13"), []
        )
        self.assertEqual(
            unrecorded_dependencies(current, [], [exception], as_of="2026-11-30"),
            ["newlib 1.2.0"],
        )
        self.assertEqual(
            unrecorded_dependencies(current, [], [exception], as_of="2027-06-02"),
            ["newlib 1.2.0"],
        )
        changed_version = [{"name": "newlib", "versions_or_constraints": ["1.3.0"]}]
        self.assertEqual(
            unrecorded_dependencies(changed_version, [], [exception], as_of="2026-12-13"),
            ["newlib 1.3.0"],
        )

    def test_dependency_exception_requires_approval_and_evidence(self):
        incomplete = {
            "id": "newlib",
            "name": "newlib",
            "versions_or_constraints": ["1.0"],
            "rationale": "Reviewed.",
            "evidence": ["docs/governance/reviews/newlib.md"],
            "approved_by": "",
            "approved_on": "2026-12-01",
            "expires_on": "2027-01-01",
            "status": "pending",
        }
        with self.assertRaisesRegex(ValueError, "approved_by"):
            validate_dependency_exceptions([incomplete])
        incomplete["approved_by"] = "reviewer"
        with self.assertRaisesRegex(ValueError, "not approved"):
            validate_dependency_exceptions([incomplete])

    def test_pinned_container_images_are_dependency_evidence(self):
        text = (
            "FROM python:3.8-slim@sha256:" + "a" * 64 + "\n"
            "docker run anchore/syft:v1.20.0"
        )
        self.assertEqual(
            container_image_references(text),
            [
                ("anchore/syft", "v1.20.0"),
                ("python", "3.8-slim@sha256:" + "a" * 64),
            ],
        )

    def test_debian_package_reader_has_no_external_executable_dependency(self):
        dependencies = configured_dependencies()
        self.assertNotIn("dpkg-deb", {dependency["name"] for dependency in dependencies})

    def test_git_query_rejects_non_allowlisted_command_and_nul_input(self):
        with patch("ci.licensing_inventory.subprocess.run") as run:
            with self.assertRaisesRegex(ValueError, "unsupported Git query"):
                git_output("rm", "-rf", "/")
            with self.assertRaisesRegex(ValueError, "NUL-free strings"):
                git_output("show", "HEAD\x00--exec=malicious")
            run.assert_not_called()

    def test_git_history_evidence_records_rename_commit_authors_as_leads(self):
        commit_a = "a" * 40
        commit_b = "b" * 40
        output = (
            f"{commit_a}\tAda Maintainer\nM\tnew.c\n"
            f"{commit_b}\tBea Contributor\nR100\told.c\tnew.c\n"
        )
        evidence = parse_git_history_evidence(output, {"new.c", "untouched.c"})
        self.assertEqual(evidence["new.c"]["commit_count"], 2)
        self.assertEqual(evidence["new.c"]["recent_commits"], [commit_a, commit_b])
        self.assertEqual(evidence["new.c"]["git_author_names"], ["Ada Maintainer", "Bea Contributor"])
        self.assertEqual(evidence["untouched.c"]["commit_count"], 0)
        self.assertIn("do not establish", evidence["new.c"]["limit"])

    def test_release_inventory_distinguishes_published_and_draft_assets(self):
        releases = [
            {
                "tag_name": "v1",
                "name": "v1",
                "draft": False,
                "assets": [{
                    "name": "package.zip",
                    "size": 12,
                    "content_type": "application/zip",
                    "digest": "sha256:" + "a" * 64,
                    "browser_download_url": "https://example.test/package.zip",
                }],
            },
            {"tag_name": None, "name": "Draft", "draft": True, "assets": []},
        ]
        inventory = make_inventory("example/repo", releases, "2026-01-01T00:00:00Z")
        self.assertEqual(inventory["published_asset_count"], 1)
        self.assertEqual(inventory["draft_release_count"], 1)
        asset = inventory["releases"][0]["assets"][0]
        self.assertEqual(asset["sha256"], "a" * 64)
        self.assertEqual(inventory["all_asset_bytes"], 12)

    def test_release_content_audit_checks_notices_and_asset_digest(self):
        with tempfile.TemporaryDirectory() as directory:
            asset = local_asset_path(directory, "v1", "package.zip")
            with zipfile.ZipFile(asset, "w") as archive:
                archive.writestr("share/licenses/LICENSE", "license")
                archive.writestr("share/licenses/LICENCE", "historical")
                archive.writestr("share/licenses/THIRD_PARTY_NOTICES.md", "notices")
            digest = hashlib.sha256(asset.read_bytes()).hexdigest()
            releases = [{
                "tag_name": "v1",
                "draft": False,
                "assets": [{
                    "name": "package.zip",
                    "size": asset.stat().st_size,
                    "content_type": "application/zip",
                    "digest": "sha256:" + digest,
                    "browser_download_url": "https://example.test/package.zip",
                }],
            }]
            with patch("ci.release_artifact_content_audit.download_asset", return_value=digest):
                report = make_content_audit("example/repo", releases, directory, "2026-01-01T00:00:00Z")
            self.assertEqual(report["summary"]["payloads_inspected"], 1)
            self.assertEqual(report["summary"]["all_three_notice_files"], 1)
            self.assertEqual(report["assets"][0]["api_digest_status"], "matched")

    def test_release_asset_notice_gate_checks_every_archive_in_directory(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            wheelhouse = root / "wheelhouse"
            wheelhouse.mkdir()
            for name in ("good.zip", "missing.zip"):
                with zipfile.ZipFile(wheelhouse / name, "w") as archive:
                    archive.writestr("LICENSE", "license")
                    archive.writestr("LICENCE", "historical")
                    if name == "good.zip":
                        archive.writestr("THIRD_PARTY_NOTICES.md", "notices")
            with self.assertRaisesRegex(ValueError, "THIRD_PARTY_NOTICES.md"):
                verify_assets([wheelhouse])

    def test_missing_required_notice_is_detected(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            for name in ("LICENSE", "LICENCE"):
                (root / name).write_text("notice", encoding="utf-8")
            with self.assertRaisesRegex(ValueError, "THIRD_PARTY_NOTICES.md"):
                validate_notice_files(root)

    def test_unresolved_records_are_allowed_and_explicit(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "manifest.json"
            path.write_text(
                '{"schema_version":1,"records":[{"id":"unknown",'
                '"paths":["src/**"],"license_expression":null,'
                '"review_status":"incomplete"}]}', encoding="utf-8"
            )
            self.assertEqual(load_manifest(path)["records"][0]["review_status"], "incomplete")

    def test_component_assessments_cover_each_tracked_path_classification(self):
        manifest = {
            "tracked_files": [
                {"path": "src/a.c", "component": "native-library", "source_area": "core"},
                {"path": "src/b.c", "component": "native-library", "source_area": "core"},
                {"path": "docs/a.md", "component": "documentation-examples", "source_area": "docs"},
            ],
            "component_assessments": [
                {"component": "native-library", "tracked_path_count": 2,
                 "review_status": "unreviewed", "license_expression": None,
                 "owner": "maintainers", "remediation": "review origins"},
                {"component": "documentation-examples", "tracked_path_count": 1,
                 "review_status": "unreviewed", "license_expression": None,
                 "owner": "maintainers", "remediation": "review origins"},
            ],
            "source_area_assessments": [
                {"source_area": "core", "tracked_path_count": 2,
                 "review_status": "unreviewed", "license_expression": None,
                 "owner": "maintainers", "remediation": "review origins"},
                {"source_area": "docs", "tracked_path_count": 1,
                 "review_status": "unreviewed", "license_expression": None,
                 "owner": "maintainers", "remediation": "review origins"},
            ],
        }
        validate_component_assessments(manifest)

    def test_component_assessment_count_must_match_tracked_files(self):
        manifest = {
            "tracked_files": [{"path": "src/a.c", "component": "native-library"}],
            "component_assessments": [{
                "component": "native-library", "tracked_path_count": 0,
                "review_status": "unreviewed", "license_expression": None,
                "owner": "maintainers", "remediation": "review origins",
            }],
        }
        with self.assertRaisesRegex(ValueError, "positive tracked_path_count"):
            validate_component_assessments(manifest)

    def test_reviewed_record_requires_license_expression(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "manifest.json"
            path.write_text(
                '{"schema_version":1,"records":[{"id":"bad",'
                '"paths":["src/a.c"],"license_expression":null,'
                '"review_status":"reviewed"}]}', encoding="utf-8"
            )
            with self.assertRaisesRegex(ValueError, "needs a license expression"):
                load_manifest(path)

    def test_unreviewed_file_cannot_claim_a_license(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "manifest.json"
            path.write_text(
                '{"schema_version":1,"records":[],"tracked_files":[{"path":"x.c",'
                '"component":"native-library","review_status":"unreviewed","owner":"maintainers",'
                '"remediation":"review","license_expression":"BSD-3-Clause"}]}',
                encoding="utf-8",
            )
            with self.assertRaisesRegex(ValueError, "must not assert a license"):
                load_manifest(path)

    def test_tracked_file_without_review_status_is_rejected(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "manifest.json"
            path.write_text(
                '{"schema_version":1,"records":[],"tracked_files":[{"path":"x.c"}]}',
                encoding="utf-8",
            )
            with self.assertRaisesRegex(ValueError, "needs a path and review_status"):
                load_manifest(path)

    def test_unreviewed_tracked_file_requires_owner_and_remediation(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "manifest.json"
            path.write_text(
                '{"schema_version":1,"records":[],"tracked_files":[{"path":"x.c",'
                '"review_status":"unreviewed"}]}', encoding="utf-8"
            )
            with self.assertRaisesRegex(ValueError, "needs an owner and remediation path"):
                load_manifest(path)

    def test_invalid_spdx_license_expression_is_rejected(self):
        from spdx_tools.spdx.parser.parse_anything import parse_file
        from spdx_tools.spdx.validation.document_validator import validate_full_spdx_document
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "invalid.spdx.json"
            document = json.loads((Path(__file__).parents[1] / "docs/governance/source-inventory.spdx.json").read_text())
            document["files"][0]["licenseInfoInFiles"] = ["BSD-3-Clause AND NotARealLicense"]
            path.write_text(json.dumps(document), encoding="utf-8")
            parsed = parse_file(str(path))
            errors = validate_full_spdx_document(parsed, "SPDX-2.3")
            self.assertTrue(errors)

    def test_artifact_sbom_records_packaged_files_without_inventing_licenses(self):
        with tempfile.TemporaryDirectory() as directory:
            artifact = Path(directory) / "fixture.zip"
            with zipfile.ZipFile(artifact, "w") as archive:
                archive.writestr("dist-info/licenses/LICENSE", "license text")
                archive.writestr("dist-info/licenses/LICENCE", "historical license")
                archive.writestr("dist-info/licenses/THIRD_PARTY_NOTICES.md", "third-party notices")
                archive.writestr("module.py", "print('hello')")
            document = make_sbom(artifact, "fixture", "2026-01-01T00:00:00Z", require_notices=True)
            self.assertEqual(document["spdxVersion"], "SPDX-2.3")
            self.assertEqual(len(document["files"]), 4)
            license_file = next(file for file in document["files"] if file["fileName"].endswith("LICENSE"))
            self.assertEqual(license_file["licenseInfoInFiles"], ["NOASSERTION"])
            self.assertEqual(len(license_file["checksums"]), 2)
            self.assertEqual(document["packages"][0]["checksums"][0]["algorithm"], "SHA256")

    def test_artifact_sbom_accepts_windows_backslash_separators(self):
        with tempfile.TemporaryDirectory() as directory:
            artifact = Path(directory) / "fixture.zip"
            with zipfile.ZipFile(artifact, "w") as archive:
                archive.writestr("share\\licenses\\", b"")
                for name in ("LICENSE", "LICENCE", "THIRD_PARTY_NOTICES.md"):
                    archive.writestr("share\\licenses\\" + name, b"text")
                archive.writestr("bin\\fixture.exe", b"binary")
            document = make_sbom(artifact, require_notices=True)
            names = {file["fileName"] for file in document["files"]}
            self.assertEqual(len(names), 4)
            self.assertIn("./share/licenses/LICENSE", names)
            self.assertIn("./bin/fixture.exe", names)

    def test_deb_inspection_reads_data_archive_without_extracting(self):
        with tempfile.TemporaryDirectory() as directory:
            artifact = Path(directory) / "fixture.deb"
            payload = io.BytesIO()
            with tarfile.open(fileobj=payload, mode="w:gz") as archive:
                for name in ("LICENSE", "LICENCE", "THIRD_PARTY_NOTICES.md"):
                    content = name.encode("utf-8")
                    info = tarfile.TarInfo("usr/share/licenses/" + name)
                    info.size = len(content)
                    archive.addfile(info, io.BytesIO(content))
            data_tar = payload.getvalue()
            member_header = (
                f"data.tar.gz/".ljust(16) + "0".ljust(12) + "0".ljust(6) + "0".ljust(6)
                + "100644".ljust(8) + str(len(data_tar)).ljust(10) + "`\n"
            ).encode("ascii")
            artifact.write_bytes(b"!<arch>\n" + member_header + data_tar + (b"\n" if len(data_tar) & 1 else b""))
            document = make_sbom(artifact, require_notices=True)
            self.assertEqual(len(document["files"]), 3)

    def test_deb_reader_rejects_negative_member_size(self):
        with tempfile.TemporaryDirectory() as directory:
            artifact = Path(directory) / "malformed.deb"
            member_header = (
                "data.tar/".ljust(16) + "0".ljust(12) + "0".ljust(6) + "0".ljust(6)
                + "100644".ljust(8) + "-1".ljust(10) + "`\n"
            ).encode("ascii")
            artifact.write_bytes(b"!<arch>\n" + member_header)
            with self.assertRaisesRegex(ValueError, "negative ar member size"):
                make_sbom(artifact)

    def test_artifact_sbom_rejects_non_archive_and_unsafe_paths(self):
        with tempfile.TemporaryDirectory() as directory:
            artifact = Path(directory) / "fixture.zip"
            artifact.write_text("not an archive", encoding="utf-8")
            with self.assertRaisesRegex(ValueError, "ZIP, tar"):
                make_sbom(artifact)
            with zipfile.ZipFile(artifact, "w") as archive:
                archive.writestr("../outside", "content")
            with self.assertRaisesRegex(ValueError, "unsafe archive path"):
                make_sbom(artifact)

    def test_artifact_sbom_rejects_ambiguous_paths(self):
        with tempfile.TemporaryDirectory() as directory:
            artifact = Path(directory) / "fixture.zip"
            with zipfile.ZipFile(artifact, "w") as archive:
                archive.writestr("./lib//module.py", "first")
                archive.writestr("lib/module.py", "second")
            with self.assertRaisesRegex(ValueError, "duplicate file paths"):
                make_sbom(artifact)
            for name in ("/absolute", "../outside", "C:/outside", "C:relative"):
                with self.subTest(name=name):
                    with zipfile.ZipFile(artifact, "w") as archive:
                        archive.writestr(name, "content")
                    with self.assertRaisesRegex(ValueError, "unsafe archive path"):
                        make_sbom(artifact)
            artifact = Path(directory) / "fixture.tar"
            with tarfile.open(artifact, "w") as archive:
                info = tarfile.TarInfo(r"lib\module.py")
                info.size = 1
                archive.addfile(info, io.BytesIO(b"x"))
            with self.assertRaisesRegex(ValueError, "unsafe archive path"):
                make_sbom(artifact)

    def test_artifact_sbom_rejects_ambiguous_normalized_paths(self):
        with tempfile.TemporaryDirectory() as directory:
            artifact = Path(directory) / "fixture.zip"
            for names in (("./lib/a", "lib//a"), ("lib\\a", "lib/a")):
                with zipfile.ZipFile(artifact, "w") as archive:
                    for name in names:
                        archive.writestr(name, "content")
                with self.subTest(names=names), self.assertRaisesRegex(ValueError, "duplicate"):
                    make_sbom(artifact)
            for name in ("C:\\outside", "//server/share", "a/../b"):
                with zipfile.ZipFile(artifact, "w") as archive:
                    archive.writestr(name, "content")
                with self.subTest(name=name), self.assertRaisesRegex(ValueError, "unsafe archive path"):
                    make_sbom(artifact)

    def test_artifact_sbom_rejects_missing_redistribution_notices(self):
        with tempfile.TemporaryDirectory() as directory:
            artifact = Path(directory) / "fixture.tar.gz"
            with tarfile.open(artifact, "w:gz") as archive:
                info = tarfile.TarInfo("lib/libpoker-eval.so")
                info.size = 1
                archive.addfile(info, io.BytesIO(b"x"))
            with self.assertRaisesRegex(ValueError, "missing required license/notice files"):
                make_sbom(artifact, require_notices=True)

    def test_artifact_notice_bytes_match_reference(self):
        names = ("LICENSE", "LICENCE", "THIRD_PARTY_NOTICES.md")
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            for name in names:
                (root / name).write_bytes(("reference " + name).encode())
            artifact = root / "fixture.zip"
            for changed in (None, "LICENCE", "THIRD_PARTY_NOTICES.md"):
                with zipfile.ZipFile(artifact, "w") as archive:
                    for name in names:
                        content = b"" if name == changed else (root / name).read_bytes()
                        archive.writestr("licenses/" + name, content)
                if changed is None:
                    self.assertEqual(len(make_sbom(artifact, notice_root=root)["files"]), 3)
                else:
                    with self.assertRaisesRegex(ValueError, "notice differs from reference: " + changed):
                        make_sbom(artifact, notice_root=root)
            with zipfile.ZipFile(artifact, "a") as archive:
                archive.writestr("other/LICENSE", b"duplicate")
            with self.assertRaisesRegex(ValueError, "exactly one regular notice: LICENSE"):
                make_sbom(artifact, notice_root=root)

    def test_artifact_sbom_reads_debian_package_files(self):
        with tempfile.TemporaryDirectory() as directory:
            artifact = Path(directory) / "fixture.deb"
            payload = io.BytesIO()
            with tarfile.open(fileobj=payload, mode="w") as archive:
                for name, content in (
                    ("usr/share/doc/fixture/LICENSE", b"license"),
                    ("usr/share/doc/fixture/LICENCE", b"historical license"),
                    ("usr/share/doc/fixture/THIRD_PARTY_NOTICES.md", b"notices"),
                    ("usr/lib/libfixture.so", b"binary"),
                ):
                    info = tarfile.TarInfo(name)
                    info.size = len(content)
                    archive.addfile(info, io.BytesIO(content))
            data_tar = payload.getvalue()
            member_header = (
                f"data.tar/".ljust(16) + "0".ljust(12) + "0".ljust(6) + "0".ljust(6)
                + "100644".ljust(8) + str(len(data_tar)).ljust(10) + "`\n"
            ).encode("ascii")
            artifact.write_bytes(b"!<arch>\n" + member_header + data_tar + (b"\n" if len(data_tar) & 1 else b""))
            document = make_sbom(artifact, require_notices=True)
            self.assertEqual(len(document["files"]), 4)
            self.assertTrue(any(f["fileName"].endswith("libfixture.so") for f in document["files"]))


if __name__ == "__main__":
    unittest.main()
