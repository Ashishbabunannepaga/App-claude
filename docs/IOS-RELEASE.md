# iOS release: from this repo to TestFlight and the App Store

**The hard fact:** the development PC runs Windows, and an iOS app can only be built and signed on macOS. There are
two ways to build it:

- **GitHub's macOS runners (planned).** `ci.yml` → `ios-build` checks on every push that the app compiles for iOS
  (unsigned). `ios-testflight.yml` builds the signed app and uploads it to TestFlight when someone starts it by hand.
  Nobody has run it yet because the Apple account doesn't exist.
- **A Mac** (borrowed, or rented by the hour, e.g. MacinCloud): follow "Build on a Mac" below.

macOS runner minutes are free while the repository is public. Once it is private they are billed at about 10× the
Linux rate. At that point, consider limiting `ios-build` to pull requests that touch `mobile/`.

## What is already done in the code

| Item | Where |
|---|---|
| Bundle ID `com.capitupindia.app`, display name CapitUp, iPhone only, iOS 15+ | `ios/Runner.xcodeproj`, `Info.plist` |
| Push: `aps-environment` entitlement, `remote-notification` background mode, waits for the APNs token before asking Firebase for one | `Runner.entitlements`, `push_service.dart` |
| Permission texts: camera, photo library, Face ID | `Info.plist` |
| Privacy manifest (data collected, no tracking, UserDefaults reason) | `ios/Runner/PrivacyInfo.xcprivacy` |
| English + Hindi declared to the App Store | `CFBundleLocalizations` |
| Export compliance answered (HTTPS only, no custom encryption) | `ITSAppUsesNonExemptEncryption = false` |
| Sign-out on reinstall (the Keychain outlives an uninstall on iOS) | `TokenStorage.clearIfFreshInstall` |
| In-app account deletion (App Review guideline 5.1.1(v)) and the web page `/delete-account` | Profile > Privacy |
| Login without passwords or social login, so Sign in with Apple is not required (guideline 4.8) | WhatsApp or email code |

`aps-environment` is `development` in the repo. When Xcode exports for the App Store it switches it to
`production` itself. Do not change it by hand.

## What Ash does (accounts and keys; in this order, because the first step takes the longest)

1. **Apple Developer Program, as an organisation** (USD 99 a year). It needs CapitUp's **D-U-N-S number**. Apple
   looks it up during enrolment and requests one if there is none. You also need the legal entity name exactly as
   registered, a website on the company domain, and someone with authority to sign for the company. Verification
   usually takes days and can take two weeks. **Start this first.** Nothing below can happen until it is approved.
2. **Identifier:** developer.apple.com > Certificates, IDs & Profiles > Identifiers > `com.capitupindia.app`, with
   **Push Notifications** turned on.
3. **APNs key:** same site > Keys > new key with **Apple Push Notifications service (APNs)**. Download the `.p8` file
   (Apple lets you download it only once) and note the Key ID.
4. **Firebase:** in the existing Firebase project, add an **iOS app** with bundle ID `com.capitupindia.app`. From its
   `GoogleService-Info.plist`, copy `GOOGLE_APP_ID` → `FIREBASE_IOS_APP_ID` and `API_KEY` → `FIREBASE_IOS_API_KEY`
   into `mobile/firebase.json`. That file is git-ignored; the app reads these values as dart-defines, so the plist is
   not needed in the project. Never commit it. Then go to Project settings > Cloud Messaging > Apple app
   configuration and upload the APNs `.p8` with its Key ID and your Team ID.
5. **App Store Connect:** My Apps > + > New App: iOS, name "CapitUp", primary language English (U.K. or India
   English), bundle ID `com.capitupindia.app`, SKU e.g. `capitup-ios`.
6. **For the TestFlight workflow** (skip if building on a Mac): Users and Access > Integrations > App Store Connect API
   > new key with the **Admin** role, which is needed for Xcode cloud signing. Then add the repository secrets and
   variables listed at the top of `.github/workflows/ios-testflight.yml`. Never paste them in chat or commit them.

## Build

### With GitHub Actions

Actions > **iOS TestFlight** > Run workflow (on the release branch). The build number is the run number. About
15 minutes after the upload, the build appears in App Store Connect > TestFlight. Add internal testers there; they
do not need review.

The workflow has not run yet. Expect to fix small signing issues on the first real run.

### On a Mac

```sh
cd mobile
flutter pub get
flutter build ipa --release \
  --dart-define-from-file=firebase.json \
  --dart-define=ENV=production \
  --dart-define=API_BASE_URL=https://api.YOURDOMAIN/api/v1 \
  --dart-define=SUPPORT_EMAIL=support@YOURDOMAIN \
  --dart-define=GRIEVANCE_OFFICER="Name, grievance@YOURDOMAIN"
```

The first time, open `ios/Runner.xcworkspace` in Xcode, choose the team under Runner > Signing & Capabilities, and
leave "Automatically manage signing" on. Upload `build/ios/ipa/*.ipa` with the Transporter app, or with
`xcrun altool --upload-app`. Use Xcode 26 or later; Apple rejects uploads built with an older SDK.

## Before submitting for review

- **Production API is live.** Reviewers sign in for real, so the server, WhatsApp template, email and
  `REVIEW_LOGIN_*` must all work. This is on the critical path for both stores.
- **Review login.** App Review Information > Sign-in required: give the `REVIEW_LOGIN_IDENTIFIER` number and its
  `REVIEW_LOGIN_CODE`, with the note "Enter the number, tap Send code, then enter the code; no message is sent to
  this number." Use the same account as Play.
- **App Privacy** (App Store Connect > App Privacy) must match `privacy.html` and `PrivacyInfo.xcprivacy`:
  - Contact info: phone number, email address, name
  - Health and fitness: health (from health policy documents)
  - Financial info: other (policy details)
  - User content: other (uploaded policies, questions)
  - Diagnostics: crash data
  - Each type is **linked to the user**, **not used for tracking**, with purpose **App functionality**, as in the
    privacy manifest. If you change one, change the other.
- **Privacy policy URL:** `https://<api-domain>/privacy`. **Support URL:** a page with the support email.
- **Screenshots:** 6.9" iPhone (1320 × 2868 portrait), 3 to 10. The 6.5" size is filled automatically from them. No
  iPad screenshots are needed because the app is iPhone only.
- **Age rating questionnaire:** no objectionable content. Answer the medical/treatment information question
  honestly: the app shows policy coverage, not medical advice.
- **Category:** Finance (primary). **Price:** free. **Availability:** India.
- Test on a real iPhone through TestFlight first: sign in (WhatsApp and email), upload a policy photo, push
  notification received with the app closed, Face ID lock, Hindi, dark mode, delete account.

## Timeline

Apple enrolment is the gate. If it starts now and is approved in a few days, the app can reach TestFlight within a
day of approval. App Review then usually takes 1 to 3 days. Apple's year-end holiday break (about 22 to 28 Dec)
slows reviews.
