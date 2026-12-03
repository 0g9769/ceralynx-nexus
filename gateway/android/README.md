# KERNEL+ Nexus Android (Kotlin / SDK 36)

**Do not claim this is a built or signed APK.** This is an Android Studio/Gradle native packaging candidate that bundles the same user interface as the local-first web app.

## Requirements

- Android SDK platform 36, Build Tools 36.0.0
- Java >= 17
- Gradle 9.6.1 or other compatible cached 9.x (cached self-hosted distribution)
- Android Gradle Plugin 9.3.0 and its Kotlin dependencies already present locally, or a separately approved ZERO_SPEND free retrieval, never a paid/hosted build

On the Windows owner host, `build_offline.ps1` refuses network downloads. It writes `build-candidate-receipt.json` only after a successful debug build and deliberately does **not** install, publish or sign a release APK.

No Android Internet permission, VPN, ADB, MediaProjection, Accessibility or file-system scanning privilege is requested. Native export uses `NexusNative.exportJson` and a system document picker. All external links require a user gesture and open outside the local WebView.

Before commercialisation: verify physical APK and WebView offline capabilities, JSON import/export on Pixel 9a and Samsung S21, signer continuity, app lifecycle, API 36 edge-to-edge, privacy and security controls. See `../docs/ANDROID_ACCEPTANCE.md`.

## Verified predecessor build and new exact-source gate

An isolated Windows `--offline` Gradle 9.7 / cached AGP 9.3 debug build passed for predecessor commit `f24324e40f69555ffbcfff1d56de854f8b28da25` on DESKTOP-3TVBVAN; debug APK SHA-256 `b4434a6d3a0de315e0abda72e5c656ab9d5b52ba85d4995cc39881e148a120d4`, 948,660 bytes. v4.1 changes to bundled web assets and Android version require a separate exact-head rebuild; no device QA or production signing acceptance is implied.
