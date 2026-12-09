# Gen 2: Frontend Configuration (Flutter, Swift, Android)

Add one plugin per feature, then call `configure()`; Flutter MUST use `amplify_outputs.dart`. Common mistake: mobile `configure()` before plugins. Project setup and where `amplify_outputs.json` goes: `gen2-scaffolding.md`.

**Mobile (Flutter, Swift, Android).** Plugins MUST be added before `configure()` (reversed: runtime exception), one per feature:

| Feature | Flutter `Amplify.addPlugins([...])` | Swift `Amplify.add(plugin:)` | Android `Amplify.addPlugin(...)` |
|---|---|---|---|
| Auth | `AmplifyAuthCognito()` | `AWSCognitoAuthPlugin()` | `AWSCognitoAuthPlugin()` |
| Data (API) | `AmplifyAPI(options: APIPluginOptions(modelProvider: ModelProvider.instance))` | `AWSAPIPlugin(modelRegistration: AmplifyModels())` | `AWSApiPlugin()` |
| Storage | `AmplifyStorageS3()` | `AWSS3StoragePlugin()` | `AWSS3StoragePlugin()` |

```dart
// Flutter lib/main.dart. Flutter MUST use amplify_outputs.dart, generated with
//   npx ampx sandbox --outputs-format dart --outputs-out-dir lib  (or npx ampx generate outputs --format dart --out-dir lib)
import 'package:amplify_flutter/amplify_flutter.dart';
import 'package:amplify_auth_cognito/amplify_auth_cognito.dart';
import 'amplify_outputs.dart';

Future<void> main() async {
  WidgetsFlutterBinding.ensureInitialized();
  await Amplify.addPlugins([AmplifyAuthCognito()]);
  await Amplify.configure(amplifyConfig);
  runApp(const MyApp());
}
```

```swift
// SwiftUI @main App init (UIKit: same block in AppDelegate didFinishLaunchingWithOptions, return true)
import SwiftUI
import Amplify
import AWSCognitoAuthPlugin

@main
struct MyApp: App {
    init() {
        do {
            try Amplify.add(plugin: AWSCognitoAuthPlugin())
            try Amplify.configure(with: .amplifyOutputs)
        } catch { print("Failed to configure Amplify: \(error)") }
    }
    var body: some Scene { WindowGroup { ContentView() } }
}
```

```kotlin
// Android: Application.onCreate() (catch AmplifyException)
Amplify.addPlugin(AWSCognitoAuthPlugin())
Amplify.configure(AmplifyOutputs(R.raw.amplify_outputs), applicationContext)
```
