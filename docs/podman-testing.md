# Containerized acceptance environment

For focused test selection and completion checks, see [Focused testing](testing.md).

The Docker and rootless Podman workflows run Android tests on Android 14 (API 34) using x86_64
Linux hosts with KVM. The bridge supports Android 7.0 (API 24) and newer. It compiles against
SDK 37.1 and targets API 36. The build image also includes SDK 37.2 for compatibility testing.

Three public, immutable CI images contain only the reproducible Android/Pebble toolchains, the API
34 emulator, and the Pebble App APK built from its pinned public source. Locally, the Locus APK
remains in a host directory. Hosted CI downloads the pinned public fixture into `$RUNNER_TEMP` for
that job only. In both cases it is mounted read-only only for validation and bootstrap; it is never
copied into an image, repository, test artifact, or persistent cache. Android's installed Locus
state lives only in the golden data volume and its short-lived clones, which cleanup deletes after
each run.

## Host requirements

`./tools/podman-test doctor acceptance` requires all of the following. In contrast, `doctor static`
checks only for Docker or rootless Podman. All JDK, Android, Node/npm, Python, C, and Pebble tools
remain in the development image; the static path never falls back to host-installed toolchains:

- x86_64 Linux and either Docker 24 or newer, or rootless Podman 4.4 or newer using `crun`;
- read/write access to `/dev/kvm`; Podman retains supplementary groups and hosted CI grants an ACL
  only to the current ephemeral runner account;
- at least four logical CPUs, 8 GiB RAM, and 35 GiB free disk;
- the pinned Locus Map fixture, which supports API 34 and x86_64.

