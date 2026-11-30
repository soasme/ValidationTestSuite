# SPDX-FileCopyrightText: Copyright (c) 2026 NVIDIA CORPORATION & AFFILIATES. All rights reserved.
# SPDX-License-Identifier: Apache-2.0
#
# Licensed under the Apache License, Version 2.0 (the "License");
# you may not use this file except in compliance with the License.
# You may obtain a copy of the License at
#
# http://www.apache.org/licenses/LICENSE-2.0
#
# Unless required by applicable law or agreed to in writing, software
# distributed under the License is distributed on an "AS IS" BASIS,
# WITHOUT WARRANTIES OR CONDITIONS OF ANY KIND, either express or implied.
# See the License for the specific language governing permissions and
# limitations under the License.

import asyncio
import importlib.util
import io
import json
import os
import tarfile
import tempfile
import unittest
import zipfile

from testgen import runner
from testgen import html_report


def _load_tool_module(name, filename):
    path = os.path.abspath(os.path.join(os.path.dirname(__file__), "..", "tools", filename))
    spec = importlib.util.spec_from_file_location(name, path)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


download_manyan = _load_tool_module("download_manyan", "download_manyan.py")
sarif_tool = _load_tool_module("execution_report_to_sarif", "execution_report_to_sarif.py")


class DownloadManyanTests(unittest.TestCase):
    def test_pinned_version_and_commit(self):
        self.assertEqual(download_manyan.MANYAN_VERSION, "0.20.2")
        self.assertEqual(
            download_manyan.MANYAN_COMMIT,
            "9de1b2d5d0329c9d7f21c83731493bd360c6cf81",
        )
        self.assertEqual(
            download_manyan.MANYAN_SOURCE_SHA256,
            "64e5a56ec81c23988ec8c2233f0b0c4fcf6a649396eb008f2512b7ad61d3a00a",
        )
        self.assertEqual(
            download_manyan.source_archive_url(),
            "https://github.com/soasme/manyan/archive/9de1b2d5d0329c9d7f21c83731493bd360c6cf81.tar.gz",
        )
        self.assertEqual(
            download_manyan.release_asset_url("manyan-0.20.2-linux-x86_64.tar.gz"),
            "https://github.com/soasme/manyan/releases/download/v0.20.2/manyan-0.20.2-linux-x86_64.tar.gz",
        )

    def test_detect_platform(self):
        self.assertEqual(download_manyan.detect_platform("Linux", "x86_64"), "linux-x86_64")
        self.assertEqual(download_manyan.detect_platform("Linux", "aarch64"), "linux-arm64")
        self.assertEqual(download_manyan.detect_platform("Darwin", "arm64"), "macos-arm64")
        self.assertEqual(download_manyan.detect_platform("Darwin", "x86_64"), "macos-x86_64")
        self.assertEqual(download_manyan.detect_platform("Windows", "AMD64"), "windows-x86_64")
        with self.assertRaises(RuntimeError):
            download_manyan.detect_platform("FreeBSD", "x86_64")
        with self.assertRaises(RuntimeError):
            download_manyan.detect_platform("Linux", "riscv64")

    def test_extract_tar_gz_and_zip(self):
        with tempfile.TemporaryDirectory() as tmp:
            tgz_path = os.path.join(tmp, "manyan.tar.gz")
            with tarfile.open(tgz_path, "w:gz") as tar:
                data = b"#!/bin/sh\necho manyan version 0.20.2\n"
                info = tarfile.TarInfo("manyan-0.20.2-linux-x86_64/manyan")
                info.size = len(data)
                tar.addfile(info, io.BytesIO(data))

            out_dir = os.path.join(tmp, "out_tgz")
            download_manyan._extract_archive(tgz_path, out_dir)
            extracted = os.path.join(out_dir, "manyan")
            self.assertTrue(os.path.isfile(extracted))
            self.assertTrue(os.access(extracted, os.X_OK))

            zip_path = os.path.join(tmp, "manyan.zip")
            with zipfile.ZipFile(zip_path, "w") as zf:
                zf.writestr("manyan-0.20.2-windows-x86_64/manyan.exe", b"MZ")
                zf.writestr("manyan-0.20.2-windows-x86_64/cygwin1.dll", b"DLL")

            out_zip = os.path.join(tmp, "out_zip")
            download_manyan._extract_archive(zip_path, out_zip)
            self.assertTrue(os.path.isfile(os.path.join(out_zip, "manyan.exe")))
            self.assertTrue(os.path.isfile(os.path.join(out_zip, "cygwin1.dll")))


