#!/usr/bin/env bash
set -o errexit
set -o pipefail

pip install --only-binary :all: --upgrade pip
pip install --only-binary :all: -r requirements.txt