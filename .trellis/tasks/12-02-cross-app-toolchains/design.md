# JSON toolchain boundaries

Revision 1 is frozen at Next `8be1e97651bd7a3ebd64e1ef2018bd5328b8ee5c`. Use §§2–6 for Android, §§11–12 for OHOS and §13 for release evidence. Record conflicts with Next before changing any wire field.

- Keep source bytes immutable. Route validate and format through the product engine, use strict UTF-8 and preserve its UTF-16 error positions. Write the complete formatted document to a session artifact. Reject data that exceeds the product or transport limit.
- Build the Android extension as a separate permission-free application, ID `com.azurekiln.qfli.json.toolchain`. Package a real PIE under each ABI. Select the Android runtime path by comparing executable support and same-ABI runtime provenance with the existing product. Record the chosen inputs and demonstrate behavioral parity before publication.
- Use one revisioned `toolchain/capabilities.json` and Core's canonical codec for both platforms. The profiles have independent availability. Candidate operations are validate and format, with empty public command maps.
- Keep OHOS bundle `com.azurekiln.qfli.json`. Wire the Core owner's green receiver, codec and catalog to the JSON adapter. Bind requests to system Want identity, enforce transfer budgets, handle explicit cancellation and release receiver resources on expiry.
- Publish the Android extension through `app-installers.yml`. The sole APK in `qfli-toolchain-json-android` matches `packages/qfli-toolchain-json-*-android-arm64-x64.apk`. Record both native inventories, runtime digest, APK identity and the immutable run/attempt per §13. The release repository signs and compares current signers, and Next owns execution under its own UID.
