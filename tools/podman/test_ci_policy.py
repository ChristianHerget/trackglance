import fnmatch
import json
import re
import unittest
from script_test_support import (
    ROOT,
    CODEQL_WORKFLOW,
    action_declarations,
    checked_action_pins,
    checked_codeql_pins,
)
CI_WORKFLOW = ROOT / ".github" / "workflows" / "ci.yml"

DEPENDENCY_REVIEW_WORKFLOW = ROOT / ".github" / "workflows" / "dependency-review.yml"

DEPENDABOT = ROOT / ".github" / "dependabot.yml"

BUILD_CONTAINERFILE = ROOT / "tools" / "podman" / "Containerfile.build"

VERSIONS = ROOT / "tools" / "podman" / "versions.env"


class ContinuousIntegrationWorkflowTest(unittest.TestCase):
    def test_dependency_cache_never_rescans_generated_files_and_cannot_fail_tests(self):
        for path in (CI_WORKFLOW, CODEQL_WORKFLOW):
            source = path.read_text()
            cache = source.split("- uses: actions/cache@", 1)[1].split("\n      - ", 1)[0]
            self.assertNotIn("hashFiles", cache)
            self.assertIn("steps.dependency-key.outputs.value", cache)
            self.assertIn("continue-on-error: true", cache)
            self.assertLess(source.index("id: dependency-key"), source.index("- uses: actions/cache@"))

    def test_validation_runs_synthetic_checks_on_prs_and_main(self):
        ci = CI_WORKFLOW.read_text()
        self.assertIn("  push:\n    branches: [main]", ci)
        self.assertIn("  pull_request:\n    branches: [main]", ci)
        self.assertIn("  workflow_dispatch:", ci)
        self.assertIn("name: Synthetic CI", ci)
        self.assertNotIn("tools/ci-evidence", ci)
        self.assertNotIn("attestations: write", ci)
        self.assertNotIn("Main commit certification", ci)
        self.assertIn("cancel-in-progress: true", ci)

    def test_dependency_review_is_one_pull_request_only_pinned_v5_check(self):
        source = DEPENDENCY_REVIEW_WORKFLOW.read_text(encoding="utf-8")
        permissions = source.split("permissions:\n", 1)[1].split("\njobs:\n", 1)[0]
        job = source.split("  review:\n", 1)[1]

        self.assertIn("  pull_request:\n    branches: [main]", source)
        for unwanted_event in ("push:", "schedule:", "workflow_dispatch:"):
            self.assertNotIn(unwanted_event, source)
        self.assertEqual(permissions.strip(), "contents: read")
        self.assertNotIn("write", permissions)
        self.assertEqual(len(list(action_declarations(source))), 1)
        self.assertEqual(len(checked_action_pins(source, "actions/dependency-review-action")), 1)
        self.assertIn("name: Dependency review", job)
        self.assertIn("fail-on-severity: high", job)
        self.assertIn("fail-on-scopes: runtime, development, unknown", job)

    def test_codeql_actions_share_one_full_sha_and_stable_v4_release(self):
        source = CODEQL_WORKFLOW.read_text(encoding="utf-8")
        checked_codeql_pins(source)
        self.assertIn(
            "language: [c-cpp, javascript-typescript, python, actions]",
            source,
        )
        self.assertIn("languages: java-kotlin", source)
        self.assertIn("build-mode: none", source)
        self.assertIn("build-mode: manual", source)
        self.assertIn("./gradlew --no-daemon --no-build-cache :android:app:assembleDebug", source)
        self.assertEqual(source.count("queries: security-extended"), 2)
        for category in (
            "/language:${{ matrix.language }}",
            "/language:java-kotlin",
        ):
            self.assertIn(f"category: {category}", source)

    def test_codeql_uses_the_stable_actions_default_bundle(self):
        source = CODEQL_WORKFLOW.read_text(encoding="utf-8")
        self.assertNotIn("nightly", source.lower())
        self.assertNotIn("tools:", source)
        self.assertNotIn("codeql-bundle-linux64.tar.gz", source)

    def test_routine_gate_requires_all_synthetic_components_without_real_apps(self):
        source = CI_WORKFLOW.read_text()
        self.assertNotIn("SYNTHETIC_CI_ENABLED", source)
        self.assertNotIn("uses: ./.github/workflows/acceptance.yml", source)
        self.assertIn("needs: [synthetic, documentation]", source)
        self.assertIn('test "$SYNTHETIC_RESULT" = success', source)
        self.assertIn('test "$DOCUMENTATION_RESULT" = success', source)

    def test_obsolete_probe_and_self_hosted_jobs_are_absent(self):
        source = CI_WORKFLOW.read_text(encoding="utf-8")
        for obsolete in (
            "run_acceptance_probe", "emulator-probe", "run_acceptance:",
            "self-hosted", "Protected KVM acceptance",
        ):
            self.assertNotIn(obsolete, source)

    def test_failure_artifact_is_short_lived_and_binary_free_by_construction(self):
        source = CI_WORKFLOW.read_text(encoding="utf-8")
        checked_action_pins(source, "actions/upload-artifact")
        self.assertIn("path: build/check-logs", source)
        self.assertIn("retention-days: 7", source)
        self.assertNotIn("path: build/podman", source)

    def test_dependabot_tracks_github_actions_weekly(self):
        source = DEPENDABOT.read_text(encoding="utf-8")
        self.assertIn("package-ecosystem: github-actions", source)
        self.assertIn("interval: weekly", source)

    def test_dependabot_keeps_major_updates_outside_all_weekly_groups(self):
        source = DEPENDABOT.read_text(encoding="utf-8")
        areas = re.findall(r"  - package-ecosystem:.*?(?=  - package-ecosystem:|\Z)", source, re.S)
        self.assertEqual(len(areas), 4)
        for area in areas:
            with self.subTest(area=area.splitlines()[0]):
                self.assertIn('update-types: ["minor", "patch"]', area)
                self.assertIn("interval: weekly", area)
                self.assertIn("day: monday", area)
                self.assertIn('time: "06:00"', area)
                self.assertIn("timezone: Europe/Berlin", area)
                self.assertNotIn("ignore:", area)

    def test_androidx_updates_cannot_block_the_general_gradle_group(self):
        source = DEPENDABOT.read_text(encoding="utf-8")
        gradle = source.split("  - package-ecosystem: gradle\n", 1)[1].split(
            "  - package-ecosystem:", 1
        )[0]
        groups = re.findall(r"^      (\S+):\n((?:^        .*\n)+)", gradle, re.M)

        def matching_group(dependency):
            for name, rules in groups:
                patterns = json.loads(re.search(r"^        patterns: (.+)$", rules, re.M)[1])
                excluded = re.search(r"^        exclude-patterns: (.+)$", rules, re.M)
                exclusions = json.loads(excluded[1]) if excluded else []
                if any(fnmatch.fnmatchcase(dependency, pattern) for pattern in patterns) and not any(
                    fnmatch.fnmatchcase(dependency, pattern) for pattern in exclusions
                ):
                    return name
            return None

        self.assertEqual({name for name, _ in groups}, {"androidx", "gradle"})
        for name, rules in groups:
            with self.subTest(group=name):
                kinds = json.loads(re.search(r"^        update-types: (.+)$", rules, re.M)[1])
                self.assertEqual(set(kinds), {"minor", "patch"})
        for dependency in (
            "androidx.compose:compose-bom",
            "androidx.core:core-ktx",
            "androidx.lifecycle:lifecycle-runtime-compose",
        ):
            with self.subTest(dependency=dependency):
                self.assertEqual(matching_group(dependency), "androidx")
        for dependency in ("com.android.application", "org.cyclonedx.bom", "gradle-wrapper"):
            with self.subTest(dependency=dependency):
                self.assertEqual(matching_group(dependency), "gradle")
        # The exclusion must also hold independently of YAML group ordering.
        general = dict(groups)["gradle"]
        self.assertIn('exclude-patterns: ["androidx.*"]', general)

    def test_actionlint_is_checksum_pinned_in_the_build_container(self):
        containerfile = BUILD_CONTAINERFILE.read_text(encoding="utf-8")
        versions = VERSIONS.read_text(encoding="utf-8")
        self.assertIn("actionlint_${ACTIONLINT_VERSION}_linux_amd64.tar.gz", containerfile)
        self.assertIn("ACTIONLINT_VERSION=1.7.12", versions)
        self.assertIn(
            "ACTIONLINT_X86_64_SHA256="
            "8aca8db96f1b94770f1b0d72b6dddcb1ebb8123cb3712530b08cc387b349a3d8",
            versions,
        )

    def test_node_is_checksum_pinned_in_the_build_container(self):
        containerfile = BUILD_CONTAINERFILE.read_text(encoding="utf-8")
        versions = VERSIONS.read_text(encoding="utf-8")
        self.assertIn("node-v${NODE_VERSION}-linux-x64.tar.xz", containerfile)
        self.assertIn("NODE_VERSION=22.23.2", versions)
        self.assertIn(
            "NODE_X86_64_SHA256="
            "d60acfe00a2932254bb0ad20e01b0d74397a0875595de719654b214f4b03f307",
            versions,
        )

    def test_android_cli_is_verified_before_installing_sdk_packages(self):
        source = BUILD_CONTAINERFILE.read_text(encoding="utf-8")
        versions = VERSIONS.read_text(encoding="utf-8")
        self.assertRegex(versions, r"(?m)^ANDROID_CLI_VERSION=\d+\.\d+\.\d+$")
        self.assertRegex(versions, r"(?m)^ANDROID_CLI_SHA256=[a-f0-9]{64}$")
        download = source.index("android/cli/${ANDROID_CLI_VERSION}/linux_x86_64/android-cli")
        verify = source.index('echo "${ANDROID_CLI_SHA256}  /tmp/android-tools/android" | sha256sum --check --strict')
        install = source.index(
            "install -m 0755 /tmp/android-tools/android /opt/android-sdk/cmdline-tools/latest/bin/android"
        )
        self.assertLess(download, verify)
        self.assertLess(verify, install)
        self.assertLess(install, source.index("android --no-metrics sdk install"))

    def test_platform_tools_use_the_pinned_archive_instead_of_the_latest_sdk_package(self):
        source = BUILD_CONTAINERFILE.read_text(encoding="utf-8")
        versions = VERSIONS.read_text(encoding="utf-8")
        self.assertIn("platform-tools_r${ANDROID_PLATFORM_TOOLS_VERSION}-linux.zip", source)
        self.assertIn(
            'echo "${ANDROID_PLATFORM_TOOLS_SHA256}  /tmp/android-tools/platform-tools.zip"'
            ' | sha256sum --check --strict',
            source,
        )
        self.assertRegex(versions, r"(?m)^ANDROID_PLATFORM_TOOLS_SHA256=[a-f0-9]{64}$")
        install = source.split("android --no-metrics sdk install", 1)[1].split("sdk_revision", 1)[0]
        self.assertNotIn("platform-tools", install)

    def test_full_acceptance_is_weekly_and_manual(self):
        source = (ROOT / ".github/workflows/acceptance.yml").read_text()
        events = source.split("permissions:", 1)[0]
        self.assertIn("workflow_dispatch:", events)
        self.assertNotIn("workflow_call:", events)
        self.assertIn("schedule:", events)
        self.assertNotIn("pull_request:", events)
        self.assertIn("options: [source, published, compare]", events)
        self.assertIn("run_suite Source --fresh", source)
        self.assertIn("run_suite Published --published", source)
        self.assertNotIn("ci-evidence", source)


