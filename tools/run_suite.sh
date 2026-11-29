#!/bin/bash
#
# SPDX-FileCopyrightText: Copyright (c) 2019-2026 NVIDIA CORPORATION & AFFILIATES. All rights reserved.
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

set -eo pipefail
readonly PROJECT_DIR=$( cd "$(dirname "$0")/.." && pwd )
readonly CPUS=$( nproc 2>/dev/null || sysctl -n hw.ncpu )
readonly TARGET=${TARGET:-tlc}
if [ "${TARGET}" = "manyan" ]; then
    readonly DEFAULT_REPORT_DIR=${PROJECT_DIR}/mount/tqr-manyan
    python tools/download_manyan.py
else
    readonly DEFAULT_REPORT_DIR=${PROJECT_DIR}/mount/tqr
fi
readonly REPORT_DIR=${REPORT_DIR:-${DEFAULT_REPORT_DIR}}
python -m testgen --target "${TARGET}" -o "${REPORT_DIR}" -s -e --html -x "${PROJECT_DIR}/explanation.yaml" -w "${CPUS}" --report-unused-explanations "$@"
