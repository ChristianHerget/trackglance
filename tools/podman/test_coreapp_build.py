import os
from pathlib import Path
import subprocess
import tempfile
import unittest

from script_test_support import ROOT


def executable(path, body):
    path.write_text("#!/bin/sh\nset -eu\n" + body, encoding="utf-8")
    path.chmod(0o755)


class CoreAppBuildTest(unittest.TestCase):
    def test_gradle_uses_the_workspace_native_tools_even_with_stale_environment_versions(self):
        with tempfile.TemporaryDirectory() as directory:
            workspace = Path(directory)
            tools = workspace / "tools/podman"
            tools.mkdir(parents=True)
            (tools / "versions.env").write_text(
                "ANDROID_NDK_VERSION=99.0.1234\nANDROID_CMAKE_VERSION=9.9.9\n", encoding="utf-8"
            )
            source = workspace / "build/podman/coreapp-src"
            (source / ".git").mkdir(parents=True)
            (source / "androidApp/src").mkdir(parents=True)
            (source / "androidApp/src/google-services-dummy.json").write_text("{}", encoding="utf-8")
            executable(workspace / "git", 'echo "$CORE_APP_COMMIT"\n')
            executable(
                source / "gradlew",
                'echo "$ANDROID_NDK_VERSION $ANDROID_CMAKE_VERSION" > versions.txt\n'
                'printf "%s\\n" "$@" > arguments.txt\n'
                'mkdir -p androidApp/build/outputs/apk/debug\n'
                'echo fixture > androidApp/build/outputs/apk/debug/app-debug.apk\n',
            )
            env = {
                "PATH": f"{workspace}{os.pathsep}{os.defpath}",
                "CORE_APP_COMMIT": "0" * 40,
                "ANDROID_SDK_ROOT": str(workspace / "sdk"),
                "ANDROID_NDK_VERSION": "stale-ndk",
                "ANDROID_CMAKE_VERSION": "stale-cmake",
            }
            subprocess.run(
                ["bash", ROOT / "tools/podman/build-coreapp.sh", workspace], cwd=workspace, env=env, check=True
            )
            self.assertEqual((source / "versions.txt").read_text().strip(), "99.0.1234 9.9.9")
            self.assertIn("-Pandroid.builder.sdkDownload=false", (source / "arguments.txt").read_text().splitlines())