class AcceptanceComponentsPolicyTest(unittest.TestCase):
    def test_android_seeds_a_cold_acceptance_cache_from_the_matching_synthetic_cache(self):
        source = (ROOT / ".github/workflows/acceptance.yml").read_text()
        android, watch = source.split("  acceptance-watch:\n", 1)
        regular_ci = CI_WORKFLOW.read_text()
        regular_hash = regular_ci.split("DEPENDENCY_KEY: ", 1)[1].splitlines()[0]
        self.assertIn(f"SYNTHETIC_DEPENDENCY_KEY: {regular_hash}", android)
        self.assertIn("synthetic-android=synthetic-%s-android-%s", android)
        fallback = android.split("- name: Restore the synthetic Android cache", 1)[1].split("\n      - ", 1)[0]
        self.assertIn("steps.gradle-cache-key.outputs.value != ''", fallback)
        self.assertIn("steps.gradle-cache.outputs.cache-hit != 'true'", fallback)
        self.assertIn("path: build/dev-container-cache", fallback)
        self.assertIn("key: ${{ steps.gradle-cache-key.outputs.synthetic-android }}", fallback)
        self.assertLess(android.index("Restore Gradle dependencies"), android.index("Seed acceptance Gradle dependencies"))
        self.assertLess(android.index("Seed acceptance Gradle dependencies"), android.index("Run selected acceptance component"))
        self.assertNotIn("synthetic-android-cache", watch)

    def test_watch_jobs_restore_only_the_android_gradle_dependency_cache(self):
        source = (ROOT / ".github/workflows/acceptance.yml").read_text()
        android, watch = source.split("  acceptance-watch:\n", 1)
        watch = watch.split("  acceptance-hosted:\n", 1)[0]
        self.assertIn("inputs.acceptance_provisioning != 'compare'", source)
        self.assertIn("gradle-cache-key: ${{ steps.gradle-cache-key.outputs.value }}", android)
        build = android.index("Run selected acceptance component")
        self.assertLess(android.index("id: gradle-cache-key"), build)
        self.assertLess(build, android.index("actions/cache/save@"))
        self.assertNotIn("actions/cache/save@", watch)
        restore = watch.split("actions/cache/restore@", 1)[1].split("\n      - ", 1)[0]
        self.assertIn("key: ${{ needs.acceptance-android.outputs.gradle-cache-key }}", restore)
        self.assertLess(watch.index("actions/cache/restore@"), watch.index("Prepare source watch session"))
        paths = re.findall(r"(?m)^\s+(\$\{\{ env\.ACCEPTANCE_GRADLE_HOME \}\}/\S+)$", source)
        self.assertEqual(paths, [
            "${{ env.ACCEPTANCE_GRADLE_HOME }}/caches/modules-2",
            "${{ env.ACCEPTANCE_GRADLE_HOME }}/wrapper/dists",
        ] * 3)

    def test_full_acceptance_requires_android_and_both_watch_platforms(self):
        source = (ROOT / ".github/workflows/acceptance.yml").read_text()
        self.assertIn("needs: [acceptance-android]", source)
        self.assertIn("component: [emery, gabbro]", source)
        self.assertIn("fail-fast: false", source)
        self.assertIn("needs: [acceptance-android, acceptance-watch]", source)
        self.assertIn('test "$ANDROID_RESULT" = success', source)
        self.assertIn('test "$WATCH_RESULT" = success', source)
        self.assertIn("if: always()", source)
        for mode in ("source", "published"):
            for number in (1, 2):
                self.assertLess(
                    source.index(f"tools/ci-watch-phase startup {mode} {number}"),
                    source.index(f"tools/ci-watch-phase behavior {mode} {number}"),
                )
