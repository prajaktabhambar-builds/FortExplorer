# Fort Explorer — Mobile App Publishing Guide (Android & iOS)

Your **Fort Explorer** Python Flask website is now **100% PWABuilder & App-Store ready** with:
- Proper [manifest.json](file:///d:/Project/FortExplorer/manifest.json) (`start_url: "/"`, shortcuts, categories)
- High-resolution PNG app icons in `assets/images/icons/` (`192x192`, `512x512`, `512x512 maskable`, `180x180 apple-touch-icon`)
- Offline service worker ([sw.js](file:///d:/Project/FortExplorer/sw.js)) & [offline.html](file:///d:/Project/FortExplorer/offline.html)
- 1-tap **Install App** button for Android/Chrome + iOS Safari instruction modal
- Android Digital Asset Links endpoint at `/.well-known/assetlinks.json`

---

## Step 1: Host Your Live HTTPS URL

PWABuilder, Google Play, and Apple App Store all require a **public HTTPS URL** (for example: `https://fortexplorer.onrender.com` or `https://fort-explorer.vercel.app`).

---

## Step 2: Generate Native Packages via PWABuilder (Free)

1. Open [https://www.pwabuilder.com](https://www.pwabuilder.com/).
2. Paste your live HTTPS URL and click **Start**.
3. Verify your manifest, icons, and service worker scores are green.
4. Click **Package for Stores**:
   - **Android (Google Play Store + Direct APK)**:
     - Choose **Google Play** → set Package ID (e.g. `in.fortexplorer.app`), App Name `Fort Explorer`, and generate/save your signing keystore.
     - Download the `.zip` containing:
       - `app-release-signed.apk` (install directly on any Android phone!)
       - `app-release-bundle.aab` (upload to **Google Play Console**!)
       - `assetlinks.json` fingerprint → set `ANDROID_SHA256_FINGERPRINT` and `ANDROID_PACKAGE_NAME` as environment variables on Render/Vercel so the address bar disappears completely inside the app.
   - **iOS (Apple App Store)**:
     - Choose **iOS** → download the Xcode project wrapper.
     - Open it on a Mac in Xcode, sign with your Apple Developer account ($99/year), archive, and upload to **App Store Connect**. *(Note: Apple requires native value-add features beyond a plain web shell for App Store approval — Fort Explorer's offline caching, audio guides, QR scanner pass, GPS maps, and travel diary help support review.)*

---

## Step 3: Instant Install Without App Stores

- **Android (Chrome)**: Open your live URL → tap **Install App** in the navbar (or Chrome menu → *Add to Home screen*).
- **iPhone / iPad (Safari)**: Open your live URL → tap **Install App** in the navbar → follow the **Share → Add to Home Screen** prompt.