On an enforcing SELinux host, these checks can pass even if policy later prevents the Android
Emulator's render thread from creating executable heap mappings. If the accelerated emulator exits
with status 139, follow
[Android Emulator exits 139 on an SELinux host](#android-emulator-exits-139-on-an-selinux-host)
before changing kernels or disabling KVM.

Podman uses a dedicated test pod. Docker attaches the Android container to a dedicated network and
runs the build, CoreApp/Pebble, and relay containers in its network namespace. ADB, emulator
console, emulator gRPC, Pebble QEMU, and the relay control socket remain inside that group.
Interactive bootstrap publishes only the browser dashboard as `127.0.0.1:5173`; headless bootstrap
and all test runs publish no ports.

## Pinned inputs

`tools/podman/versions.env` is the machine-readable source of these pins:

| Input | Pin |
| --- | --- |
| Build image | `debian:12-slim@sha256:8fc23199a66929a35c183c2592c022cd5a99f07fd512fc0e1b9cee4b7329fe2c` |
| Android command-line tools | 24.0 (build `17093898`), SHA-256 `c71a5ad028f8cd0ed744b0876beb0007f93d082a7ba3e215685bb2b6420da9d3` |
| Android CLI | 1.1.17205650, SHA-256 `b212fd14721f4d8eb384da72901230546bc67277a211eb1f41ef32f964896981` |
| Android SDK packages | Platform Tools 37.0.3, API 32 revision 1, API 36 revision 2, API 37.0 revision 2, API 37.1 revision 1, API 37.2 revision 2 |
| Android Build Tools | 37.0.0 (command line) and 36.0.0 (AGP default) |
| Android native tools | NDK 30.0.16248370 and CMake 4.4.5 |
| Android Platform Tools archive | `platform-tools_r37.0.3-linux.zip`, SHA-256 `214548146cadb2ca3508143d8a1d4be4c59de5bb837253e3ede89ed74cf450d1` |
| Android emulator container scripts | `0654f694b46794fae4b178f1e1a17cb60c5d2d34` |
| Android emulator WebRTC protocol definitions | AEMU `emu-main-dev` commit `863dffe2c8c7d278c918f1fc409f85d3188c691e` |
| API 34 Google APIs x86_64 image | revision 14, `x86_64-34_r14.zip`, SHA-256 `783a40134baf4f3012d4464fbe1571b1612a0dbd2e7a44d14bd8328923443833` |
| Android Emulator | 37.1.11, `emulator-linux_x64-15917651.zip`, SHA-256 `95771e0ae431897b2a4bd2d97fa095f29a8b0624a7b216baf529f9306161c266` |
| Pebble App source | `coredevices/mobileapp` commit `38fd4c6892599d6a02b4b3ca0b3fd518a51d6170` |
| Pebble Tool / SDK | 5.5.1 / 4.44 |
| uv bootstrap | 0.14.0, SHA-256 `5ef099434875a9c9178db4c6d058b829f9b0619aaf9258ee38dec848acc216b9` |
| Public Locus fixture | 4.36.1 (1221), SHA-256 `3e766cbc8775be33e7686c4151a2ea61d45eb456891e2148d925a10d782e6bd3` |

`tools/locus-test-apk.properties` is the fixture source of truth. Besides its user-managed public
Drive URL and SHA-256, it pins size, package, version, x86_64 ABI, minimum/target SDK, and signing-certificate
SHA-256. `tools/download-locus-apk` handles Google's unattended confirmation form, writes
atomically, and retries temporary HTTP or connection failures up to three times before failing.
It immediately rejects other HTTP errors, HTML, non-APK bytes, and checksum mismatches. Bootstrap
then validates the Android metadata and signature inside the pinned build image.

The build replaces the command-line tools' automatic downloader with the pinned
[Android CLI](https://developer.android.com/tools/agents/android-cli). It runs
`android --no-metrics sdk install` to install the selected SDK packages.
The build verifies every installed package revision and fails closed if a rolling SDK package has
changed rather than silently producing a different image.
The emulator image is generated with Google's pinned
[Android emulator container scripts](https://github.com/google/android-emulator-container-scripts).
The pinned WebRTC gateway generates both its Python protocol stubs and the browser's
`emulator_controller_pb.js` module from a pinned AEMU source commit; neither a moving branch nor
host-provided generated files are used. Its Vite proxy targets the gateway explicitly at
`127.0.0.1`, avoiding ambiguous container-local `localhost` resolution. A small checked-in
compatibility patch converts the generator's parsed `--dest` string back to a `Path`;
`git apply --check` makes upstream drift against the pinned generator commit fail loudly.
It uses the Google APIs image, not the Play Store image: Google Play Services are available, while
Locus Map is installed from the validated fixture input directory. Emulator metrics are disabled.

The Pebble App build copies its committed dummy Firebase configuration and applies the reviewed
`tools/podman/coreapp-x86_64.patch`. That patch adds the app's x86_64 ABI and makes the Cactus native
capability probe return unsupported on non-ARM CPUs, keeping local Cactus features disabled on the
emulator. The build helper passes the pinned NDK and CMake versions to Gradle and disables
automatic SDK downloads. Rebuild the development image when either pin changes.

## Build and provision

Run these commands from the repository root:

```sh
./tools/podman-test doctor acceptance
./tools/podman-test build
./tools/podman-test bootstrap --locus-apks /absolute/private/path
```

`build` creates the build/test, emulator-generator, API 34 emulator, and Google WebRTC images. The
Google generator uses the selected engine's Docker-compatible socket; Podman's temporary
user-scoped service is removed immediately afterward. It also builds the x86_64 Pebble App,
bridge APK, and PBW. Build-time network access is expected. Named Gradle, npm, and download caches
are reused on later invocations.

Interactive bootstrap and the manual dashboard share the Node.js version from
`tools/podman/versions.env` and the npm lockfile in `tools/podman/manual-dashboard/`.
Run `./tools/podman-test dev npm audit --prefix tools/podman/manual-dashboard` to check the
locked packages. When updating `google-protobuf`, also update the matching `protoc-gen-js`
version and archive SHA-256 in `tools/podman/Containerfile.web`. Run
`./tools/podman-test build` to rebuild both browser views before using the lab.

`build-acceptance` omits the WebRTC image and interactive-only setup. With
`ACCEPTANCE_BOOTSTRAP_AUTOMATED=1`, bootstrap grants only the required test permissions, completes
Locus's first-run setup, verifies its default recording profiles, and leaves CoreApp onboarding to
the first connected QEMU run. It builds the required APKs and PBW without repeating the static JVM,
JavaScript, or protocol checks, which run in their own CI job. Interactive local bootstrap remains
the default.

Normal builds pull only missing digest-pinned base images. Use `./tools/podman-test build --refresh`
when intentionally refreshing those references; routine builds never imply `--pull=always`.

Before installation, bootstrap verifies that the APK directory is absolute, has exactly one Locus
Map base APK, contains one consistent package/version and unique splits, declares a minimum no
higher than API 34, and includes x86_64 when native code is present. `adb install-multiple` performs
the final platform split-completeness check. Locus documents its builds for older Android versions
in [Devices with older Android](https://docs.locusmap.app/doku.php/manual:faq:devices_older_android)
and publishes the APKs in its linked
[Google Drive folder](https://drive.google.com/drive/folders/1U8U1D-NGQ9CAnqXAkleEXi46wH2T7tMR).
The pinned fixture is the user-managed [Drive copy](https://drive.google.com/file/d/1Y8vGG30LdI42sEIsWCETpeoBTEcuOdF_/view)
of Locus Map 4.36.1 (build 1221), recorded in `tools/locus-test-apk.properties`.
Download the pinned API-34-compatible regular Google Play Locus Map 4 variant into a directory
outside the repository because this image provides Google Play services. Reserve `GooglePlayAfa`
for tests that intentionally need all-files access; the Amazon variant targets devices without
Google Play services and is not the acceptance input here. Open `http://127.0.0.1:5173/`, complete
Pebble App and Locus Map onboarding, configure at least one recording profile, leave recording
stopped, and return to the terminal. Bootstrap then records non-secret provenance in the golden
volume.

If an emulator, Pebble App, or Locus input changes, run `clean`, rebuild, and bootstrap again. The
test commands reject a missing or stale golden volume rather than silently mixing inputs. Runtime
commands require the same directory so its current fingerprint can be compared with the bootstrap
provenance; the APK remains read-only and is not mounted into the test pod.

## Interactive emulator lab

After `build` and `bootstrap` have produced current TrackGlance artifacts, interactive WebRTC
support, and a provenance-matching golden state, start one disposable platform at a time:

```sh
./tools/podman-test manual --platform emery \
  --locus-apks /absolute/private/path
./tools/podman-test manual --platform gabbro \
  --locus-apks /absolute/private/path
```

Open `http://127.0.0.1:5173/`. This is the only published port and it is bound to host loopback.
The dashboard combines live frames from the Android emulator's gRPC service with a Pebble `screendump` canvas,
readiness indicators, relay-backed sensor inputs, and Back, Up, Select, and Down buttons. The
keyboard equivalents are Q, W, S, and X respectively; left, up, right, and down arrows provide
the same mapping. Keyboard shortcuts are suspended while an input or selector has focus.

Heart-rate values accept 0–255 plus the relay's quality values; steps are absolute values from 0
through 2147483647. Capture names use up to 64 ASCII letters, digits, dots, underscores, or
hyphens. Android and Pebble controls save separate PNG files in the printed
`build/podman/<run>-manual/` directory and immediately offer each file as a browser download.
Existing names are not overwritten, and captures never update tracked documentation images.

The command installs the current Bridge APK, starts Locus Map and the Pebble App, connects the
selected fresh QEMU state, sideloads the current PBW, and returns Locus to the foreground with
recording stopped. Press Ctrl-C to retain captures and bounded diagnostics while removing the
session's Android clone, watch/runtime volumes, containers, and pod. The golden volume is mounted
read-only only while cloning and its marker is checked again during cleanup. A failed startup uses
the same cleanup path.

If the command reports missing artifacts or an old WebRTC image, rerun `build`. If it reports a
missing or incompatible golden state, run `clean`, then `build` and `bootstrap` with the same Locus
directory. Only one lab can own `127.0.0.1:5173` at a time; interrupt an earlier session before
starting another. Published acceptance images deliberately omit interactive WebRTC support and are
not a manual-lab provisioning path.

## GitHub-hosted acceptance

PR and main CI run synthetic checks on `ubuntu-24.04` with Docker. Android instrumentation uses
a clean emulator and in-process Locus/transport fakes; neither Locus Map nor the Pebble App is
installed. The watch checks build both targets and run standalone launch/settings smoke tests
through the SDK protocol client and a Node phone peer. Documentation, dependency review, packaging, and CodeQL remain
required.

```sh
DEV_CONTAINER_ENGINE=podman ./tools/podman-test synthetic helpers
DEV_CONTAINER_ENGINE=podman ./tools/podman-test synthetic watch
DEV_CONTAINER_ENGINE=podman ./tools/podman-test synthetic android
```

Hosted jobs set `CI_PUBLISHED_TOOLS=true` to verify and pull the digest-pinned Kotlin/CI toolchain
rather than rebuild SDKs. Local synthetic checks default to the existing development image.
After a Pebble SDK update, run `./tools/podman-test build-static` before local tests.
QEMU uses the SDK activated in the image that built the PBW. This keeps the emulator and the
compiler together while hosted jobs still use the previous verified image.

SDK 4.44 defaults to [manifest version 2](https://developer.repebble.com/sdk/changelogs/4.44/).
TrackGlance specifies version 1 to preserve existing health and companion app permissions.
The Pebble compatibility level (`sdkVersion`) stays at 3.

The protected publisher builds the Kotlin/CI toolchain without the full Android NDK/CMake used
for compiling the Pebble App fixture. It retains the pinned C analyzer, formatter, and headers.
Synthetic Android builds cache compilation outputs, but execute JVM and instrumentation tests
on every run. CodeQL disables compilation caching so its tracer observes the build.

Before provisioning the synthetic emulator, the Android job checks debug, instrumentation, and
release AAR metadata in the selected build image. An incompatible dependency stops the job at
`android-dependency-compatibility`, retaining AGP's SDK requirement diagnostics. This adds one
Gradle invocation to passing runs; its duration is recorded separately in the check report.
The full build and runtime tests still run after this check.

Documentation installs its pinned Python requirements with the container's pinned `uv` into
`build/docs-venv`. The requirements stamp is written only after installation succeeds. Matching
healthy environments reuse their dependencies; missing Sphinx modules trigger installation again.

Dependabot groups AndroidX updates separately from other Gradle dependencies. A library can raise
its required compile SDK in a minor or patch update, so version grouping alone cannot establish
compatibility. When a new SDK is required, first add its pinned platform revision to the source
build image while retaining the application's current compile SDK. Merge that prerequisite,
publish through `Publish CI images`, and verify the replacement image set. Then update the
application's explicit major/minor compile SDK, the immutable image pins, and the Kotlin CodeQL
workflow's matching image digest together. Compare source and published acceptance on that
candidate before merging the adoption change. Compile SDK upgrades do not require changing
`minSdk`, `targetSdk`, or the emulator API.

The `Full acceptance` workflow runs weekly on main and can be dispatched manually, including before
tagging. It retains published/source/compare provisioning, downloads the pinned Locus fixture only
into `$RUNNER_TEMP`, creates fresh golden state, and runs Android plus Emery/Gabbro acceptance.
It validates the real Locus API and Pebble App WebView integration that synthetic checks cannot prove.

For `source` and `published` runs, the Android job saves Gradle's downloaded dependencies and
wrapper distributions for Emery and Gabbro to restore. The cache key includes the provisioning
mode, Gradle inputs, and toolchain pins. On a miss, the Android job tries the matching synthetic
Android CI cache and copies only Gradle dependencies and wrapper distributions. Gradle can
download any missing dependencies. The `compare` mode uses fresh Gradle caches for both
provisioning paths.

A release requires successful synthetic main CI and full acceptance for its exact commit. A manual
or weekly acceptance result for that commit can qualify it; otherwise the release workflow dispatches
acceptance on main before entering signing. Failed, cancelled, partial, skipped, or superseded
qualification cannot authorize a release. There are no signed CI records, runner fingerprints,
or PR-to-main reuse artifacts. Image and release artifact attestations remain required.

Branch protection requires `Synthetic CI`, `Committed documentation`, and `Dependency review`,
with the existing CodeQL rule rejecting high-severity security findings. Full real-app acceptance
qualifies releases separately from routine PR checks.

The performance target is five minutes from the first required job starting to all required checks
finishing. Report queue time separately. Compare fresh hosted runners with restored dependency
caches and with cache misses, including image verification/pull, build, and test time. Retain
coverage and report any overrun instead of treating a deadline as permission to skip checks.

The workflow prints `df -h`, `docker system df`, and relevant directory sizes after each major
stage. On failure it uploads a seven-day diagnostic bundle containing only bounded logs, JUnit/XML
results, UI dumps, and screenshots. APKs, PBWs, Locus fixtures, emulator state, caches, and signing
material are excluded. Its final step removes all `trackglance-` containers, volumes, networks,
images, generated build output, and the downloaded fixture even when an earlier stage fails.

Both local and hosted execution use `acceptance-suite`. The default local mode reuses current pinned
images, caches, and the validated golden state, then runs Android, Emery, and Gabbro once:

```sh
./tools/podman-test acceptance-suite \
  --locus-apks /home/christian/.local/share/trackglance-acceptance/locus-apks
```

Use `--published --cleanup` to reproduce hosted provisioning with the signed, digest-pinned
images. Reserve `--fresh --cleanup` for source-provisioning changes and source-versus-published
comparisons: it removes generated acceptance state, rebuilds and bootstraps from scratch, and
cleans up again. Either path may need network access unless every pinned input is cached. `--watch-passes 2`
adds a second Emery/Gabbro pass for a release-candidate soak or flake investigation; it is not an
automatic retry, and a failure in either pass fails the suite immediately.

`--component all|android|emery|gabbro` selects the stages to run; `all` is the default.
Android runs once, while `--watch-passes 1|2` applies only to selected watches (it has no effect
with `--component android`). `--fresh` and `--published` are mutually exclusive. Each selected
component uses the same fixture validation, provisioning, diagnostics, and cleanup rules.

### Focused startup validation

Use `startup` when diagnosing provisioning, permissions, connectivity, onboarding, or settings
loading. It installs the current bridge and watch application and verifies the settings WebView
on Emery and Gabbro, then exits with recording stopped. It omits recording, metrics, commands,
and supervision scenarios and does not provide full acceptance certification.

```sh
./tools/podman-test startup --component emery --locus-apks /absolute/private/path
GH_TOKEN="$(gh auth token)" ./tools/podman-test startup --published \
  --locus-apks /absolute/private/path
```

The default component is `all`; `--component gabbro` selects the other watch. `--fresh` rebuilds
and provisions source images, while `--published` verifies the pinned images and provisions fresh
golden state. Without either flag, startup reuses validated golden state and available source or
published images. Add `--cleanup` to remove generated provisioning state after diagnosis.
Record the revision, image and fixture fingerprints, lifecycle, and result when comparing runs.

Hosted watch jobs expose preparation, startup, and behavior as separate steps. A local JSON
session under `build/acceptance-sessions/` identifies the checkout, images, fixture, owned containers,
and completed passes. Startup retains the emulator for behavior; behavior verifies the same
session, checks for Android restarts, and removes its runtime. Cancellation and failures retain
bounded diagnostics and use the always-run cleanup step. Session files and emulator state are
never uploaded. Both phases must pass before watch evidence can be finalized.
The emulator image's older ADB server uses port 5038, separately from the SDK runner and Gradle
on port 5037. This prevents a shared-port startup/version race while retaining test-engine compatibility.
Settings recovery declines the Pebble App's optional call-log, calendar, contacts, and phone-state
requests. It verifies the exact prompt again before tapping and leaves unrelated dialogs unanswered.
It scrolls through the watchface, app, and language onboarding sections to reach Finished.
Each settings tap makes one fresh UI read under the navigation attempt's 180-second deadline,
with separate bounds on the dump, pull, and input commands. A disappearing control returns to
navigation recovery. Checkpoints record capture duration, remaining time, and whether the target
was missing, capture or input failed, or the deadline expired.

For deliberate phase-by-phase diagnosis, choose a new absolute session filename:

```sh
./tools/podman-test acceptance-session prepare --component emery --published \
  --session "$PWD/build/acceptance-sessions/emery-diagnosis.json" \
  --locus-apks /absolute/private/path
./tools/podman-test acceptance-session startup \
  --session "$PWD/build/acceptance-sessions/emery-diagnosis.json"
./tools/podman-test acceptance-session behavior \
  --session "$PWD/build/acceptance-sessions/emery-diagnosis.json"
./tools/podman-test acceptance-session cleanup \
  --session "$PWD/build/acceptance-sessions/emery-diagnosis.json"
```

Published preparation requires `GH_TOKEN` for attestation verification. Always call session cleanup
when stopping after startup; it removes the disposable runtime while retaining golden provisioning
for further local diagnosis. `clean` removes the remaining provisioning state. Preparation accepts
`--watch-passes 2`; run startup then behavior with `--pass 2` after pass 1 has completed.
Each hosted provisioning mode retains its existing total 110-minute budget across all phases.

Hosted CI runs Android instrumentation first, then Emery and Gabbro in parallel jobs with
`fail-fast: false`. The final `Hosted full-stack acceptance` check requires all three components
to succeed. Each failed component uploads a distinct diagnostics artifact for seven days;
successful components report provisioning mode, elapsed time, and passed checkpoints in the job
summary. No component receives an automatic clean retry.

Within a watch attempt, settings navigation waits for both relay and Bridge connection health,
reopens the Pebble App Apps deep link after foreground drift, and requires the settings WebView
marker. Missing controls remain recoverable within the bounded navigation loop. Expiry reports
the foreground activity, relay and Bridge status, UI dump, and checkpoint trace. The relay replaces
an obsolete phone/QEMU pair on reconnect and records session IDs and disconnect reasons.

Before watch connection, relay readiness requires the emulator subnet, default gateway, and relay
control socket. API 34 `netd` can report a connected Wi-Fi network while failing to install its
default gateway with `Network is unreachable`. If the subnet is present, the gateway is missing,
and the captured `netd` error names that gateway, provisioning reconnects emulator Wi-Fi once.
This recovery shares the original 45-second deadline and still requires the actual routes and
relay control to become ready. Missing routes without that diagnostic, an unsuccessful reconnect,
or an unavailable relay fail startup. It does not restart Android or retry application tests.

Hosted acceptance was proved on a standard four-CPU `ubuntu-24.04` runner by
[run 32677775620](https://github.com/ChristianHerget/trackglance/actions/runs/32677775620)
at commit `47d9eb36a3ec10d80bffe337686b5e36120f972d`. The 34-minute-41-second job built
all headless inputs, bootstrapped Locus and CoreApp from fresh state, passed all Android/Locus
instrumentation tests, and passed Emery plus Gabbro acceptance twice from separate clean clones.
The first and repeated watch passes took 6 minutes 25 seconds and 6 minutes 22 seconds respectively.

That runner started with 15 GiB RAM and 87 GiB free disk space. The lowest observed free-space
snapshot was 59 GiB. At that point Docker reported 20.65 GB of images and 5.662 GB of named volumes,
and the repository's generated `build/` tree used 3.5 GB. Cleanup left no containers or named
volumes; the remaining 8.315 GB of images and 6.716 GB of build cache belonged to the hosted
runner's preinstalled/shared Docker state. Allow about 35 minutes and 28 GB of incremental disk for
a cold hosted run; the acceptance doctor retains a 35-GiB free-space requirement rather than
tuning to this single observation.

The earlier emulator-only probe and protected self-hosted fallback were retired after repeated
complete GitHub-hosted runs proved the Docker/KVM path. The required pull-request job is now the
authoritative clean acceptance environment.

### Published acceptance image set

The hosted suite can replace its cold source build with two public images: an acceptance runner
and an API 34 emulator. The runner contains the pinned Android/Pebble toolchain and the x86_64
Pebble App APK built from `CORE_APP_COMMIT`. The emulator image contains the pinned Google system
image and emulator runtime. The split matches the runtime isolation used by local acceptance; the
pair is one versioned image set and shares the acceptance invalidation key.

`tools/ci-images.env` is the only accepted image-pin source. Every published reference must use a
full `ghcr.io/...@sha256:...` digest. Before pulling, `tools/verify-ci-image` checks GitHub's signed
SLSA provenance, SPDX SBOM attestation, and the independent keyless Cosign signature. All identities must resolve to
`.github/workflows/publish-ci-images.yml` on `main`. A tag, an unattested digest, a different
repository, or a different workflow fails closed. GitHub Actions installs the pinned Cosign binary;
local verification uses that binary when present or the official Cosign container pinned by digest,
so it does not install another host tool.

The protected `ci-images` environment controls publication. The workflow has repository read,
package write, OIDC, and attestation permissions only. It creates SPDX JSON SBOMs, GitHub
provenance/SBOM attestations, and keyless signatures for the acceptance runner, emulator, and
Kotlin CodeQL images. No credentials are stored in the repository or image.

The publication build context is intentionally narrow. The runner copies only the public Pebble
App APK. The Locus fixture is downloaded and validated in `$RUNNER_TEMP` at acceptance runtime;
the current TrackGlance APK/PBW are built from the checked-out change. Locus, TrackGlance binaries,
signing identities, emulator data, Gradle/npm caches, and diagnostics must never be copied into an
image or registry layer. Publication rejects suspicious image history and unexpected runner
fixture files before pushing new images.

The acceptance key changes when any emulator download/revision, Android or Pebble tool version,
Pebble App commit/patch, emulator generator/entrypoint, or relevant container definition changes.
The Kotlin CodeQL key changes for its Android/Gradle toolchain pins or container definition;
project dependency declarations remain runtime inputs from the checked-out commit. `tools/ci-image-key` is
the executable list of these invalidation rules. Run `tools/ci-image-key acceptance --list-inputs`
or `tools/ci-image-key codeql-kotlin --list-inputs` for one input path per line. Publication triggers
cover those inputs plus explicit publication orchestration and verification files. Application
dependency declarations, npm lockfiles, and the Gradle wrapper do not trigger publication.
A changed key requires a new publication and a reviewed digest-only pin update; existing tags and
manifests are never overwritten.

`tools/publish-ci-images` resolves all three expected tags to immutable digests before building.
Only HTTP 404 with the registry's `MANIFEST_UNKNOWN` error confirms an absent tag; authentication,
network, and other registry failures stop publication. Existing images must pass all three
verification checks against the protected publishing workflow on `main`. Verified images retain
their original signatures and provenance: they are neither pushed nor signed nor attested again.
If every image verifies, publication succeeds without building. Missing acceptance images use
`build-acceptance`; a missing CodeQL image alone uses `build-static`. Only missing images are
published, and the summary lists each image's input key, digest, and whether it was reused or
published. The protected environment and serialized publication remain required.

An incomplete or invalid existing publication stops the workflow with its digest and failed check.
Inspect the original publication and verification logs. Retry when an authentication, network, or
verification service failure was transient. If a signature or required attestation is absent or
invalid, a maintainer must review a replacement through the protected workflow with a new input
key. Do not delete or overwrite the existing tag, or sign or attest its digest to repair it. Keep
the current pins until the replacement passes the source-versus-published comparison below.

After merging publication changes, dispatch `Publish CI images` on `main`, then rerun that
successful run. Both runs must report the same digests; the rerun must reuse all three images with
no build, push, signing, or attestation steps. Do not rerun a historical failure to test new code:
[GitHub reruns retain the original commit and ref](https://docs.github.com/en/actions/how-tos/manage-workflow-runs/re-run-workflows-and-jobs).

For image refreshes, manually dispatch CI with
`acceptance_provisioning=compare`. It runs the source-built and verified published paths against
the same commit, validated Locus fixture, Android instrumentation suite, and Emery/Gabbro pass. The
step summary records total durations. Keep pull requests on the existing published image set until
both paths have identical behavioral results and the replacement demonstrates the intended
setup-time saving. Local verification uses:

The initial hosted comparison used the same four-CPU `ubuntu-24.04` class and test scope. The
[source-built path](https://github.com/ChristianHerget/trackglance/actions/runs/32897640091)
completed provisioning, all Android instrumentation, and Emery/Gabbro acceptance in 1,983 seconds.
The [digest-pinned published path](https://github.com/ChristianHerget/trackglance/actions/runs/32939094054)
completed the same behavior in 1,018 seconds, a 49% reduction. These timings cover provisioning and
acceptance together; registry and runner cache conditions can change the absolute duration.

```sh
GH_TOKEN="$(gh auth token)" ./tools/podman-test acceptance-suite \
  --published --cleanup --locus-apks /absolute/private/path
```

## Automated stages

```sh
./tools/podman-test build-static
./tools/podman-test static
./tools/podman-test documentation
./tools/podman-test release-check
./tools/podman-test android --locus-apks /absolute/private/path
./tools/podman-test acceptance --locus-apks /absolute/private/path
./tools/podman-test acceptance-suite --locus-apks /absolute/private/path
./tools/podman-test all --locus-apks /absolute/private/path
```

`static` runs downloader/validator and relay unit tests, JVM tests, bridge builds, Android-test
compilation, npm tests, stack/protocol checks, Pebble builds and PBW verification. It does not
require KVM, emulator/WebRTC images, Locus APKs, golden state, screenshot generation, or Sphinx.

`android` clones the golden Android data volume, enables the real Locus integration test, and runs
every instrumentation test. Missing Locus Map, an active recording, missing profiles, any skipped
test, or the absence of the Locus integration result fails the stage. This component disables
location before opening Locus: its contract check does not record or need a GPS fix, and the API 34
emulator can deadlock while stopping GNSS NMEA callbacks when the map moves to the background.
Emery and Gabbro also keep GPS off during initial onboarding/settings, then enable real emulator
GPS immediately before starting their recording flows. A system-server identity check rejects any
Android system restart during the watch pass, even if subsequent UI recovery appears to succeed.
Locus readiness declines the specific optional Google location-services prompt if it appears,
then rechecks that the Locus map is foreground; emulator GPS remains controlled by the harness.
If Play services removes that prompt during a module restart, readiness still requires a fresh
foreground check. A missing button alone neither fails setup nor proves Locus is ready.
The Pebble App fixture receives notification permission on API 33 and newer before onboarding.
Settings navigation allows up to three minutes for cold onboarding and WebView startup, returning
as soon as the settings page is verified.
Both the initial step total and subsequent updates allow 80 seconds for the one-minute Health
sampling cadence; they still require the exact expected values.
Their Pebble App fixture receives both Bluetooth connect and scan permissions before onboarding,
so the nearby-device permission dialog cannot interrupt settings navigation. Notification-permission and foreground-service checks still run on the same API 34 device.

`acceptance` (with `e2e` retained as a compatibility alias) places a protocol relay between Pebble
App and PebbleOS QEMU. Its private Unix control socket injects button and heart-rate QEMU frames
without taking ownership of the phone connection. PebbleOS QEMU reports an empty hardware serial
and a legacy board code that current PebbleKit treats as unknown. For only those serial-less QEMU
watch-version responses, the relay supplies a stable synthetic serial and the runner's Emery or
Gabbro hardware identifier. Serial-bearing real-watch responses, including their platform fields,
pass through unchanged. This lets PebbleKit use the emulated watch as a valid, correctly typed watch
without carrying an acceptance-only modification in Pebble App.
The Emery and Gabbro runs open Watch Settings after catalog transfer and verify the alphabetical
activity list, four-slot editor, General screen, stopped/unavailable instructions, page indicators
and wrapping, revised Controls, and the
waypoint submenu where supported. Recording start is performed in Locus UI; acceptance never sends
obsolete command 1. Emery additionally exercises pause/resume, waypoint, heart-rate forwarding,
60-second configuration reconciliation, and stop/save. Gabbro proves that unsupported
watch-originated heart rate is not forwarded. PBWs are sideloaded through Pebble App's existing
`ACTION_VIEW` deep-link handler, with no document picker.

Every Android stage clones the golden state to a new named volume and deletes it during bounded
cleanup, including on test failure. Readiness and state changes use polling deadlines rather than
fixed provisioning sleeps. `all` runs the three stages against the sole API 34 image. On a target
host, run `all` twice to demonstrate repeatable provisioning, disposable Locus recording state,
complete screenshots/HTML, and no skipped tests.

Each stage writes a timestamped directory under `build/podman/`. Depending on the stage it contains
the APK, PBW, Sphinx HTML, Android and Pebble screenshots, UI XML, bridge status, relay transcript,
instrumentation XML, serial output, container logs, and logcat. These directories never include the
Locus APK.

## Failure handling and remaining manual checks

Failures are explicit for missing KVM/resources, unsupported APKs, stale bootstrap provenance,
Android or QEMU readiness timeouts, missing services, QEMU disconnects, state-transition timeouts,
and interrupted cleanup. `./tools/podman-test clean` removes only objects with this workflow's
`trackglance-` names plus `build/podman`.

### Android Emulator exits 139 on an SELinux host

On Fedora or another enforcing SELinux host, `/dev/kvm` can be readable and writable and
`emulator -accel-check` can report KVM usable while the accelerated emulator still exits with
status 139 (`SIGSEGV`) before Android finishes booting. Disabling KVM avoids this particular crash
but makes the x86_64 guest too slow for acceptance. A desktop crash notification or a QEMU entry in
`coredumpctl` confirms the process failure but does not identify the policy denial.

Reproduce the failure once, note its time, and inspect the immediately corresponding SELinux
records on the host:

```sh
getenforce
getsebool selinuxuser_execheap
sudo ausearch -m AVC,USER_AVC -ts recent
sudo journalctl -t setroubleshoot --since "10 minutes ago"
coredumpctl list --since "10 minutes ago"
```

The relevant denial has `comm="RenderThread"`, source and target type `spc_t`, process class, and
denied permission `{ execheap }`, for example:

```text
avc: denied { execheap } for comm="RenderThread" \
  scontext=unconfined_u:unconfined_r:spc_t:s0 \
  tcontext=unconfined_u:unconfined_r:spc_t:s0 tclass=process permissive=0
```

Correlate the AVC timestamp with the failed container. Fedora's problem-reporting applet can surface
old QEMU core dumps after login, so an old notification is not evidence of a concurrent emulator.
Basic device access is also not the cause when `/dev/kvm` is readable and writable in the container
and `-accel-check` succeeds.

The workflow already starts the Android container with `--security-opt label=disable`. That option
disables SELinux label separation for the container, but the process still runs as `spc_t` and
SELinux can deny its `execheap` operation. Rootless `--privileged` does not grant more authority than
the launching account and is not a substitute for reading the AVC.

To confirm the diagnosis, enable the broad SELinux boolean only for one test and do not make the
change persistent. Run the failed workflow command in a subshell whose exit trap restores the
boolean even when the command fails or is interrupted:

```sh
(
  trap 'sudo setsebool selinuxuser_execheap off' EXIT
  sudo setsebool selinuxuser_execheap on
  ./tools/podman-test bootstrap --locus-apks /absolute/private/path
)
```

Always restore the boolean even if the emulator test fails. If the emulator boots without another
AVC or core dump, generate a local module from one exact audit event instead of leaving the broad
boolean enabled. In the `ausearch` output, the audit event ID is the number after the colon in
`msg=audit(...:EVENT_ID)`. Use that ID so unrelated historical denials cannot enter the module:

```sh
policy_dir=$(mktemp -d)
cd "$policy_dir"
sudo ausearch -a EVENT_ID --raw | audit2allow -M android-emulator-qemu
cat android-emulator-qemu.te
```

On Fedora, `audit2allow` is supplied by `policycoreutils-python-utils`. Do not install the generated
module until its type-enforcement source contains only the expected permission, equivalent to:

```selinux
module android-emulator-qemu 1.0;

require {
    type spc_t;
    class process execheap;
}

allow spc_t self:process execheap;
```

Install the reviewed module at an explicit priority, then keep SELinux enforcing and the broad
boolean disabled:

```sh
sudo semodule -X 300 -i android-emulator-qemu.pp
getenforce
getsebool selinuxuser_execheap
sudo semodule -lfull | grep android-emulator-qemu
```

Verify the fix with several fresh accelerated cold boots. Each must reach
`sys.boot_completed=1`; `ausearch` must show no new matching AVC and `coredumpctl` no new QEMU core.
Remove the local module with the same priority if it is no longer needed:

```sh
sudo semodule -X 300 -r android-emulator-qemu
```

This rule is narrow in permission but not exclusive to Android Emulator: `spc_t` is shared by
label-disabled or privileged containers, so it permits `execheap` for every process in that domain.
Do not install it on a host where that scope is unacceptable. A stricter deployment needs a
dedicated SELinux domain for the emulator container rather than a rule selected by process or thread
name.

Bluetooth reconnection, physical battery behavior, microphone dictation, and real GPS remain manual
hardware checks. The container uses synthetic watch heart rate; it does not claim to validate the
physical sensor.

## Revisiting the minimum Android version

When Locus Map changes its minimum, first verify the minimum supported release on a clean emulator.
Then update `minSdk`, the sole emulator API/system-image revision and checksums, this document, the
user-facing Getting Started requirement, Sphinx metadata if part of a release, and parity tests in
one change. Rebuild and bootstrap from scratch, run `all` twice, and retain a physical-device smoke
test. Do not lower the bridge minimum based only on manifest inspection; prove the current Locus Map
runtime and recording API on that Android version.

Android 14 supervision coverage
-------------------------------

The single API 34 acceptance runtime exercises notification permission denial, later revocation,
`specialUse` foreground-service startup, and sticky process recreation. Android instrumentation
grants notification permission only for delivery and service checks; the isolated permission stage
then clears the debug Bridge and tests the real permission dialog. Emery and Gabbro acceptance
include a 40-second interval with the Bridge hidden and the phone screen off, without debug-provider
queries during that interval. The isolated Pebble App receives its location and Bluetooth connection
permissions so its foreground service can run on Android 14. Locus notification mirroring is muted
in that test profile to keep recording notifications from covering watch controls; TrackGlance
outage notifications remain enabled.

After screen-off supervision succeeds, both watch tests restore Locus to the foreground before
Stop/Save. Locus 4.36.1 crashed in its own `StartScreen` during background stop/save in scheduled
run [44107797865](https://github.com/ChristianHerget/trackglance/actions/runs/44107797865).
This fixture workaround preserves screen-off supervision coverage; stop/save is verified with
Locus foregrounded. Both platforms still send the command through the watch and require
`last_command=STOP_SAVE`, `last_command_result=OK`, and `recording_state=STOPPED`.
Foreground restoration, command dispatch, and completion have separate checkpoints. A failure
prints bounded bridge status and Locus Java crash details alongside the retained diagnostics.

During image publication, `tools/ci-images.env` records the API and system-image checksum belonging
to its immutable emulator pin. The source image uses `tools/podman/versions.env`. Bootstrap checks
the actual running API before recording golden-state provenance. This allows the protected gate
to retain its certified image until the replacement has been published and compared.

Acceptance ADB commands have a 30-second default deadline; explicit installation and diagnostic
limits still apply. UI operations share their caller's remaining deadline. Commands that ignore
termination are killed after five seconds. Behavior checkpoints are retained with each watch's
artifacts. Runner containers are registered by immutable ID before attachment so cancellation
cleanup can remove them before deleting their runtime volumes.

Golden-state provisioning keeps GPS disabled to avoid freezing active GNSS requests into emulator
snapshots. Watch recording checks enable GPS explicitly after startup and settings checks.
