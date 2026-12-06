"""Android SDKs under ~/sdk: Google's, and the FOSS rebuild that replaces it.

Google's SDK is one item for the whole tree: its license is accepted once,
via the hash files in licenses/. The FOSS rebuild is what
scripts/foss_android_sdk.sh and scripts/foss_android_ndk.sh assemble from
AOSP, OpenJDK and LLVM sources; data/curated/ lists it as the alternative.
"""

from __future__ import annotations

import shlex
from pathlib import Path
from typing import Final

from foss_audit.model import Item
from foss_audit.scan_misc import unknown

SOURCE: Final = "user-app"
HOME = Path.home()
# android-all + build-tools (Apache-2.0), OpenJDK's java.* (GPL-2.0 WITH
# Classpath-exception-2.0), libc++/compiler-rt/libunwind (LLVM-exception),
# bionic's headers and crt objects (mostly BSD-3-Clause).
FOSS_SDK_LICENSE: Final = (
    "Apache-2.0 AND Apache-2.0 WITH LLVM-exception AND GPL-2.0 WITH Classpath-exception-2.0 AND BSD-3-Clause"
)


def shown(path: Path) -> str:
    """`path` the way a person would type it: ~/..."""
    return f"~/{path.relative_to(HOME)}"


def scan_android_sdk() -> list[Item]:
    """~/sdk/Android/Sdk: Google's SDK License is accepted via licenses/* hash files."""
    sdk = HOME / "sdk/Android/Sdk"
    if not sdk.is_dir():
        return []
    accepted = sorted(p.name for p in (sdk / "licenses").glob("*") if p.is_file())
    remove = f"rm -rf {shlex.quote(str(sdk))}"
    if "android-sdk-license" not in accepted:
        reason = f"{shown(sdk)}; no SDK license accepted"
        return [unknown("android-sdk", SOURCE, reason=reason, removeCommand=remove)]
    reason = f"{shown(sdk)}; Android SDK License accepted ({', '.join(accepted)})"
    return [
        Item(
            name="android-sdk",
            source=SOURCE,
            verdict="nonfree",
            license="LicenseRef-Android-SDK-License",
            reason=reason,
            removeCommand=remove,
        )
    ]


def scan_foss_android_sdk() -> list[Item]:
    """~/sdk/foss-android-sdk, assembled by scripts/foss_android_{sdk,ndk}.sh."""
    sdk = HOME / "sdk/foss-android-sdk"
    if not sdk.is_dir():
        return []
    reason = f"{shown(sdk)}; built from AOSP, OpenJDK and LLVM sources by foss-audit's scripts"
    return [
        Item(
            name="foss-android-sdk",
            source=SOURCE,
            verdict="foss",
            license=FOSS_SDK_LICENSE,
            reason=reason,
            removeCommand=f"rm -rf {shlex.quote(str(sdk))}",
        )
    ]


# AOSP builds: no Google apps or Play services, only AOSP (Apache-2.0) and Linux (GPL-2.0).
FOSS_IMAGE_TAGS: Final = frozenset({"default", "aosp_atd"})
FOSS_IMAGE_LICENSE: Final = "Apache-2.0 AND GPL-2.0-only"
# Tags Google ships with Google Mobile Services or other proprietary Google apps.
GOOGLE_IMAGE_TAGS: Final = frozenset(
    {
        "android-wear",
        "android-tv",
        "android-automotive",
        "android-automotive-playstore",
        "android-desktop",
        "chromeos",
    }
)


def sdk_roots() -> list[Path]:
    """Every SDK root a system-images/ dir may hang off: ~/sdk/*, ~/sdk/*/Sdk, ~/Android/Sdk."""
    candidates = [
        *sorted((HOME / "sdk").glob("*")),
        *sorted((HOME / "sdk").glob("*/Sdk")),
        HOME / "Android/Sdk",
    ]
    return [root for root in candidates if (root / "system-images").is_dir()]


def image_item(sdk: Path, abi: Path) -> Item:
    """One system-images/android-*/<tag>/<abi> dir: AOSP tags are foss, Google-branded ones not."""
    api, tag = abi.parent.parent.name, abi.parent.name
    name = f"android system image {api}/{tag}/{abi.name} [{shown(sdk)}]"
    remove = f"rm -rf {shlex.quote(str(abi))}"
    if tag in FOSS_IMAGE_TAGS:
        reason = f"{shown(abi)}; AOSP image, no Google apps"
        return Item(
            name=name,
            source=SOURCE,
            verdict="foss",
            license=FOSS_IMAGE_LICENSE,
            reason=reason,
            removeCommand=remove,
        )
    if tag.startswith("google") or tag in GOOGLE_IMAGE_TAGS:
        reason = f"{shown(abi)}; Google-branded image bundles Google Mobile Services (proprietary)"
        return Item(
            name=name,
            source=SOURCE,
            verdict="nonfree",
            license="LicenseRef-Android-SDK-License",
            reason=reason,
            removeCommand=remove,
        )
    return unknown(name, SOURCE, reason=f"{shown(abi)}; unrecognised image tag {tag}", removeCommand=remove)


def scan_system_images() -> list[Item]:
    """Every system-images/android-*/<tag>/<abi> under the SDK roots."""
    return [
        image_item(sdk, abi)
        for sdk in sdk_roots()
        for abi in sorted((sdk / "system-images").glob("android-*/*/*"))
        if abi.is_dir()
    ]
