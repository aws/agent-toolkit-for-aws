# Gen 2: Auth on Mobile (Flutter, Swift, Android)

The Authenticator per platform, the custom UI calls, and social login through the web UI. As on the web ([gen2-auth-web.md](gen2-auth-web.md)), the Authenticator runs the sign-in and sign-up flows itself, with no `signInStep` code: use it unless the user needs a fully custom UI. Common mistakes: unhandled `signInStep`/`nextStep`; callback URL mismatch.

**Flutter:** `flutter pub add amplify_flutter amplify_auth_cognito amplify_authenticator`; after configuring, wrap `MaterialApp` in `Authenticator` and set its `builder`:

```dart
import 'package:amplify_authenticator/amplify_authenticator.dart';
@override
Widget build(BuildContext context) => Authenticator(
  child: MaterialApp(builder: Authenticator.builder(), home: const Scaffold(body: Center(child: Text('Logged in')))),
);
```

**Swift (SwiftUI; the Authenticator supports iOS 15+ and macOS 12+):** two SPM packages, each with rule "Up to Next Major Version" (MUST NOT pin a branch such as `main`): `https://github.com/aws-amplify/amplify-swift` (`Amplify`, `AWSCognitoAuthPlugin`) and `https://github.com/aws-amplify/amplify-ui-swift-authenticator` (`Authenticator`).

```swift
// @main App with Amplify, Authenticator, AWSCognitoAuthPlugin, SwiftUI imported; configure in init()
var body: some Scene {
    WindowGroup {
        Authenticator { state in
            VStack {
                Text("Hello, \(state.user.username)")
                Button("Sign out") { Task { await state.signOut() } }
            }
        }
    }
}
// Passkey-first: Authenticator(authenticationFlow: .userChoice(preferredAuthFactor: .webAuthn)) { state in ... }
```

**Android (Jetpack Compose):** `implementation("com.amplifyframework.ui:authenticator:<version>")` plus desugaring and `INTERNET` ([scaffolding](gen2-scaffolding.md)).

```kotlin
import com.amplifyframework.ui.authenticator.ui.Authenticator
setContent { // MainActivity.onCreate
    Authenticator { state ->
        Column {
            Text("Signed in as ${state.user.username}")
            val scope = rememberCoroutineScope()
            Button(onClick = { scope.launch { state.signOut() } }) { Text("Sign Out") }
        }
    }
}
// Passkey-first: Authenticator(state = rememberAuthenticatorState(authenticationFlow =
//   AuthenticationFlow.UserChoice(preferredAuthFactor = AuthFactor.WebAuthn))) { state -> ... }
```

**Custom UI (mobile):** `signIn` / `signUp` return a `nextStep`; you MUST switch on it and call `confirmSignIn` per challenge.

| | Flutter `Amplify.Auth` | Swift `try await Amplify.Auth` (throws `AuthError`) | Android coroutines `com.amplifyframework.kotlin.core.Amplify.Auth` (throws `AuthException`) |
|---|---|---|---|
| Sign in | `signIn(username:, password:)`; `res.isSignedIn`, `res.nextStep.signInStep`: `confirmSignInWithSmsMfaCode`, `confirmSignInWithTotpMfaCode`, `confirmSignInWithNewPassword`, `done` | `signIn(username:password:)`; `switch res.nextStep`: `.done`, `.confirmSignInWithSMSMFACode(let details, _)`, `.confirmSignInWithTOTPCode` | `signIn("u", "p")`; `res.nextStep.signInStep`: `CONFIRM_SIGN_IN_WITH_SMS_MFA_CODE`, `CONFIRM_SIGN_IN_WITH_TOTP_CODE`, `DONE` |
| Confirm | `confirmSignIn(confirmationValue: code)` | `confirmSignIn(challengeResponse: code)` | `confirmSignIn("code")` |
| Sign up | `signUp(..., options: SignUpOptions(userAttributes: {AuthUserAttributeKey.email: email}))`; `AuthSignUpStep.confirmSignUp` | `signUp(..., options: AuthSignUpRequest.Options(userAttributes: [AuthUserAttribute(.email, value: email)]))`; `case .confirmUser` | `signUp("u", "p", AuthSignUpOptions.builder().userAttributes(listOf(AuthUserAttribute(AuthUserAttributeKey.email(), email))).build())` |
| Confirm sign-up | `confirmSignUp(username:, confirmationCode:)` | `confirmSignUp(for:confirmationCode:)` | `confirmSignUp("u", "123456")` |

Android callback style: `com.amplifyframework.core.Amplify.Auth.signIn("u", "p", { result -> }, { error -> })`.

**Mobile social login** (web UI redirect; app callback schemes MUST match `callbackUrls`): Flutter `Amplify.Auth.signInWithWebUI(provider: AuthProvider.google)` (Android `<intent-filter>` with the scheme on `MainActivity`; iOS nothing; macOS App Sandbox "Incoming Connections (Server)"). Swift `Amplify.Auth.signInWithWebUI(for: .google, presentationAnchor: window)` (scheme in `Info.plist` `CFBundleURLSchemes`). Android `Amplify.Auth.signInWithSocialWebUI(AuthProvider.google(), activity)` plus, in `AndroidManifest.xml`, `<activity android:name="com.amplifyframework.auth.cognito.activities.HostedUIRedirectActivity" android:exported="true">` with an `<intent-filter>`: action `VIEW`, categories `DEFAULT` and `BROWSABLE`, `<data android:scheme="myapp" />`.