class ManyanRunnerTests(unittest.TestCase):
    def test_classify_tlc_compatible_result(self):
        self.assertEqual(runner.classify_tlc_compatible_result(0, b""), runner.RESULT_SUCCESS)
        self.assertEqual(runner.classify_tlc_compatible_result(10, b""), runner.RESULT_ASSUMPTION)
        self.assertEqual(runner.classify_tlc_compatible_result(11, b""), runner.RESULT_DEADLOCK)
        self.assertEqual(runner.classify_tlc_compatible_result(12, b""), runner.RESULT_VIOLATION)
        self.assertEqual(runner.classify_tlc_compatible_result(13, b""), runner.RESULT_VIOLATION)
        self.assertEqual(runner.classify_tlc_compatible_result(14, b""), runner.RESULT_ASSERT)
        self.assertEqual(
            runner.classify_tlc_compatible_result(
                75, b"The first argument of Assert evaluated to FALSE"
            ),
            runner.RESULT_ASSERT,
        )
        self.assertEqual(
            runner.classify_tlc_compatible_result(
                75, b'Attempted to check equality of string "assert crash"'
            ),
            runner.RESULT_ASSERT,
        )
        self.assertEqual(runner.classify_tlc_compatible_result(75, b"eval error"), runner.RESULT_CRASH)
        self.assertEqual(runner.classify_tlc_compatible_result(150, b"parse error"), runner.RESULT_CRASH)

    def test_manyan_args_construction(self):
        old_bin = runner.manyan_bin
        old_tmp = runner.tmp_dir
        try:
            runner.manyan_bin = "/usr/local/bin/manyan"
            runner.tmp_dir = tempfile.TemporaryDirectory()
            desc = {
                "id": "abc123",
                "main_module": "TLC_M0",
                "search_paths": ["sub1", "sub2"],
                "cmd_options": ["-workers", "2"],
                "cfg": {"file": "TLC_M0.cfg"},
            }
            args = runner.manyan_args("/tmp/spec", desc)
            self.assertEqual(args[0], "/usr/local/bin/manyan")
            expected_lib = os.pathsep.join(["/tmp/spec/sub1", "/tmp/spec/sub2"])
            self.assertIn(f"-DTLA-Library={expected_lib}", args)
            self.assertIn("-fp", args)
            self.assertIn("-lncheck", args)
            self.assertIn("-messagesAsErrors", args)
            self.assertIn(",".join(map(str, runner.TLC_WARNINGS_AS_ERRORS)), args)
            self.assertIn("-metadir", args)
            self.assertIn("-workers", args)
            self.assertIn("2", args)
            self.assertIn("-config", args)
            self.assertEqual(args[-2], "/tmp/spec/TLC_M0.cfg")
            self.assertEqual(args[-1], "/tmp/spec/TLC_M0.tla")
        finally:
            if runner.tmp_dir is not None:
                runner.tmp_dir.cleanup()
            runner.manyan_bin = old_bin
            runner.tmp_dir = old_tmp

    def test_run_wrapper_isolates_cache_between_targets(self):
        with tempfile.TemporaryDirectory() as tmp:
            calls = []

            async def fake_tlc():
                calls.append("tlc")
                return ("tlc cmd", runner.RESULT_SUCCESS, 0, b"ok")

            async def fake_manyan():
                calls.append("manyan")
                return ("manyan cmd", runner.RESULT_VIOLATION, 12, b"violated")

            async def run_all():
                s1 = await runner.run_wrapper(tmp, "model1", False, fake_tlc, runner_name="tlc")
                s2 = await runner.run_wrapper(tmp, "model1", False, fake_tlc, runner_name="tlc")
                s3 = await runner.run_wrapper(tmp, "model1", False, fake_manyan, runner_name="manyan")
                s4 = await runner.run_wrapper(tmp, "model1", False, fake_manyan, runner_name="manyan")
                return (s1, s2, s3, s4)

            results = asyncio.run(run_all())
            self.assertEqual(
                results,
                (
                    runner.RESULT_SUCCESS,
                    runner.RESULT_SUCCESS,
                    runner.RESULT_VIOLATION,
                    runner.RESULT_VIOLATION,
                ),
            )
            self.assertEqual(calls, ["tlc", "manyan"])


class SarifAndReportTests(unittest.TestCase):
    def test_sarif_reports_manyan_target(self):
        exec_report = {
            "tc1": {
                "desc": {
                    "case_feature": "ExtendsInDifferentFolder",
                    "plug_feature": "BoolTrue",
                    "check_deadlock": True,
                    "tlc": {"file": "TLC_M0.tla"},
                },
                "target": "manyan",
                "tlc_status": "crash",
                "ref_status": "success",
                "verdict": "Failed",
                "explained": False,
            }
        }
        sarif = sarif_tool.build_sarif(exec_report)
        results = sarif["runs"][0]["results"]
        self.assertEqual(len(results), 1)
        self.assertIn("manyan=crash, ref=success", results[0]["message"]["text"])
        self.assertEqual(results[0]["properties"]["target"], "manyan")

    def test_detect_report_target(self):
        self.assertEqual(html_report.detect_report_target({}), "tlc")
        self.assertEqual(
            html_report.detect_report_target({"a": {"target": "manyan"}}),
            "manyan",
        )


if __name__ == "__main__":
    unittest.main()
