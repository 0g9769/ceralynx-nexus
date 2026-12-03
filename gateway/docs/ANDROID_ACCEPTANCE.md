# Android APK acceptance checklist (not yet satisfied)

Official source references: Android WebView local content guidance, AGP 9.3.0 compatibility, Google Play target API requirement. These are public technical sources, not proof of local builds.

- WebView origin: `https://appassets.androidplatform.net/assets/index.html` via strict bundled resource interceptor. All non-allowlisted resource requests fail.
- Kotlin Android project uses `com.android.application` 9.3.0 with built-in Kotlin, Gradle 9.6.1 or other compatible cached 9.x, Java >= 17, compile/target SDK 36, minimum SDK 26.
- Launcher: `com.ceralynx.kernel.nexus.MainActivity`; debug web content inspection disabled by default.
- No Android INTERNET or device-control permission. The app is an offline operator cockpit until a separate authenticated bridge is engineered.
- Native JSON import via SAF ACTION_OPEN_DOCUMENT; native JSON export via SAF ACTION_CREATE_DOCUMENT, size-bound and filename validated, no automatic filesystem traversal.
- **Build**: local cached AGP 9.x + Gradle 9.x, command `gradle --offline :app:assembleDebug`. If not cached, **fail closed**, do not fallback to hosted/paid builds.
- **Device QA**: fresh install on Pixel 9a and S21; verify startup, document origin, all UI tabs, menu, keyboard, share, import/export, rotation, offline restart, storage limits and lifecycle.
- **Release**: APK SHA-256, signing certificate lineage, reproducible build evidence, licence/privacy review and independent acceptance.
- **Google Play**: 2026 new submissions need target API 36 or higher (Android 16) from 31 August 2026. App not currently approved or submitted.

## Verified predecessor candidate

Self-hosted Gradle debug build at commit `f24324e40f69555ffbcfff1d56de854f8b28da25` succeeded on DESKTOP-3TVBVAN with APK SHA-256 `b4434a6d3a0de315e0abda72e5c656ab9d5b52ba85d4995cc39881e148a120d4`, 948,660 bytes. Its result is not v4.1 acceptance; physical device QA, production signing, software bill of materials, installer verification and commercial compliance remain open.

## Device acceptance evidence format

```json
{"schema":"kernel-nexus-android-acceptance/v1","device":"<owner-device-id>","sourceSha":"<exact-commit>","apkSha256":"<artifact-hash>","signerSha256":"<cert-hash>","install":"UNVERIFIED","launch":"UNVERIFIED","offline":"UNVERIFIED","jsonExport":"UNVERIFIED","reviewer":"UNVERIFIED","zeroSpend":true}
```

Never fill placeholders with assumed values. No automatic signing, pushing, installation or publishing is authorised by the presence of this schema.

### Exact-source v4.1 debug artifact (v4.2 still unbuilt)

DESKTOP-3TVBVAN build receipt names commit `ecdca150b950cf0c10e4e8434cc4ec415719a056`; 955,076-byte debug APK hash independently confirmed SHA-256 `ceadb5aa49108baca381a829f36b530f266b26903a792aadfb9db0b4ab2ee1a7`. Physical install/launch and production signing remain unverified.
